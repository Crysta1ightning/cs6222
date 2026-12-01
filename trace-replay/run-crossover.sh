#!/usr/bin/env bash
set -euo pipefail
crossover_env=${1:?environment path}
crossover_run_root=${2:?output root}
export PYTHONDONTWRITEBYTECODE=1
source "$crossover_env"
crossover_project="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$crossover_project"
mkdir -p "$crossover_run_root"
cp "$EXP_SETUP_REPORT" "$crossover_run_root/allocation-settings.json"
cp "$EXP_ENV_FILE" "$crossover_run_root/allocation-env.sh"
export OMP_PROC_BIND=FALSE
export OMP_WAIT_POLICY=PASSIVE
bash scripts/trace-replay/build-crossover-worker.sh "$crossover_run_root/stream-worker"
python scripts/trace-replay/crossover.py --seed 6222 \
  --rhos 0.5 --ratios 1 --modes normal,defer,skip --repeats 1 --layout full \
  --worker "$crossover_run_root/stream-worker" --output "$crossover_run_root/pilot"
python scripts/trace-replay/crossover.py --seed 6222 \
  --rhos 0,0.5,0.95 --ratios 0.125,0.5,2 --modes normal,defer,skip --repeats 3 --layout full \
  --worker "$crossover_run_root/stream-worker" --output "$crossover_run_root/main" --resume
