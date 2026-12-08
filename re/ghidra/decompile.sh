#!/bin/sh
# Decompile functions of the main program to C (read-only).
# Usage: re/ghidra/decompile.sh <outdir> <addr>[+<addr>...]
# Output contains Lytro code: keep it under re/build/ (gitignored).
set -e
cd "$(dirname "$0")/../.."
GHIDRA=${GHIDRA:-/f/tools/ghidra_12.2_PUBLIC}
export JAVA_HOME="${GHIDRA_JDK:-F:/tools/jdk25}"
export APPDATA="${GHIDRA_HOME_DIR:-F:/tools/ghidra-home}/Roaming" LOCALAPPDATA="${GHIDRA_HOME_DIR:-F:/tools/ghidra-home}/Local"
mkdir -p "$1"
OUT=$(cd "$1" && pwd -W)
B=$(cd re/build && pwd -W)
"$GHIDRA/support/analyzeHeadless.bat" "$(cd re/project && pwd -W)" lytro_f01 \
  -process elf_0002940.elf -noanalysis -readOnly -scriptPath "$(cd re/ghidra && pwd -W)" \
  -postScript DecompileFuncs.java "$OUT" "$2" -log "$B/ghidra_decompile.log" 2>&1 \
  | grep -E "DecompileFuncs.java>|ERROR|error:" || true
