# Controlled policy crossover and agent workload characterization

Status (December 1, 2026): the seeded runner, strict validators, plotter and
public-trace characterization are implemented. GPU requests are queued; **new
synthetic policy results are not yet available**. The earlier 180-trial TraceLab
replay cohort remains complete and separate. Check the current run's
`progress.json` and `driver-state.json`, rather than treating this document as
proof that new measurements completed.

## Why use both real traces and synthetic episodes?

TraceLab supplies ecological context: where available recorded agent workloads
lie and how the previous four-session subset differs. The controlled episode
isolates mechanisms and possible crossover regions. Neither alone establishes
production-agent speedup. Synthetic tools run fixed memory work, not original
Bash, search or file I/O. Results must be presented as conditional sensitivity,
with a later trace validation near any credible crossover.

## Public trace findings and coverage

[Workload-position figure](agents/agent-workload-map.svg),
[session proxies](agents/agent-session-proxies.csv),
[coverage and model summaries](agents/agent-workload-summary.json).

The SHA256-pinned public TraceLab v0.0.1 release has 357,161 rows. Usable timing
is available in 277,208 tool-bearing rounds, covering 3,679 sessions and 19 model
labels. Exclusions: 37,354 no-tool rounds, 11,028 missing/invalid tool timestamps,
31,433 missing pre-tool input timestamps, 12 invalid token records and 126
nonpositive proxy intervals. These counts sum to the full release; there is no
silent timing imputation.

| Model label | Sessions with usable timing | Median tool/response wall proxy | Median reported prefix fraction |
|---|---:|---:|---:|
| claude-haiku-4-5-20251001 | 733 | 0.153 | 88.9% |
| claude-opus-4-7 | 683 | 0.718 | 94.3% |
| gpt-5.4 | 500 | 0.120 | 92.7% |
| gpt-5.5 | 475 | 0.138 | 94.1% |
| claude-opus-4-6 | 400 | 2.099 | 88.2% |
| claude-sonnet-4-6 | 257 | 0.598 | 93.1% |

Model names are labels in this release, not an independently verified inventory
of currently deployed agents. The extraction uses all eligible rows; no random
subsampling is used. Session medians describe the distribution of sessions,
not token-weighted population means.

The trace x-coordinate is the sum of **unions of tool wall intervals** divided
by the sum of latest-input-to-first-tool-emission wall intervals, over usable
tool-bearing rounds in a session. Parallel tools are not double-counted.
The CSV also provides the reciprocal response/tool ratio. This excludes timing
that cannot be assigned reliably to these intervals.

The trace y-coordinate is reported prefix tokens divided by input tokens,
weighted within each session. Claude's reported cache-read fraction is exported
separately where present. The prefix fraction is a reuse proxy, not our host
cache hit rate or the exact future shared-prefix intervention.

**Tool wall time is not measured CPU work**, and pre-tool response wall includes
network, queueing and serving overhead rather than isolated GPU inference.
Hollow trace markers must not be interpreted as exact placement inside a
calibrated synthetic benefit region. High prefix fractions support examining
reuse costs, but do not by themselves prove why a policy fails.

## Controlled episode and axes

The implementation uses real Qwen3-0.6B inference with the patched SGLang
write-through controller. Main comparison: normal versus defer/all. Skip is an
additional reuse-loss control, not a replacement for that comparison.

1. Verify full GPU/host cache reset and drain, then establish counter baselines.
2. A cold request A is followed by acknowledged **fixed-block** STREAM work.
3. Cold request B starts at 0.25 times calibrated CPU duration after the actual
   worker start. Its backups may overlap CPU work; actual overlap/submissions
   and inactive points are recorded rather than assumed.
4. After B and CPU work finish, two fixed fresh eviction requests run, followed
   by a fixed-length probe sharing a prescribed prefix of **B's predetermined
   input IDs**. B is probed because its backup is the one affected during tool
   activity; A's backup can already finish before the tool begins.
5. Primary endpoint: time from A's start through the probe and first verified
   drained state. Subsequent stability polling and five-second HTTP counter
   settlement are excluded. Late backup activity invalidates the proposed drain
   endpoint. Service and drain costs are also exported separately.

| Setting | Value |
|---|---|
| Seed / pair repetitions | 6222 / 3 |
| Intended probe prefix reuse rho | 0, 0.5, 0.95 |
| Target isolated CPU/inference ratios | 0.125, 0.5, 2 |
| Background request | 3,072 input / 256 output tokens |
| A / probe outputs | 8 tokens each |
| Probe input length | 3,072 tokens for every rho |
| Eviction workload | two fresh 8,192-input / 8-output requests |
| GPU token pool / context | 16,384 / 12,288 |
| Reserve / configured pending threshold | 2,048 / 8,192 tokens |
| Maximum defer age | original 2 seconds |
| CPU worker | three disjoint physical cores, one persistent worker |
| STREAM arrays / block iterations | 16,777,216 elements, 384 MiB total, NTIMES=2 |
| Model/tokenizer revision | c1899de289a04d12100db370d81485cdf75e47ca |

The smaller DRAM working set permits shorter blocks than the older 1.5 GiB
worker. It must still exceed relevant cache capacity; hardware/cache metadata
and calibrated quantum should be reviewed on the allocated node. This is a new
controlled cohort, not a continuation of the old four-worker replay.

Calibration uses five isolated inference samples and five one-block CPU samples,
then three samples per selected integer block count. Pending copies are drained
before CPU calibration. Report achieved ratios, not just targets. If multiple
targets quantize to identical work counts, calibration rejects the design; use a
new pilot with changed settings rather than silently relabeling duplicate work.
Age and pressure protections remain active; their overrides are measurements.
The synthetic input ratios were chosen to include the high reuse and low
wall-time ratios observed among major trace model groups, not to select a win.

## Run and resume

Run from the workspace containing `scripts/`, `sglang/` and `.venv/`. First use
the [allocation and environment manual](../../trace-replay/REPRODUCE.md)
and the setup helper to obtain a verified NVIDIA allocation with 16 physical
cores and 64 GB RAM. Never reuse old CPU IDs or source another job's environment.
Keep its allocation-owning shell in tmux. Reports record GPU UUID/MIG identity,
NUMA, CPU placement, packages, source/binary hashes and exact settings.

```bash
# Inside the verified compute environment:
export PYTHONDONTWRITEBYTECODE=1
bash scripts/trace-replay/build-crossover-worker.sh "$EXP_RESULTS/crossover-worker"

# Small excluded pilot; inspect reset, counters, activity and validation first.
python scripts/trace-replay/crossover.py \
  --output "$EXP_RESULTS/crossover-pilot" --worker "$EXP_RESULTS/crossover-worker" \
  --seed 6222 --rhos 0.5 --ratios 1 --modes normal,defer,skip \
  --repeats 1 --layout full

# Full 3x3 grid: 81 episodes; 54 are the primary normal/defer comparison.
python scripts/trace-replay/crossover.py \
  --output "$EXP_RESULTS/crossover-main" --worker "$EXP_RESULTS/crossover-worker" \
  --seed 6222 --rhos 0,0.5,0.95 --ratios 0.125,0.5,2 \
  --modes normal,defer,skip --repeats 3 --layout full --resume
```

`run-crossover.sh ENV_FILE OUTPUT_ROOT` runs that pilot and full grid in sequence,
recording allocation settings and build metadata. It stops on a failure; a
successful CPU test suite is not GPU acceptance. No result is published into
`episodes/` until complete worker validation and process reaping succeed.
Failed raw attempts remain in `unvalidated/` and logs. Do not erase a failed
attempt or relax criteria to obtain a crossing.

`--layout anchors` limits the run to corners plus center. To add points, repeat
with `--resume`, the same output directory, seed, modes, allocation and worker,
and expanded `--rhos` / `--ratios` lists. Existing episodes are checked and kept;
only missing points/repetitions run. New ratio calibrations are appended without
changing the original inference reference. Code, settings, placement or GPU/job
changes require a new cohort. Do not pool raw trials across allocations. Keep
per-cohort paired controls and plots if future points require a new allocation.

## Regenerate trace characterization and figures

Use a separate CPU plotting environment with `matplotlib==3.9.4`; the benchmark
venv must not be upgraded just to draw figures. The source downloader verifies
the published release SHA256; pass its local file to the extractor.

```bash
python scripts/trace-replay/characterize_agents.py \
  --source /path/to/verified/syfi_coding_trace.jsonl.gz \
  --output scripts/results/agent-characterization --seed 6222

python scripts/trace-replay/plot_crossover.py \
  --agents scripts/results/agent-characterization \
  --study "$EXP_RESULTS/crossover-main" \
  --output "$EXP_RESULTS/crossover-figures"
```

Omit `--study` to draw the trace map while GPU work is pending. SVG, PNG and PDF
are generated. Complete matched pairs produce:

- `crossover-grid`: measured points only; no fabricated surface between cells.
- `crossover-slices`: paired changes with min/max whiskers, not confidence intervals.
- `mechanism-panels`: paired CPU and probe latency changes, plus override counts.
- `agent-overlay-*`: colored controlled points plus hollow/gray trace proxies.
- `episode-timeline`: real request/CPU intervals and logical submission ticks,
  not invented physical DMA bars.
- `paired-effects.csv`: seed, axes, paired endpoint changes, probe cost, CPU
  slowdown, overlap, deferrals, overrides and drain costs for further analysis.

The plotted effect is `100 * (T_policy / T_normal - 1)` within each seed/repeat/cell.
Negative is faster. Pair prompts, output lengths and exact CPU block counts must
match. Missing controls remain missing. A sign change only brackets a candidate
crossing; confirm both sides with additional independent pairs before claiming
a stable boundary. Mechanism-inactive points remain in the report.

## Current resource automation

The task-owned tmux session is `cs6222-crossover` on
`login-ice-gnr-1.pace.gatech.edu`. Multiple same-settings NVIDIA requests race;
only the first granted allocation is retained, and other task-owned requests
are cancelled. The automatic driver waits for setup readiness, then runs the
pilot, grid and plots. It does not cancel unrelated jobs. Authoritative state:
`scripts/results/crossover-20261201/resource-race.json`, `driver-state.json`,
and `compute-driver.log`. An allocation can be granted but fail readiness;
such a failure is not a successful experiment and requires inspection.

New operational output is stored on shared scratch via the workspace symlink
`scripts/results/crossover-20261201`. Archive completed raw data to durable
storage before the site scratch retention deadline. Earlier raw studies remain
in their original home directories.
