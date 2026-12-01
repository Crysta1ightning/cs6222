# A small synthetic study to identify policy crossover conditions

Status: original design, not new performance results. The [implementation
and current run status](../../crossover-study/README.md) now describe the seeded
runner, revised axis targets and public-agent workload map. Existing data were
reanalyzed on December 1, 2026. No GPU allocation or new GPU trials were started.
All report and presentation text is English.

## Assessment of the current evidence

The 180-trial matrix is complete, but narrow for workload characterization:
the same four sessions at two input scales, three repeats per cell, a small
model, and timed memory-work surrogates. It supports observed tradeoffs, not a
workload-wide superiority claim or a crossover boundary. Increasing the input
scale changes several mechanisms together: prefill, admission, cache pressure
and safeguard activation. More rows in that same matrix would not isolate them.

The next contribution should be a conditional claim: measure when avoiding
interference outweighs extra waiting, delayed copying and any lost reuse.
An empty beneficial region is a valid result.

## What existing request timestamps can already localize

The [new timing localization](latency-localization.json) audits both complete
matrices before extracting metrics. It uses the same three fixed-prompt reuse
tails per trial as the prior post-hoc analysis, excluding the one varying-prompt
position in each profile. Each number below is a median across three
within-trial medians, for 4x inputs and STREAM tools:

| Policy | Client latency (ms) | Scheduler queue (ms) | Forward-to-prefill wall interval (ms) | Uncached prompt tokens |
|---|---:|---:|---:|---:|
| WT normal | 61.8 | 0.43 | 40.5 | 1 |
| WT skip | 298.0 | 0.40 | 249.9 | 10,197 |
| Selective WT normal | 42.9 | 1.08 | 35.0 | 17 |
| Selective WT skip | 255.9 | 0.28 | 249.4 | 10,197 |

The higher latency is accompanied by substantially more uncached input and a
longer scheduler forward-to-prefill interval, rather than a larger reported
scheduler queue. This is consistent with extra prefill/recomputation work.
It is stronger localization than whole-replay timing, but not isolated causal
attribution. The wall interval can include transfers, scheduling and execution;
it is not a pure GPU kernel timer. Upstream service overhead is not ruled out.
Medians of components are not additive and must not be summed into a latency
breakdown or used to assign a percentage of causality. Prompts are fixed, but
preceding cache and scheduling states can differ. These remain three trial
replicates, not nine independent samples.

Timestamp semantics were checked in
`sglang/python/sglang/srt/observability/req_time_stats.py`: `queue_time` is the
scheduler's accumulated waiting duration; the two prefill timestamps bracket
scheduler forward entry and first prefill completion. The script also exports
the wall interval from prefill completion to server request completion.

Reproduce the localization from the workspace containing scripts/:

```bash
python scripts/trace-replay/diagnose_latency.py \
  --raw-root scripts/results/pace-6912917-rtx_pro_6000_blackwell-numa1-t12 \
  --output scripts/docs/policy-study-20261109/presentation/latency-localization.json
```

## Experimental unit: a controlled two-session episode

Use the real patched SGLang server and policy implementation, not just a
standalone copy stressor. Start with WT normal versus WT defer/all. Add skip
only as a separate reuse-loss control after the primary comparison works.
Do not sweep all fifteen configurations again.

1. Reset GPU/host cache, drain pending work and establish counter baselines.
   Warm kernels/worker buffers outside timing without warming measured prefixes.
   Verify reset semantics; restart the owned server if a complete reset cannot
   be verified. A GPU-only flush is insufficient.
2. Session A issues a fixed-length prompt, then starts an acknowledged CPU tool
   with a **fixed number of STREAM blocks**, not a fixed deadline.
3. Session B issues a fixed-shape background inference request at a prescribed
   offset after the CPU worker starts. Its KV backups must occur while A's tool
   is active. A single session's own pre-tool inference can finish its copying
   before the tool even starts, so simply changing that session's duration ratio
   is not sufficient.
4. After the fixed CPU work and background request finish, execute a fixed
   eviction workload, if needed, then a fixed-length reuse probe for A. Keep the
   eviction stage identical within a comparison and include its time in the
   endpoint. Verify that the probe distinguishes GPU-resident hits, host
   restores and recomputation: high intended reuse alone does not prove that
   host backups were useful. Do not induce all eviction pressure during the
   CPU window, which could make every defer decision a forced flush.
5. Measure service completion, then outstanding backup drain separately. The
   primary endpoint is **settled episode makespan**, excluding fixed diagnostic
   counter-settling sleeps. Also show service makespan and drain cost so moving
   work past the measurement boundary cannot create a false win.

CPU work, input/output lengths and probe token IDs must be identical between
policies in a paired comparison. Build probe prefixes from predetermined token
IDs rather than model-generated history, avoiding output-dependent prompt
variation. Observed hits are an outcome, not an input to select trials.

## Tunable factors and quantitative definitions

| Factor | Definition / assignment | Why it matters |
|---|---|---|
| Intended reuse rho | Shared prefix tokens / fixed total probe tokens; targets 0, 0.5, 0.9 | Distinguishes savings from future reuse penalties without changing probe length |
| Work ratio kappa | C0 / I0: isolated CPU completion time divided by reference inference time; initial targets 0.5, 1, 2 | Determines whether CPU or inference can dominate the critical path |
| Phase offset delta | Background-request launch offset / C0; initially 0.25 | Creates overlap deliberately rather than hoping traces contain it |
| KV headroom | Free GPU tokens / actual token capacity, observed at admission and policy decisions | Determines whether defer remains eligible |
| Pending burst ratio | Peak pending tokens / effective pending threshold | Exposes batch-level forced flushes |
| Deferral-age ratio | C0 / configured maximum defer age | Distinguishes pressure limits from age expiration |

C0 and I0 are calibrated outside the policy comparison; never assign workloads
using durations measured under the candidate policy. Integer STREAM blocks make
ratios approximate, so report the achieved reference kappa as well as targets.
The realized overlap is an outcome and must also be recorded.

For the first sweep, keep model, inference token counts, worker cores, arrays,
backup burst workload, arrival schedule, GPU pool, host cache and safeguards
fixed. Calibrate so intended CPU durations fit below the original 2-second age
bound where feasible. Do not silently increase that bound or disable reserve
checks to obtain a win. If calibration cannot achieve the intended regime,
report it and redesign the pilot before freezing the main experiment.

Hold pressure moderate in the first sweep and verify actual deferral activity.
Later test high pressure at selected points to quantify when safeguards erase
that opportunity. Do not collapse headroom, reuse, concurrency and prompt length
into one ambiguous load parameter.

## Small, staged measurement budget

1. **Pilot anchors:** four corners plus the center of the rho-by-kappa grid.
   Two policies, three paired repetitions: **30 measured episode replays**.
   Include an excluded warmup and cache/reset validation. Freeze the design
   before collecting the main sweep, including any calibration changes.
2. **Complete the grid only if informative:** add the four edge midpoints,
   another **24 replays**, for a full 3-by-3 grid with 54 replays total.
   If every point has the same sign, report that region rather than expanding
   indefinitely to manufacture an intersection.
3. **Confirm any candidate crossing:** add independent paired repetitions on
   both sides, initially 5–10 pairs per selected point. Record this as a
   follow-up, not pooled hidden retries. If uncertainty remains, label the
   boundary inconclusive.

Three initial pairs are screening, not a significance guarantee. A short
synthetic episode may take seconds, but verified reset, model startups,
calibration and implementation can dominate. Allow roughly 1–2 hours or more
for an initial implementation/pilot; do not promise a fixed GPU runtime before
measuring two pilot cells. Queue time, model download and setup are additional.

AB/BA policy order should be balanced across independent paired blocks.
Randomize cell order within blocks and retain cold-state/reset evidence. If
reusing a server, verify cache and controller reset between episodes; otherwise
restart it and include that overhead in the resource budget, outside measured
service time. Never run competing policy servers concurrently on the same GPU.

## Negative controls and acceptance evidence

- Selected non-overlap runs: start B after the reference CPU window, preserving
  the requests and work. Compare the *change in the policy effect* rather than
  raw makespan across schedules, since changing overlap itself changes runtime.
- Selected waiting-tool controls: same reference window without memory stress,
  labeled as a different tool condition, not equal CPU work.
- Verify fixed block counts, complete numerical validation, exact token lengths
  and prompt hashes, placement, pending drain and worker cleanup.
- Log cache reuse/restores, uncached tokens, prefill wall time, CPU completion,
  backup volume/timestamps, queue age, deferred decisions and override reasons.
- Zero deferral or zero actual overlap is informative: retain and mark the point
  as mechanism-inactive. Do not discard it merely because it fails to favor the
  policy. Only correctness/measurement failures follow prespecified rejection
  criteria, and failed-attempt counts must be retained.
- Logical copy submission inside a CPU interval is not proof of physical DMA
  overlap. Profile a few representative points if making that mechanism claim;
  measure any profiling overhead separately.

## Plotting the crossover without inventing data

Define the directly measured policy effect per paired episode as:

`Delta = 100 * (T_policy / T_normal - 1)`

Use settled makespan for T. Negative means the policy is faster. Plot:

1. **Scatter/grid:** x = calibrated kappa, y = intended rho, color = median Delta;
   label every measured cell, with paired spread and mechanism-activity markers.
   Leave unmeasured cells blank. Do not fill a heatmap from five anchor points.
2. **Crossover slices:** x = kappa, y = Delta, one line per rho, with paired
   points/ranges and a zero reference line. Connecting lines are visual guides,
   not measured behavior between points.
3. **Mechanism panel:** uncached probe tokens, CPU slowdown and override rate
   for the same cells. Show service and drain costs separately.

An observed sign change between neighboring measured settings only brackets a
candidate crossover. Do not present an interpolated curve as an exact boundary.
Confirm both sides independently and mark uncertain or inactive regions. Even
if no policy wins, quantifying the recomputation cost, interference sensitivity
and forced-flush regime is a useful outcome.

## What is implemented versus proposed

Implemented now: CPU-only localization from all 180 existing trials. Existing
`contention_check.py --completion fixed-work` can test copy-only interference.
The two-session fixed-work episode, reset checks, paired runner and plots are
now implemented in `trace-replay/crossover.py` and `plot_crossover.py`; GPU
validation and measurements are pending resource allocation. The existing TraceLab runner remains a timed-tool replay;
changing a duration or CLI flag does not make it this experiment.
