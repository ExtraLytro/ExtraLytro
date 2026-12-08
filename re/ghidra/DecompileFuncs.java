// Decompile a list of functions to C (read-only).
// Arg 0: output directory. Arg 1: plus-separated (cmd.exe splits commas) hex entry addresses.
// Writes one <addr>_<name>.c per function. Output contains Lytro code: keep it
// under re/build/ (gitignored).
// @category ExtraLytro
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import java.io.File;
import java.io.PrintWriter;

public class DecompileFuncs extends GhidraScript {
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
            Function f = getFunctionAt(ad);
            if (f == null) f = getFunctionContaining(ad);
            if (f == null) { println("no function at " + s); continue; }
            DecompileResults r = d.decompileFunction(f, 120, monitor);
            String c = r.decompileCompleted() ? r.getDecompiledFunction().getC() : "// failed: " + r.getErrorMessage();
            File fo = new File(out, f.getEntryPoint() + "_" + f.getName() + ".c");
            try (PrintWriter w = new PrintWriter(fo, "UTF-8")) { w.print(c); }
            n++;
        }
        d.dispose();
        println("decompiled: " + n);
    }
}
