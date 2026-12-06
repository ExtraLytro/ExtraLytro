/* RAM module layout. BASE is passed by cfw/build.py (--defsym=BASE=0x...),
 * normally the block SysAlloc returned on the camera. The entry function is
 * placed first so `fc BASE` calls it. */
ENTRY(_start)
INCLUDE stock.ld

SECTIONS
{
    . = BASE;
    .text : {
        KEEP(*(.text.entry))
        *(.text .text.*)
        _etext = .;
    }
    .rodata : { *(.rodata .rodata.*) }
    .data : { *(.data .data.*) *(.sdata .sdata.*) *(.got) _edata = .; }
    .bss : { *(.bss .bss.* .sbss .sbss.* COMMON) }
    _end = .;
    /DISCARD/ : { *(.MIPS.abiflags) *(.reginfo) *(.comment) *(.pdr) *(.gnu.attributes) *(.note*) }
}
