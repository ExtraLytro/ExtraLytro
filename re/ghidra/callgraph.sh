#!/bin/sh
# Export the main program's call graph to re/build/callgraph_main.tsv (read-only).
set -e
cd "$(dirname "$0")/../.."
GHIDRA=${GHIDRA:-/f/tools/ghidra_12.2_PUBLIC}
export JAVA_HOME="${GHIDRA_JDK:-F:/tools/jdk25}"
export APPDATA="${GHIDRA_HOME_DIR:-F:/tools/ghidra-home}/Roaming" LOCALAPPDATA="${GHIDRA_HOME_DIR:-F:/tools/ghidra-home}/Local"
B=$(cd re/build && pwd -W)
"$GHIDRA/support/analyzeHeadless.bat" "$(cd re/project && pwd -W)" lytro_f01 \
  -process elf_0002940.elf -noanalysis -readOnly -scriptPath "$(cd re/ghidra && pwd -W)" \
  -postScript ExportCallGraph.java "$B/callgraph_main.tsv" -log "$B/ghidra_callgraph.log" 2>&1 \
  | grep -E "ExportCallGraph.java>|ERROR|error:" || true
