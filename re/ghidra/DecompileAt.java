// Decompile code at addresses the auto-analyzer never turned into functions.
// For each address: if no function exists there, disassemble and create one,
// then decompile. Use for code reached only through function pointers/tables
// (e.g. the Zburn recover-area handlers). This WRITES to the program (creates
// functions), so run it WITHOUT -readOnly.
// Arg 0: output directory. Arg 1: plus-separated (cmd.exe splits commas) hex addresses.
// Output contains Lytro code: keep it under re/build/ (gitignored).
// @category ExtraLytro
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.symbol.SourceType;
import java.io.File;
import java.io.PrintWriter;

public class DecompileAt extends GhidraScript {
    @Override
    protected void run() throws Exception {
        String[] a = getScriptArgs();
        File out = new File(a[0]);
        out.mkdirs();
        DecompInterface d = new DecompInterface();
        d.openProgram(currentProgram);
        int n = 0;
        for (String s : a[1].split("[+]")) {
            Address ad = toAddr(Long.parseLong(s.trim().replace("0x", ""), 16));
            Function f = getFunctionContaining(ad);
            if (f == null) {
                if (getInstructionAt(ad) == null) disassemble(ad);
                f = createFunction(ad, null);
            }
            if (f == null) { println("could not make function at " + s); continue; }
            DecompileResults r = d.decompileFunction(f, 120, monitor);
            String c = r.decompileCompleted() ? r.getDecompiledFunction().getC()
                                              : "// failed: " + r.getErrorMessage();
            File fo = new File(out, f.getEntryPoint() + "_" + f.getName() + ".c");
            try (PrintWriter w = new PrintWriter(fo, "UTF-8")) { w.print(c); }
            n++;
        }
        d.dispose();
        println("decompiled: " + n);
    }
}
