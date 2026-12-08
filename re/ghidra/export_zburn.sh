#!/bin/sh
set -e
cd "$(dirname "$0")/../.."
GHIDRA=${GHIDRA:-/f/tools/ghidra_12.2_PUBLIC}
export JAVA_HOME="${GHIDRA_JDK:-F:/tools/jdk25}"
export APPDATA="${GHIDRA_HOME_DIR:-F:/tools/ghidra-home}/Roaming" LOCALAPPDATA="${GHIDRA_HOME_DIR:-F:/tools/ghidra-home}/Local"
B=$(cd re/build && pwd -W)
"$GHIDRA/support/analyzeHeadless.bat" "$(cd re/project && pwd -W)" lytro_f01 \
  -process elf_0678a14.elf -noanalysis -scriptPath "$(cd re/ghidra && pwd -W)" \
  -postScript NameFromStrings.java "$B/functions_zburn.tsv" -log "$B/ghidra_zburn.log"
