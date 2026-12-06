#!/bin/sh
# Build the Ghidra project for the stock F01 firmware (headless).
# Prereqs: re/carve.py, re/cmdtable.py and re/labels.py have been run.
# Env: GHIDRA (default /f/tools/ghidra_12.2_PUBLIC), GHIDRA_JDK (default F:/tools/jdk25; needs Java 25+).
set -e
cd "$(dirname "$0")/../.."
GHIDRA=${GHIDRA:-/f/tools/ghidra_12.2_PUBLIC}
export JAVA_HOME="${GHIDRA_JDK:-F:/tools/jdk25}"
export PATH="/f/tools/jdk25/bin:$PATH"
# Keep Ghidra settings/OSGi cache off AppData (its Felix cache fails to initialise there in this setup).
export APPDATA="${GHIDRA_HOME_DIR:-F:/tools/ghidra-home}/Roaming" LOCALAPPDATA="${GHIDRA_HOME_DIR:-F:/tools/ghidra-home}/Local"
mkdir -p re/project
B=$(cd re/build && pwd -W 2>/dev/null || pwd)
"$GHIDRA/support/analyzeHeadless.bat" "$(cd re/project && pwd -W)" lytro_f01 \
  -import re/build/elf_0002940.elf -overwrite \
  -scriptPath "$(cd re/ghidra && pwd -W)" \
  -preScript AddSegments.java "$B/segments.txt" \
  -preScript LabelCommands.java "$B/labels.tsv" \
  -postScript NameLuaBindings.java \
  -postScript NameFromCalls.java "$B/candidates.tsv" "$B/callreport_main.tsv" \
  -postScript NameFromStrings.java "$B/functions_main.tsv" \
  -log "$B/ghidra_main.log"
"$GHIDRA/support/analyzeHeadless.bat" "$(cd re/project && pwd -W)" lytro_f01 \
  -import re/build/elf_0000940.elf -overwrite \
  -scriptPath "$(cd re/ghidra && pwd -W)" \
  -postScript NameFromStrings.java "$B/functions_boot.tsv" \
  -log "$B/ghidra_boot.log"
