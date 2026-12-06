// Post-analysis: name functions from re/build/candidates.tsv (written by re/candidates.py).
//   self    -> the (single) function referencing the string gets <name>
//   callee  -> the call made just before the error log is <name> (majority vote)
//   assert  -> the call that receives "Failed assertion" is AssertFail (majority)
//   fmt     -> calls receiving printf formats are tallied into a report
// MIPS detail: the string argument is often loaded in the delay slot of the log
// call itself (jal printf / addiu a0,...), so the log call is the first call at
// or after (ref - 4); the call that failed is the nearest call before that.
// Args: <candidates.tsv> <report.tsv>
// @category ExtraLytro
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
import java.io.PrintWriter;
import java.nio.file.*;
import java.util.*;

public class NameFromCalls extends GhidraScript {
    Listing listing;

    Address callTarget(Instruction ins) {
        if (ins == null || !ins.getFlowType().isCall()) return null;
        Address[] f = ins.getFlows();
        return f.length > 0 ? f[0] : null;
    }

    /** First call instruction at or after ref-4, within 12 instructions. */
    Instruction logCall(Instruction ref) {
        Instruction p = ref.getPrevious();
        if (p != null && p.getFlowType().isCall() && p.getAddress().add(4).equals(ref.getAddress())) return p;
        Instruction q = ref;
        for (int k = 0; k < 12 && q != null; k++, q = q.getNext())
            if (q.getFlowType().isCall()) return q;
        return null;
    }

    static String reg(String op) {
        return op.replace("$", "").trim().toLowerCase();
    }

    /**
     * True if the return value of `call` (v0, or a register copied from it) is
     * tested by a conditional branch before `until`. That is the shape of
     * "r = Foo(); if (r) log("Foo failed")", and rules out unrelated calls
     * (most often the previous log line).
     */
    boolean returnChecked(Instruction call, Address until) {
        Set<String> regs = new HashSet<>(List.of("v0"));
        Instruction p = call.getNext();                       // delay slot
        p = p == null ? null : p.getNext();
        for (int k = 0; k < 14 && p != null && p.getAddress().compareTo(until) <= 0; k++, p = p.getNext()) {
            if (p.getFlowType().isCall()) return false;       // another call clobbers v0
            String m = p.getMnemonicString().toLowerCase().replace("_", "");
            int n = p.getNumOperands();
            if (p.getFlowType().isConditional()) {
                for (int i = 0; i < n; i++)
                    if (regs.contains(reg(p.getDefaultOperandRepresentation(i)))) return true;
            } else if ((m.equals("move") || m.equals("or") || m.equals("addu") || m.equals("sltiu")
                    || m.equals("sltu") || m.equals("andi")) && n >= 2) {
                for (int i = 1; i < n; i++)
                    if (regs.contains(reg(p.getDefaultOperandRepresentation(i))))
                        regs.add(reg(p.getDefaultOperandRepresentation(0)));
            }
        }
        return false;
    }

    boolean isDefault(Function f) {
        return f.getSymbol().getSource() == SourceType.DEFAULT;
    }

    void rename(Function f, String name, String why) throws Exception {
        String nn = name;
        SymbolTable st = currentProgram.getSymbolTable();
        for (int k = 2; !st.getGlobalSymbols(nn).isEmpty(); k++) nn = name + "_" + k;
        f.setName(nn, SourceType.ANALYSIS);
        println("renamed " + f.getEntryPoint() + " -> " + nn + " (" + why + ")");
        String c = f.getComment();
        f.setComment((c == null ? "" : c + "\n") + "named by NameFromCalls: " + why);
    }

    @Override
    protected void run() throws Exception {
        listing = currentProgram.getListing();
        ReferenceManager rm = currentProgram.getReferenceManager();
        Map<String, Map<Address, Integer>> calleeVotes = new HashMap<>();
        Map<Address, Integer> assertVotes = new HashMap<>(), fmtVotes = new HashMap<>();
        Map<Address, Set<String>> selfNames = new HashMap<>();
        Map<Address, List<String>> samples = new HashMap<>();
        Map<Address, Set<Address>> selfRefs = new HashMap<>();   // string -> referencing functions
        Map<Address, String> selfStrName = new HashMap<>();
        int selfNamed = 0, calleeNamed = 0;

        for (String line : Files.readAllLines(Paths.get(getScriptArgs()[0]))) {
            String[] f = line.split("\t", -1);
            if (f.length < 3) continue;
            Address sa = toAddr(Long.parseLong(f[0], 16));
            String kind = f[1], name = f[2];
            for (Reference r : rm.getReferencesTo(sa)) {
                Instruction ins = listing.getInstructionAt(r.getFromAddress());
                if (ins == null) continue;
                Function fn = getFunctionContaining(ins.getAddress());
                if (fn == null) continue;
                switch (kind) {
                    case "self":
                        selfRefs.computeIfAbsent(sa, k -> new HashSet<>()).add(fn.getEntryPoint());
                        selfStrName.put(sa, name);
                        break;
                    case "callee": {
                        Instruction lc = logCall(ins);
                        Address stop = lc != null && lc.getAddress().compareTo(ins.getAddress()) < 0
                            ? lc.getAddress() : ins.getAddress();
                        Instruction p = listing.getInstructionBefore(stop);
                        for (int k = 0; k < 16 && p != null && fn.getBody().contains(p.getAddress()); k++, p = p.getPrevious()) {
                            Address t = callTarget(p);
                            if (t != null && (lc == null || !p.getAddress().equals(lc.getAddress()))) {
                                if (returnChecked(p, ins.getAddress().add(8)))
                                    calleeVotes.computeIfAbsent(name, x -> new HashMap<>()).merge(t, 1, Integer::sum);
                                break;
                            }
                        }
                        break;
                    }
                    case "assert":
                    case "fmt": {
                        Address t = callTarget(logCall(ins));
                        if (t != null) {
                            (kind.equals("assert") ? assertVotes : fmtVotes).merge(t, 1, Integer::sum);
                            List<String> l = samples.computeIfAbsent(t, x -> new ArrayList<>());
                            if (l.size() < 4 && f.length > 3) l.add(f[3]);
                        }
                        break;
                    }
                }
            }
        }

        // a name string only identifies its function if exactly one function uses it
        for (Map.Entry<Address, Set<Address>> e : selfRefs.entrySet()) {
            if (e.getValue().size() == 1)
                selfNames.computeIfAbsent(e.getValue().iterator().next(), k -> new HashSet<>())
                    .add(selfStrName.get(e.getKey()));
            else
                println("ambiguous name string '" + selfStrName.get(e.getKey()) + "': used by "
                    + e.getValue().size() + " functions, skipped");
        }
        // self: a function referencing exactly one own-name string
        for (Map.Entry<Address, Set<String>> e : selfNames.entrySet()) {
            Function fn = getFunctionAt(e.getKey());
            if (fn != null && isDefault(fn) && e.getValue().size() == 1) {
                rename(fn, e.getValue().iterator().next(), "references its own name string");
                selfNamed++;
            }
        }
        // callee: winner must hold a strict majority of the votes for that name,
        // and each target takes only one name (its best-supported one)
        Map<Address, String> best = new HashMap<>();
        Map<Address, Integer> bestScore = new HashMap<>();
        for (Map.Entry<String, Map<Address, Integer>> e : calleeVotes.entrySet()) {
            int total = e.getValue().values().stream().mapToInt(Integer::intValue).sum();
            Map.Entry<Address, Integer> top = Collections.max(e.getValue().entrySet(), Map.Entry.comparingByValue());
            if (top.getValue() * 2 <= total && total > 1) continue;
            if (top.getValue() > bestScore.getOrDefault(top.getKey(), 0)) {
                best.put(top.getKey(), e.getKey());
                bestScore.put(top.getKey(), top.getValue());
            }
        }
        // logging/assert helpers receive many format strings: never give them a callee name
        Set<Address> loggers = new HashSet<>();
        for (Map<Address, Integer> m : List.of(assertVotes, fmtVotes))
            m.forEach((a, v) -> { if (v >= 5) loggers.add(a); });
        for (Map.Entry<Address, String> e : best.entrySet()) {
            Function fn = getFunctionAt(e.getKey());
            if (loggers.contains(e.getKey())) {
                println("skipped " + e.getKey() + " for '" + e.getValue() + "': it is a logging helper");
                continue;
            }
            if (fn != null && isDefault(fn)) {
                rename(fn, e.getValue(), "called just before '" + e.getValue() + " failed/error' log ("
                    + bestScore.get(e.getKey()) + " site(s))");
                calleeNamed++;
            }
        }

        try (PrintWriter w = new PrintWriter(getScriptArgs()[1], "UTF-8")) {
            w.println("kind\ttarget\tcurrent_name\tvotes\tsample_strings");
            for (Map<Address, Integer> m : List.of(assertVotes, fmtVotes)) {
                String kind = m == assertVotes ? "assert" : "fmt";
                m.entrySet().stream().sorted((a, b) -> b.getValue() - a.getValue()).limit(25).forEach(e -> {
                    Function fn = getFunctionAt(e.getKey());
                    w.printf("%s\t%s\t%s\t%d\t%s%n", kind, e.getKey(), fn == null ? "?" : fn.getName(), e.getValue(),
                        String.join(" || ", samples.getOrDefault(e.getKey(), List.of())));
                });
            }
        }
        println("self-named: " + selfNamed + ", callee-named: " + calleeNamed
            + ", assert targets: " + assertVotes.size() + ", fmt targets: " + fmtVotes.size());
    }
}
