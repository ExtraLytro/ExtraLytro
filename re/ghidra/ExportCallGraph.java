// Export the call graph: one row per call site, in address order within each caller.
// Columns: caller_entry, caller_name, site, callee_entry, callee_name
// Arg 0: output TSV path.
// @category ExtraLytro
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.*;
import java.io.PrintWriter;

public class ExportCallGraph extends GhidraScript {
    @Override
    protected void run() throws Exception {
        Listing listing = currentProgram.getListing();
        int rows = 0;
        try (PrintWriter w = new PrintWriter(getScriptArgs()[0], "UTF-8")) {
            w.println("caller\tcaller_name\tsite\tcallee\tcallee_name");
            for (Function fn : listing.getFunctions(true)) {
                for (Instruction ins : listing.getInstructions(fn.getBody(), true)) {
                    if (!ins.getFlowType().isCall()) continue;
                    for (Address t : ins.getFlows()) {
                        Function c = getFunctionAt(t);
                        w.printf("%s\t%s\t%s\t%s\t%s%n", fn.getEntryPoint(), fn.getName(), ins.getAddress(), t,
                            c == null ? "" : c.getName());
                        rows++;
                    }
                }
            }
        }
        println("call sites exported: " + rows);
    }
}
