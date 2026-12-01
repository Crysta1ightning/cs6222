"""CPU-only post-hoc timing localization; wall intervals are not GPU kernel times."""
import argparse
import collections
import hashlib
import json
import math
from pathlib import Path
import statistics

import matrix_summary


def key(q):
    return (q['session_id'], str(q['round_index']), q['phase'])


def request_metrics(q):
    m = q['meta_info']
    result = dict(client_ms=1000*q['latency_seconds'],
        scheduler_queue_ms=1000*m['queue_time'],
        forward_to_prefill_wall_ms=1000*(m['prefill_finished_time']-m['forward_entry_time']),
        after_prefill_server_wall_ms=1000*(m['request_finished_ts']-m['prefill_finished_time']),
        uncached_prompt_tokens=q['prompt_tokens']-q['cached_tokens'])
    if any(not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 for v in result.values()):
        raise ValueError('Missing, negative or nonfinite timing/token measurement')
    return result


def diagnose(root):
    output = dict(method='Per-request measurements -> within-trial medians -> medians and min/max across three trials.',
        limitation='Post-hoc localization, not causal attribution. Component medians are not additive. Scheduler prefill wall time is not isolated GPU compute time.',
        timestamp_definition_source='sglang/python/sglang/srt/observability/req_time_stats.py', profiles={})
    for profile in ('baseline', 'token4x'):
        _, validation = matrix_summary.load(root/profile/'matrix')
        if len(validation) != 90:
            raise ValueError('Expected a complete 90-trial profile')
        documents = [(p, json.loads(p.read_text())) for p in sorted({Path(v['path']) for v in validation})]
        prompts = collections.defaultdict(set)
        for _, data in documents:
            for trial in data['trials']:
                for q in trial['requests']:
                    prompts[key(q)].add(q['prompt_sha256'])
        varying = {k for k, hashes in prompts.items() if len(hashes)>1}
        rows = []
        for path, data in documents:
            for phase in ('trace', 'fixed_prompt_tail'):
                samples = collections.defaultdict(list)
                count = []
                for trial in data['trials']:
                    selected = [q for q in trial['requests'] if
                        (phase=='trace' and q['phase']=='trace') or
                        (phase=='fixed_prompt_tail' and q['phase']=='post_tool_tail' and key(q) not in varying)]
                    if not selected:
                        raise ValueError('No requests in phase')
                    count.append(len(selected))
                    metrics = [request_metrics(q) for q in selected]
                    for name in metrics[0]:
                        samples[name].append(statistics.median(q[name] for q in metrics))
                if len(set(count)) != 1 or len(count) != 3:
                    raise ValueError('Changed request shapes or trial count')
                rows.append(dict(configuration='--'.join((data['write_policy'],data['controller_mode'],data['queue_policy'])),
                    condition=data['tool_workload'],phase=phase,requests_per_trial=count[0],
                    metrics={name:dict(n=len(v),median=statistics.median(v),min=min(v),max=max(v),trial_medians=v)
                             for name,v in samples.items()}))
        output['profiles'][profile] = dict(accepted_trials=90,
            excluded_variable_prompt_positions=[list(k) for k in sorted(varying)], rows=rows,
            raw_files=[dict(path=str(p.relative_to(root)),sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p,_ in documents])
    return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--raw-root',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    result=diagnose(args.raw_root.resolve())
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2)+'\n')
    print(f'Localized request timings for 180 accepted trials: {args.output}')


if __name__=='__main__':
    main()
