/* ldr: load an ELM module file (cfw/elm.py) from the camera's storage into RAM.
 *
 * Called as  fc <ldr> "I:\XLYTRO\HELLO.ELM"   (fc passes the quoted path as a
 * pointer). Returns the module's entry address (>= 0x80000000), or a small
 * negative error code (see enum below; fc prints it as a negative %d).
 *
 * Steps: open, read + check the header, SysAlloc a block, read image and the
 * relocation table into it, verify the FNV-1a checksum, apply relocations,
 * zero .bss, close, write back the D-cache and invalidate the I-cache.
 * Details of the last load are kept in ldr_info for the host to read with rl.
 * Nothing is written anywhere except the newly allocated block and ldr_info.
 */
#include "stock.h"

#define ELM_MAGIC 0x314D4C45u    /* "ELM1" */
#define ELM_VERSION 1
#define LINE 0xE1C1               /* marks ldr's blocks in heap dumps */

typedef void FILE;
FILE *l_fopen(const char *path, const char *mode);
u32 l_fread(void *ptr, u32 size, u32 n, FILE *f);
u32 l_fseek(FILE *f, int off, int whence);
int l_fclose(FILE *f);

struct elm_hdr { u32 magic, version, image_size, mem_size, entry_off, nrel, checksum, reserved; };

enum {
    E_OPEN = -1, E_HDR = -2, E_MAGIC = -3, E_SIZE = -4, E_ALLOC = -5,
    E_READ = -6, E_CSUM = -7, E_RELOC = -8,
};

/* read back with rl: [0] status, [1] block, [2] base, [3] entry, [4] mem_size, [5] nrel */
volatile u32 ldr_info[6];

static const char file_tag[] = "cfw/ldr/ldr.c";

static u32 fnv1a(const unsigned char *p, u32 n, u32 h)
{
    while (n--)
        h = (h ^ *p++) * 0x01000193u;
    return h;
}

static int fail(FILE *f, void *block, int code)
{
    if (f)
        l_fclose(f);
    if (block)
        SysFree(0, block, file_tag, LINE);
    ldr_info[0] = (u32)code;
    return code;
}

__attribute__((section(".text.entry")))
int _start(const char *path)
{
    struct elm_hdr h;
    FILE *f;
    unsigned char *block, *base;
    u32 *rel, i, rel_bytes, need, total;

    ldr_info[0] = 0;
    f = l_fopen(path, "r");
    if (f == 0 || f == (FILE *)-1)
        return fail(0, 0, E_OPEN);
    total = l_fseek(f, 0, 2);
    l_fseek(f, 0, 0);
    if (l_fread(&h, sizeof h, 1, f) != 1)
        return fail(f, 0, E_HDR);
    if (h.magic != ELM_MAGIC || h.version != ELM_VERSION)
        return fail(f, 0, E_MAGIC);
    rel_bytes = h.nrel * 8;
    if (h.image_size > h.mem_size || h.mem_size > 0x400000 || h.nrel > 0x10000
        || h.entry_off >= h.image_size || sizeof h + h.image_size + rel_bytes != total)
        return fail(f, 0, E_SIZE);

    /* the relocation table is read into the block right after the image and
       overwritten by .bss zeroing afterwards, so the block holds both */
    need = h.image_size + rel_bytes;
    if (need < h.mem_size)
        need = h.mem_size;
    block = SysAlloc(0, need + 16, 0, file_tag, LINE);
    if (block == 0)
        return fail(f, 0, E_ALLOC);
    base = (unsigned char *)(((u32)block + 15) & ~15u);

    if (h.image_size && l_fread(base, h.image_size, 1, f) != 1)
        return fail(f, block, E_READ);
    rel = (u32 *)(base + ((h.image_size + 3) & ~3u));
    if (rel_bytes && l_fread(rel, rel_bytes, 1, f) != 1)
        return fail(f, block, E_READ);
    l_fclose(f);
    f = 0;
    if (fnv1a((unsigned char *)rel, rel_bytes, fnv1a(base, h.image_size, 0x811C9DC5u)) != h.checksum)
        return fail(0, block, E_CSUM);

    for (i = 0; i < h.nrel; i++) {
        u32 type = rel[2 * i] >> 28, site = rel[2 * i] & 0x0FFFFFFF;
        u32 v = (u32)base + rel[2 * i + 1], *w;
        if (site + 4 > h.image_size || (site & 3) || rel[2 * i + 1] > h.mem_size)
            return fail(0, block, E_RELOC);
        w = (u32 *)(base + site);
        switch (type) {
        case 1: *w = v; break;
        case 2: *w = (*w & 0xFC000000u) | ((v >> 2) & 0x03FFFFFFu); break;
        case 3: *w = (*w & 0xFFFF0000u) | (((v + 0x8000u) >> 16) & 0xFFFFu); break;
        case 4: *w = (*w & 0xFFFF0000u) | (v & 0xFFFFu); break;
        default: return fail(0, block, E_RELOC);
        }
    }
    for (i = h.image_size; i < need; i++)       /* .bss, and wipe the reloc table */
        base[i] = 0;

    DCacheWritebackInvRange(base, need);
    ICacheInvalidateRange(base, need);
    ldr_info[1] = (u32)block;
    ldr_info[2] = (u32)base;
    ldr_info[3] = (u32)base + h.entry_off;
    ldr_info[4] = h.mem_size;
    ldr_info[5] = h.nrel;
    ldr_info[0] = 1;
    return (int)((u32)base + h.entry_off);
}
