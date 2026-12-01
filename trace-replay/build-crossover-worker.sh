#!/usr/bin/env bash
# Smaller DRAM working set permits distinct low CPU/inference ratios.
set -euo pipefail
cd "$(dirname "$0")/../memory-experiment"
crossover_cc=${CC:-gcc}
crossover_elements=${CROSSOVER_ARRAY_ELEMENTS:-16777216}
crossover_output=${1:?Usage: build-crossover-worker.sh ABSOLUTE_OUTPUT_BINARY}
[[ "$crossover_elements" =~ ^[0-9]+$ ]] || exit 2
mkdir -p "$(dirname "$crossover_output")"
flags=(-O3 -fopenmp "-DSTREAM_ARRAY_SIZE=$crossover_elements" -DNTIMES=2)
printf '%q ' "$crossover_cc" "${flags[@]}" stream-worker.c -o "$crossover_output" > "${crossover_output}.build.txt"
printf '\n' >> "${crossover_output}.build.txt"
"$crossover_cc" "${flags[@]}" stream-worker.c -o "$crossover_output"
"$crossover_cc" --version > "${crossover_output}.compiler.txt"
sha256sum stream-worker.c stream.c "$crossover_output" > "${crossover_output}.sha256.txt"
