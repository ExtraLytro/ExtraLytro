/* reltest: exercises every relocation kind the ELM loader handles.
 *   R_MIPS_32      pointer tables in .data (functions and strings)
 *   R_MIPS_26      jal between non-inlined functions in the module
 *   HI16/LO16      %hi/%lo of strings, tables and .bss
 * _start(n) returns a checksum the host can recompute, and logs a line.
 */
#include "stock.h"

typedef u32 (*op_fn)(u32);

__attribute__((noinline)) static u32 op_add(u32 x) { return x + 0x1111; }
__attribute__((noinline)) static u32 op_xor(u32 x) { return x ^ 0x5A5A5A5A; }
__attribute__((noinline)) static u32 op_rot(u32 x) { return (x << 7) | (x >> 25); }

static op_fn ops[] = { op_add, op_xor, op_rot, op_xor };            /* R_MIPS_32 */
static const char *names[] = { "add", "xor", "rot", "xor" };        /* R_MIPS_32 to strings */
static u32 counter;                                                  /* .bss */
static u32 scratch[64];                                              /* bigger .bss */

__attribute__((noinline)) static u32 mix(u32 v, u32 n)              /* reached by jal */
{
    u32 i;
    for (i = 0; i < n; i++) {
        v = ops[i & 3](v);
        scratch[i & 63] = v;
        counter++;
    }
    return v;
}

__attribute__((section(".text.entry")))
u32 _start(u32 n)
{
    u32 v = mix(0x12345678u, n & 0xFF);
    LogPrintf("reltest: n=%u last=%s counter=%u v=0x%x\n", n & 0xFF, names[(n - 1) & 3], counter, v);
    return v ^ scratch[0] ^ counter;
}
