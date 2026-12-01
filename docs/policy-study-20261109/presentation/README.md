# Supported findings from the completed policy study

All **15 configurations at both scales are complete**: two tool conditions and
three repetitions per cell, totaling **180 validated measured trials**. Thirty
warmups and two pilots are excluded. Earlier interrupted allocations are not
pooled with this cohort. Raw measurements were revalidated on November 30, 2026;
this English summary was updated December 1. No new GPU measurements were made.

- [Seven-slide English presentation](policy-findings-en.pptx), including English speaker notes.
- [Full report and settings](../README.md), [all comparisons](../COMPARISONS.md).
- [Post-hoc phase statistics and raw-file hashes](characterization.json).

## Conclusion

**In this synthetic replay, reducing KV backup traffic does not guarantee lower
request latency. No consistent overall replay-time benefit over normal was
established for the tested controller variants.**

## Observed evidence

At 4x input scale with STREAM tools, relative to normal within each base policy:

| Base policy | Skip D2H change | Input-token reuse: normal to skip | Request latency: normal to skip |
|---|---:|---:|---:|
| Write-through | -37.8% | 65.9% to 47.5% | 377 to 505 ms (+34.1%) |
| Selective write-through | -68.0% | 71.5% to 43.0% | 375 to 498 ms (+32.8%) |

These are medians of three trial-level statistics. Reduced traffic coincides
with lower reuse and higher request latency. This is consistent with a
recomputation tradeoff, but does not isolate every causal factor.

In the 4x STREAM condition, defer variants record zero deferred decisions while
pressure overrides remain nonzero. WT defer/all has 24 median overrides; WT
victim and through-victim have 13 each. Selective victim variants record zero
partial selections at both scales. The measurements therefore do not establish
the benefit of mechanisms that this workload did not activate.

## Post-hoc reuse-tail analysis

One reuse-tail prompt position varies within each profile. Excluding that
position leaves three fixed-prompt tail requests per trial. Selection depends
only on prompt identity, not measured speed. Take the median over those three
requests, then the median across three trials:

| Profile / base policy | Normal, ms [trial min, max] | Skip, ms [trial min, max] |
|---|---:|---:|
| Baseline / WT | 43.1 [39.1, 43.8] | 46.0 [46.0, 46.5] |
| Baseline / selective WT | 42.7 [42.0, 46.1] | 46.0 [42.6, 46.3] |
| 4x / WT | 61.8 [61.7, 61.9] | 298.0 [297.4, 298.3] |
| 4x / selective WT | 42.9 [42.6, 43.3] | 255.9 [255.7, 258.7] |

Higher reuse-tail latency accompanies skip at the larger scale. This analysis is
exploratory, not independent confirmation. There are three trial replicates,
not nine independent samples; ranges are not confidence intervals. Fixed prompt
content does not make prior execution state or generated outputs identical.

## Limits on interpretation

- Four sessions, synthetic tokens/tools, a small model and a Blackwell MIG slice;
  these results do not establish behavior across all TraceLab workloads.
- Three repetitions per cell; no statistical significance claim.
- Tools run for fixed time windows. Replay time does not measure completion
  time for a fixed amount of original tool work. Inspect completed blocks per
  worker-second as well as latency and execution time.
- Total time includes roughly 5.3–5.5 seconds of counter settling. A long tool
  chain dominates replay time.
- Scaling also changes prefill, admission and fixed-host-cache pressure. It
  does not isolate physical DMA interference.
- No workload boundary where skip or defer reliably outperforms normal has
  been established. Such boundaries remain future experimental questions.

## Workload characterization follow-up

The [crossover study design](CROSSOVER_STUDY.md) adds request-timing localization
from the existing data and specifies a small controlled synthetic sweep. Its
new policy experiments have not been implemented or executed.

## Rebuild the analysis and slides

Run from the workspace containing scripts/. Raw files remain on the PACE host
and are excluded from Git. Use a separate presentation environment to avoid
changing the measured environment.

```bash
python scripts/trace-replay/characterize_results.py \
  --raw-root scripts/results/pace-6912917-rtx_pro_6000_blackwell-numa1-t12 \
  --output scripts/docs/policy-study-20261109/presentation/characterization.json

python -m pip install 'python-pptx==1.0.2'
python scripts/trace-replay/build_presentation.py \
  --output scripts/docs/policy-study-20261109/presentation/policy-findings-en.pptx
```

The slide builder needs only committed summaries, characterization and
provenance. It verifies input CSV hashes and raw-cohort hashes. Charts and tables
are editable PowerPoint objects; the font is Aptos and is not embedded.
