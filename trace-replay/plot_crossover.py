"""Redraw measured crossover points and explicitly labeled agent trace proxies.

No interpolation of missing cells. Paired min/max ranges are not confidence intervals.
"""
import argparse
import hashlib
import math
import collections
import csv
import json
from pathlib import Path
import statistics

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import TwoSlopeNorm
from matplotlib.patches import Rectangle
import numpy as np
from crossover import validate_episode


def read(path):return json.loads(path.read_text())


def export(fig, output, name):
    fig.savefig(output/f'{name}.svg',bbox_inches='tight',metadata={'Date':None})
    svg=output/f'{name}.svg'
    svg.write_text('\n'.join(line.rstrip() for line in svg.read_text().splitlines())+'\n')
    fig.savefig(output/f'{name}.png',dpi=180,bbox_inches='tight')
    fig.savefig(output/f'{name}.pdf',bbox_inches='tight',metadata={'CreationDate':None,'ModDate':None})
    plt.close(fig)


def pair_data(study):
    episodes={}
    for path in sorted((study/'episodes').glob('*.json')):
        d=read(path);validate_episode(d)
        key=(d['cell']['key'],d['repeat'],d['mode'])
        if key in episodes:raise ValueError('Duplicate episode identity')
        episodes[key]=d
    records=[]
    for (cell,repeat,mode),d in episodes.items():
        if mode=='normal':continue
        normal=episodes.get((cell,repeat,'normal'))
        if normal is None:continue
        if d['seed']!=normal['seed'] or d['cpu']['rounds']!=normal['cpu']['rounds']:
            raise ValueError('Unmatched pair seed/CPU work')
        a=[(r['label'],r['prompt_sha256'],r['prompt_tokens'],r['output_tokens']) for r in d['requests']]
        b=[(r['label'],r['prompt_sha256'],r['prompt_tokens'],r['output_tokens']) for r in normal['requests']]
        if a!=b:raise ValueError('Unmatched pair prompt/output shapes')
        records.append(dict(cell=cell,repeat=repeat,seed=d['seed'],mode=mode,
            rho=d['cell']['rho'],ratio_target=d['cell']['ratio_target'],
            calibrated_cpu_inference_ratio=d['calibration']['achieved_ratio'],
            normal_seconds=normal['settled_seconds'],policy_seconds=d['settled_seconds'],
            delta_percent=100*(d['settled_seconds']/normal['settled_seconds']-1),
            service_delta_percent=100*(d['service_seconds']/normal['service_seconds']-1),
            normal_drain_seconds=normal['drain_seconds'],policy_drain_seconds=d['drain_seconds'],
            cpu_slowdown_percent=100*((d['cpu']['end_ns']-d['cpu']['start_ns'])/1e9/d['calibration']['C0']-1),
            normal_probe_uncached_tokens=normal['probe']['uncached_tokens'],
            cpu_delta_percent=100*((d['cpu']['end_ns']-d['cpu']['start_ns'])/(normal['cpu']['end_ns']-normal['cpu']['start_ns'])-1),
            probe_latency_delta_percent=100*(d['probe']['latency_seconds']/normal['probe']['latency_seconds']-1),
            probe_uncached_tokens=d['probe']['uncached_tokens'],
            probe_latency_ms=d['probe']['latency_seconds']*1000,
            deferred_decisions=d['mechanism']['deferred_decisions'],overrides=d['mechanism']['overrides'],
            logical_copy_submissions_during_cpu=d['mechanism']['copy_submissions_during_cpu'],
            inference_cpu_overlap_seconds=d['mechanism']['inference_cpu_overlap_seconds']))
    return records,episodes


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--study',type=Path);p.add_argument('--agents',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    plt.rcParams.update({'font.size':11,'axes.spines.top':False,'axes.spines.right':False,'svg.fonttype':'none','svg.hashsalt':'6222'})
    agent=read(a.agents/'agent-workload-summary.json')
    agent_csv=a.agents/'agent-session-proxies.csv'
    if hashlib.sha256(agent_csv.read_bytes()).hexdigest()!=agent['session_csv_sha256']:
        raise ValueError('Agent proxy CSV hash mismatch')
    with agent_csv.open() as f:points=list(csv.DictReader(f))
    if len(points)!=agent['eligible_sessions']:
        raise ValueError('Agent proxy count mismatch')
    for r in points:
        xx=float(r['tool_response_wall_ratio']);yy=float(r['reported_prefix_fraction'])
        if not math.isfinite(xx) or xx<=0 or not math.isfinite(yy) or not 0<=yy<=1:
            raise ValueError('Invalid agent proxy coordinates')
    x=np.array([float(r['tool_response_wall_ratio']) for r in points]);y=np.array([float(r['reported_prefix_fraction']) for r in points])
    groups=sorted(agent['groups'],key=lambda g:g['sessions'],reverse=True)[:6]
    fig,ax=plt.subplots(figsize=(11,6.8))
    bins=ax.hexbin(x,y,xscale='log',gridsize=(45,25),mincnt=1,bins='log',cmap='Greys')
    fig.colorbar(bins,ax=ax,label='Sessions per bin (log scale)')
    colors=plt.get_cmap('tab10')
    for i,g in enumerate(groups):
        xx=g['tool_response_wall_ratio'];yy=g['reported_prefix_fraction'];xm=xx['median']
        label=f'{g["model"]} (n={g["sessions"]})'
        ax.errorbar(xm,yy['median'],xerr=[[xm-xx['p25']],[xx['p75']-xm]],
            yerr=[[yy['median']-yy['p25']],[yy['p75']-yy['median']]],fmt='o',mfc='none',mec=colors(i),
            ecolor=colors(i),capsize=3,markersize=8,label=label)
    subset=agent.get('replayed_subset_proxies',[])
    if subset:
        ax.scatter([v['tool_response_wall_ratio'] for v in subset],[v['reported_prefix_fraction'] for v in subset],
            marker='^',s=90,facecolors='none',edgecolors='#884EA0',lw=1.5,label='Previous four-session subset (trace proxies)')
    ax.add_patch(Rectangle((.125,0),2-.125,.95,fill=False,lw=2,ls='--',ec='#168A8A',label='Initial synthetic target range (not results)'))
    ax.set(xlabel='Tool wall / pre-tool response wall — trace proxy (log scale)',ylabel='Reported prefix tokens / input tokens',ylim=(-.03,1.03),
        title='Public agent traces: workload positions, with timing coverage disclosed')
    ax.legend(loc='upper left',bbox_to_anchor=(1.25,1),fontsize=8)
    fig.text(.1,-.01,f'{agent["coverage"]["usable_timing_rows"]:,}/{agent["coverage"]["all_rows"]:,} rounds with usable timing; {len(points):,} sessions (usable tool-bearing rounds).\nTool wall is not CPU work; response wall is not isolated inference; prefix ratio is not our host-cache hit rate.',fontsize=9)
    export(fig,a.output,'agent-workload-map')
    if not a.study:return
    rows,episodes=pair_data(a.study)
    if not rows:print('No validated complete pairs yet; generated trace map only.');return
    with (a.output/'paired-effects.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
    grouped=collections.defaultdict(list)
    for r in rows:grouped[(r['mode'],r['rho'],r['ratio_target'])].append(r)
    modes=sorted({r['mode'] for r in rows});limit=max(2,max(abs(r['delta_percent']) for r in rows))
    norm=TwoSlopeNorm(vmin=-limit,vcenter=0,vmax=limit)
    fig,axes=plt.subplots(1,len(modes),figsize=(6*len(modes),5),squeeze=False)
    for mode,ax in zip(modes,axes[0]):
        for (m,rho,k),rs in grouped.items():
            if m!=mode:continue
            med=statistics.median(r['delta_percent'] for r in rs);xx=rs[0]['calibrated_cpu_inference_ratio']
            im=ax.scatter([xx],[rho],c=[med],norm=norm,cmap='RdBu_r',s=650,edgecolors='#17324D')
            ax.annotate(f'{med:+.1f}%\nn={len(rs)}',(xx,rho),ha='center',va='center',fontsize=9)
        ax.set_xscale('log');ax.set(xlabel='Calibrated isolated CPU / inference time',ylabel='Intended probe prefix reuse',ylim=(-.15,1.05),title=f'{mode} versus normal: measured points only')
        ax.grid(alpha=.2)
    fig.colorbar(im,ax=list(axes[0]),label='Paired settled-makespan change (%) — negative is faster',shrink=.8)
    fig.text(.1,-.03,'No interpolation. Initial n=3 pairs is screening, not significance. Counter-settling sleeps excluded; drain included.',fontsize=9)
    export(fig,a.output,'crossover-grid')
    fig,axes=plt.subplots(1,len(modes),figsize=(6*len(modes),4.7),squeeze=False)
    for mode,ax in zip(modes,axes[0]):
        for rho in sorted({r['rho'] for r in rows}):
            gs=[rs for (m,r,k),rs in grouped.items() if m==mode and r==rho]
            gs.sort(key=lambda rs:rs[0]['calibrated_cpu_inference_ratio'])
            xx=[rs[0]['calibrated_cpu_inference_ratio'] for rs in gs]
            vals=[[r['delta_percent'] for r in rs] for rs in gs];med=[statistics.median(v) for v in vals]
            ax.errorbar(xx,med,yerr=[[m-min(v) for m,v in zip(med,vals)],[max(v)-m for m,v in zip(med,vals)]],fmt='o-',capsize=4,label=f'reuse={rho:g}')
        ax.axhline(0,color='black',lw=1);ax.set_xscale('log');ax.grid(alpha=.2);ax.legend()
        ax.set(xlabel='Calibrated isolated CPU / inference time',ylabel='Paired settled-makespan change (%)',title=f'{mode}: crossover slices')
    fig.text(.1,-.01,'Whiskers: paired min–max, not confidence intervals. Lines are visual guides between measured points.',fontsize=9)
    export(fig,a.output,'crossover-slices')
    fig,axes=plt.subplots(3,len(modes),figsize=(6*len(modes),10),squeeze=False)
    for col,mode in enumerate(modes):
        for row,(metric,label) in enumerate([('cpu_delta_percent','CPU completion change vs normal (%)'),
                ('probe_latency_delta_percent','Reuse probe latency change vs normal (%)'),('overrides','Policy pressure/age overrides')]):
            ax=axes[row,col]
            for rho in sorted({r['rho'] for r in rows}):
                gs=[rs for (m,r,k),rs in grouped.items() if m==mode and r==rho]
                gs.sort(key=lambda rs:rs[0]['calibrated_cpu_inference_ratio'])
                ax.plot([rs[0]['calibrated_cpu_inference_ratio'] for rs in gs],
                        [statistics.median(r[metric] for r in rs) for rs in gs],'o-',label=f'reuse={rho:g}')
            if row<2:ax.axhline(0,color='black',lw=1)
            ax.set_xscale('log');ax.grid(alpha=.2);ax.set(xlabel='Calibrated isolated CPU / inference time',ylabel=label,title=mode)
            if row==0:ax.legend()
    fig.tight_layout();export(fig,a.output,'mechanism-panels')
    # Joint map: deliberately use distinct markers for calibrated and proxy axes.
    for mode in modes:
        fig,ax=plt.subplots(figsize=(10,5.5));ax.scatter(x,y,s=3,color='#B6BDC5',alpha=.15,label='Trace session wall-time proxies')
        for g in groups:
            xx=g['tool_response_wall_ratio']['median'];yy=g['reported_prefix_fraction']['median']
            ax.scatter([xx],[yy],s=80,facecolors='none',edgecolors='black');ax.annotate(g['model'],(xx,yy),fontsize=7,xytext=(5,5),textcoords='offset points')
        for (m,rho,k),rs in grouped.items():
            if m!=mode:continue
            med=statistics.median(r['delta_percent'] for r in rs)
            im=ax.scatter([rs[0]['calibrated_cpu_inference_ratio']],[rho],c=[med],norm=norm,cmap='RdBu_r',marker='s',s=120,edgecolors='black')
        ax.set_xscale('log');ax.set(xlabel='CPU/inference reference ratio (squares); tool/response wall proxy (circles)',ylabel='Intended reuse (squares); reported prefix fraction (circles)',ylim=(-.05,1.05),title=f'{mode}: measured policy points and agent trace proxies')
        fig.colorbar(im,ax=ax,label='Synthetic paired makespan change (%)');ax.legend(loc='lower left')
        fig.text(.1,-.02,'Proxy positions are cross-hardware context, not proof that a real agent lies in a measured policy-benefit region.',fontsize=9)
        export(fig,a.output,f'agent-overlay-{mode}')
    # Actual event timeline: copy submissions are ticks, never DMA-duration bars.
    key=sorted({(d['cell']['key'],d['repeat']) for d in episodes.values()})[0]
    selected=[d for (cell,rep,mode),d in episodes.items() if (cell,rep)==key]
    fig,axes=plt.subplots(len(selected),1,figsize=(11,3*len(selected)),squeeze=False)
    for d,ax in zip(sorted(selected,key=lambda d:d['mode']),axes[:,0]):
        start=d['start_ns'];labels=[]
        for i,r in enumerate(d['requests']):
            ax.broken_barh([((r['start_ns']-start)/1e9,(r['end_ns']-r['start_ns'])/1e9)],(i-.3,.6),facecolors='#D66045' if r['label']=='probe' else '#8FA9BB');labels.append(r['label'])
        i=len(labels);w=d['cpu'];labels.append('CPU fixed work')
        ax.broken_barh([((w['start_ns']-start)/1e9,(w['end_ns']-w['start_ns'])/1e9)],(i-.3,.6),facecolors='#168A8A')
        for e in d['controller_events']:
            if e['event']=='BACKUP_SUBMITTED':ax.plot([(e['monotonic_ns']-start)/1e9],[i+.5],marker='|',color='#884EA0')
        ax.axvline(d['settled_seconds'],ls='--',color='black');ax.set_yticks(range(len(labels)),labels)
        ax.set(xlabel='Seconds from episode start',title=f'{d["mode"]} / {key[0]} / repeat {key[1]} — purple ticks are logical submissions')
    fig.tight_layout();export(fig,a.output,'episode-timeline')
    print(f'Plotted {len(rows)} matched policy/control pairs to {a.output}')


if __name__=='__main__':main()
