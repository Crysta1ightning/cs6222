"""Post-hoc request-phase characterization of complete policy matrices (CPU only).

No new measurements are made. Trial medians remain the unit of repetition.
"""
import argparse
import hashlib
import json
from pathlib import Path
import statistics

import matrix_summary


def stats(values):
    return dict(n=len(values), median=statistics.median(values), min=min(values), max=max(values))


def identity(request):
    return (request['session_id'], str(request['round_index']), request['phase'])


def characterize(root):
    result = dict(analysis='Post-hoc, descriptive; no new GPU runs or significance test.',
        unit='Three trial-level medians per cell; request counts are not independent replicates.', profiles={})
    for profile in ('baseline', 'token4x'):
        matrix = root / profile / 'matrix'
        _, validation = matrix_summary.load(matrix)
        if len(validation) != 90:
            raise ValueError(f'{profile}: expected 90 accepted trials')
        paths = sorted({Path(v['path']) for v in validation})
        documents = [(path, json.loads(path.read_text())) for path in paths]
        prompts = {}
        for _, data in documents:
            for trial in data['trials']:
                for request in trial['requests']:
                    prompts.setdefault(identity(request), set()).add(request['prompt_sha256'])
        varying = {key for key, hashes in prompts.items() if len(hashes) > 1}
        rows = []
        raw_hashes = []
        for path, data in documents:
            raw_hashes.append(dict(path=str(path.relative_to(root)),
                sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
            config = '--'.join((data['write_policy'], data['controller_mode'], data.get('queue_policy', 'all')))
            for phase in ('trace', 'post_tool_tail', 'post_tool_tail_fixed_prompt'):
                latencies, reuse, counts = [], [], []
                for trial in data['trials']:
                    requests = [q for q in trial['requests'] if
                        (q['phase'] == phase or (phase == 'post_tool_tail_fixed_prompt' and
                         q['phase'] == 'post_tool_tail' and identity(q) not in varying))]
                    if not requests:
                        raise ValueError(f'{profile}/{config}/{phase}: no requests')
                    counts.append(len(requests))
                    latencies.append(statistics.median(q['latency_seconds'] for q in requests)*1000)
                    reuse.append(sum(q['cached_tokens'] for q in requests)/sum(q['prompt_tokens'] for q in requests))
                if len(set(counts)) != 1 or len(latencies) != 3:
                    raise ValueError('Changed phase shapes or repetition count')
                rows.append(dict(configuration=config, condition=data['tool_workload'], phase=phase,
                    requests_per_trial=counts[0], trial_latency_medians_ms=latencies,
                    latency_ms=stats(latencies), input_reuse=stats(reuse)))
        plan = documents[0][1]['plan']
        steps = [s for session in plan['sessions'] for s in session['steps']]
        durations = [t['duration_seconds'] for s in steps for t in s['tools']]
        result['profiles'][profile] = dict(accepted_trials=len(validation),
            prompt_varying_positions=[list(x) for x in sorted(varying)],
            trace_rounds=len(steps), tools=len(durations), tool_duration_seconds=stats(durations),
            planned_trace_input_tokens=sum(s['input_len']+s['prefix_len'] for s in steps),
            planned_trace_output_tokens=sum(s['output_len'] for s in steps),
            rows=rows, raw_files=raw_hashes)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--raw-root', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    result = characterize(args.raw_root.resolve())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2)+'\n')
    print(f'Wrote phase characterization of 180 accepted trials to {args.output}')


if __name__ == '__main__':
    main()
