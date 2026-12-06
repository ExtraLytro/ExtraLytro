// Pre-analysis: create functions/labels for monitor-command handlers and records.
// Reads re/build/labels.tsv ("<addr hex>\t<name>\t<func|data>\t<comment>"), written by re/labels.py.
// @category ExtraLytro
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.symbol.SourceType;
import java.nio.file.*;

public class LabelCommands extends GhidraScript {
    @Override
    protected void run() throws Exception {
        int funcs = 0, labels = 0;
        for (String line : Files.readAllLines(Paths.get(getScriptArgs()[0]))) {
            String[] f = line.split("\t", -1);
            if (f.length < 4) continue;
            Address a = toAddr(Long.parseLong(f[0], 16));
            if (currentProgram.getMemory().getBlock(a) == null) continue;
            if (f[2].equals("func")) {
                disassemble(a);
                Function fn = getFunctionAt(a);
                if (fn == null) fn = createFunction(a, f[1]);
                else fn.setName(f[1], SourceType.IMPORTED);
                if (fn != null) { fn.setComment(f[3]); funcs++; }
            } else {
                createLabel(a, f[1], true, SourceType.IMPORTED);
                labels++;
            }
        }
        println("command handlers: " + funcs + ", records: " + labels);
    }
}
