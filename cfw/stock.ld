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
