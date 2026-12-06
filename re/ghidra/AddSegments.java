// Pre-analysis: add the data/overlay ELF segments of the Lytro F01 main app as memory blocks.
// Reads re/build/segments.txt ("<vaddr hex> <elf flags> <path>"), written by re/carve.py.
// @category ExtraLytro
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.mem.MemoryBlock;
import java.io.*;
import java.nio.file.*;

public class AddSegments extends GhidraScript {
    @Override
    protected void run() throws Exception {
        Path list = Paths.get(getScriptArgs()[0]);
        for (String line : Files.readAllLines(list)) {
            String[] f = line.trim().split(" ", 3);
            if (f.length < 3) continue;
            Address a = toAddr(Long.parseLong(f[0], 16));
            int flags = Integer.parseInt(f[1]);
            File bin = new File(f[2]);
            if (currentProgram.getMemory().getBlock(a) != null) {
                println("skip (already mapped) " + a);
                continue;
            }
            try (InputStream in = new FileInputStream(bin)) {
                MemoryBlock b = currentProgram.getMemory().createInitializedBlock(
                    "seg_" + f[0], a, in, bin.length(), monitor, false);
                b.setPermissions(true, (flags & 2) != 0, (flags & 1) != 0);
                println("added " + b.getName() + " " + b.getStart() + "-" + b.getEnd());
            }
        }
    }
}
