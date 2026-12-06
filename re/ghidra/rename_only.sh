#!/bin/sh
# Re-run only the naming/export post-script on the already-analysed programs.
set -e
cd "$(dirname "$0")/../.."
GHIDRA=${GHIDRA:-/f/tools/ghidra_12.2_PUBLIC}
export JAVA_HOME="${GHIDRA_JDK:-F:/tools/jdk25}"
export APPDATA="${GHIDRA_HOME_DIR:-F:/tools/ghidra-home}/Roaming" LOCALAPPDATA="${GHIDRA_HOME_DIR:-F:/tools/ghidra-home}/Local"
B=$(cd re/build && pwd -W)
for p in main:elf_0002940.elf boot:elf_0000940.elf; do
  "$GHIDRA/support/analyzeHeadless.bat" "$(cd re/project && pwd -W)" lytro_f01 \
    -process "${p#*:}" -noanalysis -scriptPath "$(cd re/ghidra && pwd -W)" \
    -postScript LabelCommands.java "$B/labels.tsv" -postScript NameLuaBindings.java -postScript NameFromCalls.java "$B/candidates.tsv" "$B/callreport_${p%%:*}.tsv" -postScript NameFromStrings.java "$B/functions_${p%%:*}.tsv" -log "$B/ghidra_rename.log"
done
