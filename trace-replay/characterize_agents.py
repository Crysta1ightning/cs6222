"""Locate public agent traces using explicitly labeled wall-time/reuse proxies.

Never interpret tool elapsed time as measured CPU work or pre-tool response wall
as isolated GPU inference. Coverage and missing timing are reported.
"""
import argparse
import bisect
import collections
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
import statistics

from prepare import SHA256, rows, timestamp


def span_union(spans):
    merged=[]
    for a,b in sorted(spans):
        if merged and a<=merged[-1][1]:merged[-1][1]=max(b,merged[-1][1])
        else:merged.append([a,b])
    return sum(b-a for a,b in merged)


def quantiles(values):
    ordered=sorted(values)
    def q(p):
        x=p*(len(ordered)-1);i=int(x);j=min(i+1,len(ordered)-1)
        return ordered[i]+(ordered[j]-ordered[i])*(x-i)
    return dict(n=len(ordered),p10=q(.1),p25=q(.25),median=q(.5),p75=q(.75),p90=q(.9))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--seed',type=int,default=6222,help='Recorded for plot/sample reproducibility; extraction uses all rows')
    args=p.parse_args();h=hashlib.sha256()
    with args.source.open('rb') as f:
        for b in iter(lambda:f.read(1<<20),b''):h.update(b)
    if h.hexdigest()!=SHA256:raise ValueError('Source differs from pinned public release')
    reference=Path(__file__).resolve().parents[1]/'docs/policy-study-20261109/baseline/plan.json'
    selected_keys=set()
    if reference.exists():
        plan=json.loads(reference.read_text())
        selected_keys={(ss['provider'],ss['session_id'],step['round_index']) for ss in plan['sessions'] for step in ss['steps']}
    subset={}
    counts=collections.Counter();sessions={};round_bins=collections.Counter();tools=collections.Counter()
    for row in rows(args.source):
        counts['all_rows']+=1
        total=row.get('input_tokens_total');prefix=row.get('prefix_tokens')
        if not isinstance(total,(int,float)) or total<=0 or not isinstance(prefix,(int,float)) or not 0<=prefix<=total:
            counts['invalid_tokens']+=1;continue
        if not row.get('tools'):counts['no_tools']+=1;continue
        tools.update(t.get('tool_name','unknown') for t in row['tools'])
        spans=[];missing=False
        for t in row['tools']:
            a,b=timestamp(t.get('emitted_at')),timestamp(t.get('result_at'))
            if a is None or b is None or b<=a:missing=True;break
            spans.append((a,b))
        if missing:counts['missing_or_invalid_tool_timestamps']+=1;continue
        first=min(a for a,b in spans)
        inputs=[timestamp(e['timestamp']) for e in row.get('timing_events',[]) if
            e.get('timestamp') and e.get('event_type') in ('user_message','tool_result')]
        inputs=[t for t in inputs if t<=first]
        if not inputs:counts['missing_pretool_input_timestamp']+=1;continue
        response=first-max(inputs);tool=span_union(spans)
        if response<=0 or tool<=0:counts['nonpositive_proxy_interval']+=1;continue
        ratio=tool/response;rho=prefix/total
        if (row['provider'],row['session_id'],row['round_index']) in selected_keys:
            ss=subset.setdefault(row['session_id'],dict(provider=row['provider'],model=row.get('model'),tool=0,response=0,prefix=0,input=0,rounds=0))
            ss['tool']+=tool;ss['response']+=response;ss['prefix']+=prefix;ss['input']+=total;ss['rounds']+=1
        key=(row['provider'],row.get('model') or 'unknown',row['session_id'])
        s=sessions.setdefault(key,dict(tool_seconds=0,response_seconds=0,prefix=0,input=0,rounds=0,cache_read=0,cache_read_observed=0))
        s['tool_seconds']+=tool;s['response_seconds']+=response;s['prefix']+=prefix;s['input']+=total;s['rounds']+=1
        cache=row.get('claude_cache_read_input_tokens')
        if isinstance(cache,(int,float)):s['cache_read']+=cache;s['cache_read_observed']+=total
        xb=max(0,min(71,int((math.log10(ratio)+4)*9)));yb=min(19,int(rho*20))
        round_bins[(xb,yb)]+=1;counts['usable_timing_rows']+=1
    args.output.mkdir(parents=True,exist_ok=True)
    grouped=collections.defaultdict(list);records=[]
    for (provider,model,sid),s in sorted(sessions.items()):
        record=dict(provider=provider,model=model,session_id=sid,rounds=s['rounds'],
            tool_response_wall_ratio=s['tool_seconds']/s['response_seconds'],
            response_tool_wall_ratio=s['response_seconds']/s['tool_seconds'],
            reported_prefix_fraction=s['prefix']/s['input'],tool_wall_seconds=s['tool_seconds'],
            response_wall_seconds=s['response_seconds'],
            claude_reported_cache_read_fraction=s['cache_read']/s['cache_read_observed'] if s['cache_read_observed'] else None)
        records.append(record);grouped[(provider,model)].append(record)
    with (args.output/'agent-session-proxies.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(records[0]),lineterminator='\n');writer.writeheader();writer.writerows(records)
    groups=[]
    for (provider,model),ss in sorted(grouped.items()):
        groups.append(dict(provider=provider,model=model,sessions=len(ss),rounds=sum(s['rounds'] for s in ss),
            tool_response_wall_ratio=quantiles([s['tool_response_wall_ratio'] for s in ss]),
            reported_prefix_fraction=quantiles([s['reported_prefix_fraction'] for s in ss])))
    result=dict(schema='agent-workload-proxies-v1',source_sha256=SHA256,session_csv_sha256=hashlib.sha256((args.output/'agent-session-proxies.csv').read_bytes()).hexdigest(),
        extractor_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),seed=args.seed,coverage=dict(counts),
        replayed_subset_proxies=[dict(session_id=sid,provider=v['provider'],model=v['model'],rounds=v['rounds'],
            tool_response_wall_ratio=v['tool']/v['response'],reported_prefix_fraction=v['prefix']/v['input']) for sid,v in sorted(subset.items())],
        eligible_sessions=len(records),groups=groups,tool_names=dict(tools.most_common()),
        round_density=[dict(log_ratio_bin=x,rho_bin=y,count=n) for (x,y),n in sorted(round_bins.items())],
        definitions=dict(x='Union of tool wall intervals / latest-input-to-first-tool-emission wall interval',
            y='Reported prefix tokens / input tokens, weighted within each session',
            caveat='Tool wall is not measured CPU work. Pre-tool response wall is not isolated GPU inference. Prefix fraction is not our host-cache hit rate. Cross-hardware proxy markers do not establish a policy crossover.'),
        collection='Public TraceLab v0.0.1; not a claim to characterize every currently deployed agent.')
    (args.output/'agent-workload-summary.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(coverage=dict(counts),sessions=len(records),models=len(groups)),indent=2))


if __name__=='__main__':main()
