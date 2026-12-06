/* Addresses of stock firmware functions (1.0a208 / v1.2.2 ONLY).
 * Each one is backed by evidence in re/ (see the comment). Add only addresses
 * you have verified; a wrong one here is a crash on the camera.
 * Prototypes: cfw/include/stock.h
 */

/* printf-style monitor/UART logger. 634 call sites pass format strings;
 * cmd_fc prints its "Possible return value: %d" with it (re/curated_labels.tsv). */
PROVIDE(LogPrintf = 0x803be330);

/* Zoran SDK allocator: void *SysAlloc(pool, size, flags, file, line).
 * pool 0 = default heap. cmd_fc uses it for quoted-string arguments:
 * (0, strlen+1, 0, "Zcam/Zmisc/Monitor/Basic.c", 0x3e1). */
PROVIDE(SysAlloc = 0x801c739c);
/* void SysFree(pool, ptr, file, line); cmd_fc frees its string args with (0, p, file, 0x460). */
PROVIDE(SysFree = 0x801c7a68);

/* Cache maintenance for the current CPU (reads its config by EBase CPUNum).
 * (addr, size); both do nothing if addr or size is 0. */
PROVIDE(DCacheWritebackInvRange = 0x803c6ebc);  /* cache Hit_Writeback_Inv_D loop */
PROVIDE(ICacheInvalidateRange   = 0x803c6bd0);  /* cache Hit_Invalidate_I loop */
PROVIDE(ICacheInvalidateAll     = 0x803c68d8);  /* cache Index_Invalidate_I loop, no args */

/* libc (re/curated_labels.tsv) */
PROVIDE(strlen = 0x803f2d54);
PROVIDE(strcmp = 0x803f2a94);

/* C-library shim the Lua port uses (pointer table at *(0x80657f98) = 0x8065800c),
 * on top of Zcam/Commands/HceDirect.c. Offsets in that table: +0x20 fopen,
 * +0x30 fread, +0x3c fseek, +0x04 fclose (io_open, luaL_loadfile, f_seek, io_close).
 * NOT standard libc in every detail:
 *   l_fopen(path, mode)          only mode[0] is used ('r','w','a'...); NULL/-1 on failure
 *   l_fread(ptr, size, n, f)     returns items read
 *   l_fseek(f, off, whence)      0=SET 1=CUR 2=END; RETURNS THE NEW POSITION (it calls tell)
 *   l_fclose(f)                  returns 0 */
PROVIDE(l_fopen  = 0x80657aa4);
PROVIDE(l_fread  = 0x80657a68);
PROVIDE(l_fseek  = 0x806579bc);
PROVIDE(l_fclose = 0x80657d00);
