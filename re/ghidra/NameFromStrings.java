// Post-analysis: name unnamed functions from the __func__ strings they pass to their
// log/assert format strings ("%s():%d" etc.), note which source file each one
// references, and export the whole function list as TSV.
// Arg 0: output TSV path.
// @category ExtraLytro
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
import java.io.PrintWriter;
import java.util.*;
import java.util.regex.Pattern;

public class NameFromStrings extends GhidraScript {
    static final Pattern IDENT = Pattern.compile("[A-Za-z_][A-Za-z0-9_]{5,63}");
    // "[RfiFoo():" / "RfiFoo() failed" / "RfiFoo: msg" / "<<RfiFoo>>" -> RfiFoo
    static final Pattern PREFIX = Pattern.compile("^[\\[<]*([A-Za-z_][A-Za-z0-9_]{4,63})(\\(\\)|>>|:)\\s.*", Pattern.DOTALL);
    static final Pattern SRC = Pattern.compile(".*/[A-Za-z0-9_]+\\.(c|cpp)");

    String str(Address a) {
        Data d = getDataAt(a);
        if (d == null || !d.hasStringValue()) return null;
        Object v = d.getValue();
        return v == null ? null : v.toString();
    }

    @Override
    protected void run() throws Exception {
        Listing listing = currentProgram.getListing();
        ReferenceManager rm = currentProgram.getReferenceManager();
        Map<Function, List<String>> strs = new HashMap<>();
        Map<String, Set<Function>> users = new HashMap<>();
        for (Function fn : listing.getFunctions(true)) {
            List<String> l = new ArrayList<>();
            for (Instruction ins : listing.getInstructions(fn.getBody(), true)) {
                for (Reference r : ins.getReferencesFrom()) {
                    String s = str(r.getToAddress());
                    if (s != null) {
                        l.add(s);
                        users.computeIfAbsent(s, k -> new HashSet<>()).add(fn);
                    }
                }
            }
            strs.put(fn, l);
        }
        Set<String> used = new HashSet<>();
        for (Function fn : listing.getFunctions(true)) used.add(fn.getName());
        int named = 0;
        PrintWriter out = new PrintWriter(getScriptArgs()[0], "UTF-8");
        out.println("address\tname\tname_source\tsize\tsrc_file\tstrings");
        for (Function fn : listing.getFunctions(true)) {
            List<String> l = strs.get(fn);
            boolean hasFmt = false;
            String src = "";
            Set<String> cand = new LinkedHashSet<>();
            Map<String, Integer> pref = new HashMap<>();
            for (String s : l) {
                java.util.regex.Matcher m = PREFIX.matcher(s);
                if (m.matches() && !m.group(1).equals(m.group(1).toUpperCase()) && !m.group(1).equals(m.group(1).toLowerCase())
                        && (m.group(2).equals("()") || m.group(1).matches("(Rfi|I43_|Zr|Coach|Sensor|Lens|Mcu|Wlan|Wifi|Fs|Usb|Lua).*")))
                    pref.merge(m.group(1), 1, Integer::sum);
                if (s.contains("%s()") || s.contains("%s:") || s.contains("%s -") || s.contains("[%s]")) hasFmt = true;
                if (SRC.matcher(s).matches()) src = s;
                if (IDENT.matcher(s).matches() && !s.equals(s.toLowerCase()) && !s.equals(s.toUpperCase())
                        && users.get(s).size() <= 2) cand.add(s);
            }
            String how = fn.getSymbol().getSource() == SourceType.DEFAULT ? "default" : "imported";
            if (how.equals("default") && hasFmt && cand.size() == 1) {
                String n = cand.iterator().next();
                String nn = n;
                for (int k = 2; used.contains(nn); k++) nn = n + "_" + k;
                fn.setName(nn, SourceType.ANALYSIS);
                used.add(nn);
                how = "func_string";
                named++;
            }
            if (how.equals("default") && pref.size() == 1) {
                String n = pref.keySet().iterator().next();
                String nn = n;
                for (int k = 2; used.contains(nn); k++) nn = n + "_" + k;
                fn.setName(nn, SourceType.ANALYSIS);
                used.add(nn);
                how = "log_prefix";
                named++;
            }
            if (!src.isEmpty() && fn.getParentNamespace().isGlobal()) {
                String file = src.substring(src.lastIndexOf('/') + 1).replaceAll("\\.(c|cpp)$", "");
                Namespace ns = getNamespace(null, file);
                if (ns == null) ns = currentProgram.getSymbolTable().createNameSpace(null, file, SourceType.ANALYSIS);
                fn.setParentNamespace(ns);
            }
            if (!src.isEmpty()) {
                String c = fn.getComment();
                if (c == null || !c.contains(src)) fn.setComment((c == null ? "" : c + "\n") + "src: " + src);
            }
            String sample = String.join(" | ", l.subList(0, Math.min(3, l.size())))
                .replaceAll("\\p{Cntrl}", " ");
            if (sample.length() > 160) sample = sample.substring(0, 160);
            out.printf("%s\t%s\t%s\t%d\t%s\t%s%n", fn.getEntryPoint(), fn.getName(), how,
                fn.getBody().getNumAddresses(), src, sample);
        }
        out.close();
        println("functions named from __func__ strings: " + named);
    }
}
