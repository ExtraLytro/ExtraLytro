// Post-analysis: name the C functions behind the on-camera Lua API.
// The firmware registers each rfi.* binding as a Lua global "___<name>"
// (lua_pushcclosure(L, fn, 0); lua_setfield(L, LUA_GLOBALSINDEX, "___<name>")).
// For every code reference to a "___<name>" string, look back a few instructions
// for a reference to code (the fn pointer) and name it rfi_<name>.
// @category ExtraLytro
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
import ghidra.program.model.util.CodeUnitInsertionException;

public class NameLuaBindings extends GhidraScript {
    @Override
    protected void run() throws Exception {
        Listing listing = currentProgram.getListing();
        ReferenceManager rm = currentProgram.getReferenceManager();
        int named = 0, missed = 0;
        for (Data d : listing.getDefinedData(true)) {
            if (!d.hasStringValue() || d.getValue() == null) continue;
            String s = d.getValue().toString();
            if (!s.matches("___[a-z][a-z0-9_]{1,40}")) continue;
            for (Reference r : rm.getReferencesTo(d.getAddress())) {
                Instruction ins = listing.getInstructionAt(r.getFromAddress());
                if (ins == null) continue;
                Address fnAddr = null;
                Instruction p = ins;
                for (int k = 0; k < 14 && p != null && fnAddr == null; k++) {
                    for (Reference pr : p.getReferencesFrom()) {
                        if (pr.getToAddress().equals(d.getAddress())) continue;
                        Instruction tgt = listing.getInstructionAt(pr.getToAddress());
                        if (tgt != null && !pr.getReferenceType().isCall() && !pr.getReferenceType().isJump()
                                && !pr.getReferenceType().isFlow()) {
                            fnAddr = pr.getToAddress();
                            break;
                        }
                    }
                    p = p.getPrevious();
                }
                if (fnAddr == null) { missed++; println("no fn ptr found for " + s + " at " + ins.getAddress()); continue; }
                Function fn = getFunctionAt(fnAddr);
                if (fn == null) fn = createFunction(fnAddr, null);
                if (fn == null) { missed++; continue; }
                fn.setName("rfi_" + s.substring(3), SourceType.ANALYSIS);
                fn.setComment("Lua binding: global " + s + " (exposed via the rfi.* table)");
                named++;
            }
        }
        println("Lua bindings named: " + named + ", missed: " + missed);
    }
}
