/* Stock firmware functions callable from RAM modules (1.0a208 / v1.2.2 only).
 * Addresses live in cfw/stock.ld. */
#ifndef EXTRALYTRO_STOCK_H
#define EXTRALYTRO_STOCK_H

typedef unsigned int u32;

int LogPrintf(const char *fmt, ...);

void *SysAlloc(u32 pool, u32 size, u32 flags, const char *file, u32 line);
void SysFree(u32 pool, void *ptr, const char *file, u32 line);

void DCacheWritebackInvRange(void *addr, u32 size);
void ICacheInvalidateRange(void *addr, u32 size);
void ICacheInvalidateAll(void);

u32 strlen(const char *s);
int strcmp(const char *a, const char *b);

#endif
