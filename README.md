# HiCache policy experiments

Compare all **15** meaningful combinations of three base write policies and
normal, skip, defer/all, defer/victim, or defer/through-victim control.

- [Controlled crossover study and agent workload map](docs/crossover-study/README.md):
  seeded extensible axes, fixed-work episodes, paired plots and trace proxies.
- [Experiment command entry point](trace-replay/experiments.py): `prepare`, `run`,
  `report`, `plot`, `hierarchy`, `check-environment`, and `verify-reference`.
- [Reproduction manual](trace-replay/REPRODUCE.md): allocate resources, install
  the controller patch, prepare workloads, run/resume, audit and draw figures.
- [Policy definitions and measurement limits](trace-replay/POLICY_MATRIX.md).
- [English presentation and evidence summary](docs/policy-study-20261109/presentation/README.md):
  seven editable slides and request-phase analysis.
- [Completed baseline and 4× study](docs/policy-study-20261109/README.md): all
  15 combinations at each scale, 180 validated trials, settings and interpretation.
- [Historical November 5 results](docs/policy-study/README.md): 13 of 15 complete
  configurations, 78 validated trials, and the exact remaining work.
- [Trace replay details](trace-replay/README.md).
- [Standalone memory experiments](memory-experiment/README.md).

Results directories, downloaded traces, compiled workers and local environments
are excluded from Git. The report under `docs/` contains a compact validated
summary and figure examples. A queued or interrupted run is never a completed
experiment.
