/* RAM "hello world": the first native code we run on the camera.
 *
 * Called by the monitor as `fc <base> <arg>`. It logs a line through the stock
 * logger, records that it ran in its own .data, and returns a value derived
 * from the argument so the caller can tell it really executed:
 *     return 0x4C590000 | (arg & 0xFFFF)      ("LY" in the top half)
 * Nothing here writes outside this module's own memory.
 */
#include "stock.h"

#define MAGIC 0x4C590000u

volatile u32 hello_ran = 0;            /* read back with `rl` to double-check */

__attribute__((section(".text.entry")))
u32 _start(u32 arg)
{
    hello_ran = 0xC0DE0000u | (arg & 0xFFFF);
    /* plain %x/%u only: the stock printf's %p support is unverified */
    LogPrintf("ExtraLytro: hello from RAM at 0x%x, arg=%u\n", (u32)&_start, arg);
    return MAGIC | (arg & 0xFFFF);
}
