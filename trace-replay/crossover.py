"""Seeded, resumable fixed-work policy crossover experiments.

The main comparison is normal versus defer/all; skip is a reuse-loss control.
All measurements use the actual SGLang cache controller. No synthetic timings.
"""
import argparse
import concurrent.futures
import hashlib
import json
import math
import os
from pathlib import Path
import random
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT/'memory-experiment'))
sys.path.insert(0, str(ROOT/'backup-policy'))
from activity import ActivityClient
from persistent_stream import PersistentStream
from replay import generate, read_events, sha
from run import Server, counter_delta, source_version, command_output
from policy_matrix import parse_cpus, validate_placement
from types import SimpleNamespace

REVISION = 'c1899de289a04d12100db370d81485cdf75e47ca'


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(value, indent=2)+'\n')
    tmp.replace(path)


def read(path):
    return json.loads(path.read_text())


def values(text):
    result = sorted(set(float(v) for v in text.split(',')))
    if not result or any(not math.isfinite(v) for v in result):
        raise ValueError('Expected a finite numeric axis')
    return result


def cells(rhos, ratios, layout):
    all_cells = [(r, k) for r in rhos for k in ratios]
    if layout == 'anchors':
        middle = (rhos[len(rhos)//2], ratios[len(ratios)//2])
        all_cells = sorted(set([(r,k) for r in (rhos[0],rhos[-1]) for k in (ratios[0],ratios[-1])] + [middle]))
    return [dict(rho=r, ratio_target=k, key=f'rho{r:g}-k{k:g}') for r,k in all_cells]


class Harness:
    def __init__(self, args, pool):
        self.a, self.pool = args, pool
        self.server = Server('http://127.0.0.1:30000')
        self.process = None
        self.worker = None

    def tokens(self, label, repeat, count):
        seed = int(sha([self.a.seed,label,repeat])[:16],16)
        return random.Random(seed).choices(self.pool,k=count)

    def infer(self, label, repeat, count, output=None, ids=None):
        _, record = generate(self.server.url, ids if ids is not None else self.tokens(label,repeat,count),
                             output or self.a.output_tokens, 120)
        record['label'] = label
        if record['cached_tokens'] is None:
            raise ValueError('Missing cache-hit accounting')
        return record

    def start(self, mode, block):
        try:
            with socket.create_connection(('127.0.0.1',30000),timeout=1):
                raise RuntimeError('Port 30000 occupied; refusing to stop another server')
        except ConnectionRefusedError:
            pass
        base = Path(os.environ['STREAM_CONTROL_ROOT']);base.mkdir(parents=True,exist_ok=True)
        self.local = tempfile.TemporaryDirectory(prefix='cross-',dir=base)
        self.journal = Path(self.local.name)/'events.jsonl'
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', EXP_HICACHE_WRITE_POLICY='write_through',
            EXP_QUEUE_POLICY='all', EXP_MODEL_REVISION=REVISION,
            EXP_ATTENTION_BACKEND='triton', EXP_SAMPLING_BACKEND='pytorch', EXP_RANDOM_SEED=str(self.a.seed),
            EXP_MAX_TOTAL_TOKENS=str(self.a.gpu_tokens), EXP_CONTEXT_LENGTH=str(self.a.context),
            STREAM_CONTROL_ROOT=self.local.name,SGLANG_STREAM_CONTROLLER_LOG=str(self.journal),
            SGLANG_STREAM_RESERVE_TOKENS=str(self.a.reserve),
            SGLANG_STREAM_MAX_PENDING_TOKENS=str(self.a.pending),SGLANG_STREAM_MAX_DEFER_SECONDS='2',
            OMP_PROC_BIND='FALSE',OMP_NUM_THREADS='1',OMP_WAIT_POLICY='PASSIVE',HF_HUB_OFFLINE='1')
        self.tag=f'block{block}-{mode}'
        self.log=(self.a.output/'logs'/f'{self.tag}.log').open('w')
        self.process=subprocess.Popen(['bash',str(ROOT/'memory-experiment/launch-stream-aware.sh'),mode],
            env=env,stdout=self.log,stderr=subprocess.STDOUT,start_new_session=True)
        deadline=time.monotonic()+600
        while True:
            if self.process.poll() is not None:raise RuntimeError(f'Server failed: {self.log.name}')
            try:
                self.server.get('/health');break
            except Exception:
                if time.monotonic()>deadline:raise TimeoutError('Server readiness')
                time.sleep(2)
        self.client=ActivityClient(Path(self.local.name)/(mode+'.sock'),mode,timeout=10)
        self.mode=mode
        info=self.server.get('/get_server_info').json()
        self.info=info.get('server_args',info)
        if self.info.get('revision')!=REVISION or self.client.initial['base_policy']!='write_through':
            raise ValueError('Unexpected model/controller settings')
        if set(self.client.initial.get('scheduler_placement',{}).get('cpu_affinity',[]))!=parse_cpus(os.environ['EXP_SERVER_CPUS']):
            raise ValueError('Scheduler CPU placement differs')
        self.reset()
        # Warm kernels, not measured prefixes.
        for label,n in [('warm-main',self.a.prompt_tokens),('warm-eviction',self.a.eviction_tokens)]:
            self.infer(label,-100,n,self.a.output_tokens if label=='warm-main' else 8)
        self.infer('warm-extra-eviction',-100,self.a.eviction_tokens,8)
        warm_ids=self.tokens('warm-main',-100,self.a.prompt_tokens)
        warm_probe=self.infer('warm-restore',-100,self.a.prompt_tokens,8,ids=warm_ids)
        warm_metrics=self.server.settle()
        if warm_probe['cached_tokens']<=0 or not warm_metrics.get('sglang:load_back_bytes_total'):
            raise ValueError('Excluded warmup did not demonstrate a real host-cache restore')
        self.host_restore_probe=dict(request=warm_probe,metrics=warm_metrics)
        self.reset()
        tools=sorted(parse_cpus(os.environ['EXP_TOOL_CPUS']))[:self.a.threads]
        if len(tools)!=self.a.threads:raise ValueError('Insufficient tool cores')
        env=dict(os.environ,OMP_NUM_THREADS=str(self.a.threads),OMP_DYNAMIC='FALSE',
                 OMP_PROC_BIND='close',OMP_PLACES='cores',OMP_WAIT_POLICY='PASSIVE')
        command=['numactl','--physcpubind='+','.join(map(str,tools)),
                 '--membind='+os.environ['EXP_NUMA_NODE'],str(self.a.worker.resolve())]
        self.worker=PersistentStream(command,env,timeout=120).__enter__()
        if 'WORK' not in self.worker.ready.get('commands',[]):raise ValueError('Rebuild fixed-work worker')
        masks=[set(os.sched_getaffinity(int(t.name))) for t in Path(f'/proc/{self.worker.process.pid}/task').iterdir()]
        if any(not m<=set(tools) for m in masks) or set().union(*masks)!=set(tools):
            raise ValueError('Worker affinity differs from selected physical cores')
        self.worker.start(rounds=1);self.worker.finish()
        self.initial=dict(host_restore_probe=self.host_restore_probe,controller=self.client.initial,server_args=self.info,worker=self.worker.ready,
            worker_cpus=tools,numa=command_output(['numactl','--show']))
        save(self.a.output/'logs'/f'{self.tag}-initial.json',self.initial)

    def reset(self):
        before=self.client.wait_drained()
        offset=self.journal.stat().st_size
        response=self.server.get('/flush_cache')
        final=self.client.wait_drained()
        events=read_events(self.journal,offset,0)
        if not any(e['event']=='CACHE_RESET' for e in events):raise ValueError('No verified full cache reset event')
        if final['active_tool_ids'] or final['pending_ops'] or final['in_flight_batches']:
            raise ValueError('Reset is not quiescent')
        return dict(response=response.text,events=events,controller=final)

    def stop(self, failed=False):
        error=None
        if self.worker:
            try:self.worker.__exit__(RuntimeError if failed else None,None,None)
            except BaseException as exc:error=exc
            self.validation=dict(full_validation=self.worker.full_validation,reaped=self.worker.process.poll() is not None)
            self.worker=None
        if self.process:
            try:os.killpg(self.process.pid,signal.SIGTERM)
            except ProcessLookupError:pass
            try:self.process.wait(timeout=20)
            except subprocess.TimeoutExpired:os.killpg(self.process.pid,signal.SIGKILL);self.process.wait()
            self.process=None
        if hasattr(self,'journal') and self.journal.exists():
            (self.a.output/'logs'/f'{self.tag}-controller.jsonl').write_bytes(self.journal.read_bytes())
        if hasattr(self,'log'):self.log.close()
        if hasattr(self,'local'):self.local.cleanup()
        if error:raise error

    def calibrate(self, previous=None):
        c=previous or dict(reference_inference_seconds=[],block_seconds=[],ratios={},seed=self.a.seed)
        if not c['reference_inference_seconds']:
            for repeat in range(5):
                self.reset()
                r=self.infer('calibration-B',-repeat-1,self.a.prompt_tokens)
                c['reference_inference_seconds'].append(r['latency_seconds'])
                self.client.wait_drained();self.server.settle()
                self.worker.start(rounds=1);w=self.worker.finish()
                c['block_seconds'].append((w['end_ns']-w['start_ns'])/1e9)
            c['I0']=statistics.median(c['reference_inference_seconds'])
            c['quantum']=statistics.median(c['block_seconds'])
        for target in self.a.ratios:
            if str(target) in c['ratios']:continue
            rounds=max(1,round(target*c['I0']/c['quantum']))
            samples=[]
            for _ in range(3):
                self.worker.start(rounds=rounds);w=self.worker.finish()
                samples.append((w['end_ns']-w['start_ns'])/1e9)
            C0=statistics.median(samples)
            c['ratios'][str(target)]=dict(rounds=rounds,C0=C0,achieved_ratio=C0/c['I0'],samples=samples)
        counts=[c['ratios'][str(k)]['rounds'] for k in self.a.ratios]
        if len(set(counts))!=len(counts):
            save(self.a.output/'failed-calibration.json',c)
            raise ValueError('Ratio targets quantize to the same CPU block count; increase inference work in a new pilot')
        save(self.a.output/'calibration.json',c)
        return c

    def episode(self,cell,repeat,calibration):
        reset=self.reset()
        before_http=self.server.settle()
        before=self.client.rpc('STATUS')
        offset=self.journal.stat().st_size
        timing=calibration['ratios'][str(cell['ratio_target'])]
        rounds=timing['rounds']; records=[];a=self.a
        start=time.monotonic_ns()
        records.append(self.infer('A',repeat,a.prompt_tokens,8))
        tool_id=f'episode-{repeat}-{cell["key"]}'
        ack=self.client.rpc('TOOL_START',tool_id=tool_id,warmup=False)
        heartbeat=[time.monotonic()]
        def check():
            if time.monotonic()-heartbeat[0]>2:
                self.client.rpc('TOOL_HEARTBEAT',tool_id=tool_id);heartbeat[0]=time.monotonic()
        try:
            started=self.worker.start(rounds=rounds,on_wait=check)
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                def background():
                    planned=started['start_ns']/1e9+a.offset*timing['C0']
                    time.sleep(max(0,planned-time.monotonic()))
                    return self.infer('B',repeat,a.prompt_tokens)
                task=executor.submit(background)
                work=self.worker.finish(on_wait=check)
                end_ack=self.client.end(tool_id)
                records.append(task.result())
        except BaseException:
            self.worker.terminate()
            self.client.end(tool_id)
            raise
        work_end=time.monotonic_ns()
        for i in range(a.eviction_requests):records.append(self.infer(f'evict-{i}',repeat,a.eviction_tokens,8))
        B=self.tokens('B',repeat,a.prompt_tokens)
        shared=round(cell['rho']*a.prompt_tokens)
        probe=B[:shared]+self.tokens('probe-fresh',repeat,a.prompt_tokens-shared)
        records.append(self.infer('probe',repeat,a.prompt_tokens,8,ids=probe))
        service_end=time.monotonic_ns()
        # Count only time to the first observed quiescent state. Subsequent
        # stability polling and HTTP metric settlement are outside the endpoint.
        first_idle=None;previous=None;stable=0
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            state=self.client.rpc('STATUS');now=time.monotonic_ns()
            total=(state['counters']['submitted_batches'],state['counters']['completed_batches'])
            idle=not state['pending_ops'] and not state['in_flight_batches'] and not state['active_tool_ids']
            if idle:
                if total!=previous or first_idle is None:first_idle=now;stable=1
                else:stable+=1
                if stable>=3:break
            else:first_idle=None;stable=0
            previous=total;time.sleep(.02)
        else:raise ValueError('Drain timed out')
        settled_end=first_idle
        after_http=self.server.settle()
        stable_state=self.client.rpc('STATUS')
        for key in ['submitted_batches','completed_batches']:
            if stable_state['counters'][key]!=state['counters'][key]:
                raise ValueError('Late backup activity after the proposed settled endpoint')
        events=read_events(self.journal,offset,start)
        for record in records:
            if record['output_tokens'] not in (8,a.output_tokens):raise ValueError('Output shape changed')
        if records[0]['cached_tokens']!=0 or records[1]['cached_tokens']!=0:
            raise ValueError('Measured initial prefixes were not cold after reset')
        if work['rounds']!=rounds:raise ValueError('CPU work count changed')
        counters={k:v-before['counters'].get(k,0) for k,v in state['counters'].items() if not k.startswith('peak_')}
        overlap=max(0,min(work['end_ns'],records[1]['end_ns'])-max(work['start_ns'],records[1]['start_ns']))/1e9
        tool_events=[e for e in events if work['start_ns']<=e['monotonic_ns']<=work['end_ns']]
        probe_record=records[-1]
        result=dict(schema='policy-crossover-episode-v1',status='complete',seed=a.seed,cell=cell,repeat=repeat,
            mode=self.mode,calibration=timing,reference_inference_seconds=calibration['I0'],
            start_ns=start,service_end_ns=service_end,settled_end_ns=settled_end,
            service_seconds=(service_end-start)/1e9,settled_seconds=(settled_end-start)/1e9,
            drain_seconds=(settled_end-service_end)/1e9,accounting_end_ns=time.monotonic_ns(),
            requests=records,cpu=work,tool_start_ack=ack,tool_end_ack=end_ack,controller_before=before,
            controller_final=state,controller_counter_deltas=counters,controller_events=events,
            transfer_counter_deltas=counter_delta(before_http,after_http),reset=reset,
            probe=dict(intended_shared_tokens=shared,prompt_sha256=sha(probe),cached_tokens=probe_record['cached_tokens'],
                       uncached_tokens=a.prompt_tokens-probe_record['cached_tokens'],latency_seconds=probe_record['latency_seconds']),
            mechanism=dict(inference_cpu_overlap_seconds=overlap,
                copy_submissions_during_cpu=sum(e['event']=='BACKUP_SUBMITTED' for e in tool_events),
                copy_bytes_submitted_during_cpu=sum(e.get('bytes',0) for e in tool_events if e['event']=='BACKUP_SUBMITTED'),
                deferred_decisions=counters.get('deferred_decisions',0),overrides=counters.get('pressure_overrides',0),
                override_reasons={reason:sum(e['event']=='BACKUP_OVERRIDE' and e.get('reason')==reason for e in events)
                    for reason in sorted({e.get('reason') for e in events if e['event']=='BACKUP_OVERRIDE'})}),
            limitations=['Synthetic episode, not original agent tool execution.',
                'Logical event times are not exact physical DMA intervals.',
                'Settled endpoint excludes subsequent stability polling/counter-settling sleeps.'])
        print(json.dumps(dict(mode=self.mode,cell=cell['key'],repeat=repeat,seconds=result['settled_seconds'],
            hit=probe_record['cached_tokens'],mechanism=result['mechanism'])),flush=True)
        return result


def validate_episode(d):
    if d.get('status')!='complete' or not d.get('worker_full_validation') or not d.get('worker_reaped'):
        raise ValueError('Episode lacks complete worker validation')
    w=d['cpu'];c=d['calibration']
    if w['rounds']!=c['rounds'] or not w['sample_valid'] or not w['start_ns']<w['end_ns']:
        raise ValueError('Invalid fixed CPU work')
    if not d['tool_start_ack']['ack_monotonic_ns']<=w['start_ns']<w['end_ns']<=d['tool_end_ack']['ack_monotonic_ns']:
        raise ValueError('CPU work outside acknowledged activity')
    if not d['start_ns']<d['service_end_ns']<=d['settled_end_ns']:
        raise ValueError('Invalid episode endpoints')
    final=d['controller_final']
    if final['active_tool_ids'] or final['pending_ops'] or final['in_flight_batches']:
        raise ValueError('Episode did not drain')
    requests=d['requests']
    if requests[0]['label']!='A' or requests[1]['label']!='B' or requests[-1]['label']!='probe':
        raise ValueError('Request phases changed')
    if requests[0]['cached_tokens'] or requests[1]['cached_tokens']:
        raise ValueError('Cold-state validation failed')
    if any(v is None for v in d['transfer_counter_deltas'].values()):
        raise ValueError('Missing transfer counters')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--rhos',default='0,0.5,0.9');p.add_argument('--ratios',default='0.5,1,2')
    p.add_argument('--layout',choices=['anchors','full'],default='anchors')
    p.add_argument('--modes',default='normal,defer,skip')
    p.add_argument('--repeats',type=int,default=3);p.add_argument('--seed',type=int,default=6222)
    p.add_argument('--prompt-tokens',type=int,default=3072);p.add_argument('--output-tokens',type=int,default=256)
    p.add_argument('--gpu-tokens',type=int,default=16384);p.add_argument('--context',type=int,default=12288)
    p.add_argument('--reserve',type=int,default=2048);p.add_argument('--pending',type=int,default=8192)
    p.add_argument('--eviction-tokens',type=int,default=8192);p.add_argument('--eviction-requests',type=int,default=2)
    p.add_argument('--threads',type=int,default=3);p.add_argument('--offset',type=float,default=.25)
    p.add_argument('--worker',type=Path,default=ROOT/'memory-experiment/stream-worker')
    p.add_argument('--resume',action='store_true');p.add_argument('--dry-run',action='store_true')
    a=p.parse_args();a.rhos=values(a.rhos);a.ratios=values(a.ratios);a.modes=a.modes.split(',')
    if any(not 0<=r<=1 for r in a.rhos) or any(k<=0 for k in a.ratios):p.error('Invalid axes')
    if not 1<=a.repeats<=30 or set(a.modes)-{'normal','defer','skip'} or 'normal' not in a.modes:p.error('Invalid modes/repeats')
    selected=cells(a.rhos,a.ratios,a.layout)
    if a.dry_run:
        print(json.dumps(dict(seed=a.seed,cells=selected,modes=a.modes,replays=len(selected)*len(a.modes)*a.repeats),indent=2));return
    if not 1<=a.output_tokens<=1024 or not 1<=a.prompt_tokens or not 0<=a.eviction_requests<=8:
        p.error('Invalid prompt/output/eviction settings')
    if a.prompt_tokens+a.output_tokens>min(a.context,a.gpu_tokens) or a.eviction_tokens+8>min(a.context,a.gpu_tokens):
        p.error('Request shape exceeds context/GPU pool')
    if not 0<a.reserve<a.gpu_tokens or not 0<a.pending<=a.gpu_tokens or not math.isfinite(a.offset) or a.offset<0:
        p.error('Invalid safeguards/offset')
    if not os.environ.get('SLURM_JOB_ID'):p.error('Use a verified GPU compute allocation')
    validate_placement(SimpleNamespace(workers=1,threads=a.threads))
    a.output=a.output.resolve();a.output.mkdir(parents=True,exist_ok=True);(a.output/'logs').mkdir(exist_ok=True)
    from transformers import AutoTokenizer
    tokenizer=AutoTokenizer.from_pretrained('Qwen/Qwen3-0.6B',revision=REVISION,local_files_only=True)
    pool=sorted(set(tokenizer.get_vocab().values())-set(tokenizer.all_special_ids))
    frozen={k:str(v) if isinstance(v,Path) else v for k,v in vars(a).items()
        if k not in ('rhos','ratios','layout','repeats','resume','output','dry_run')}
    sources=[Path(__file__),HERE/'replay.py',ROOT/'backup-policy/persistent_stream.py',ROOT/'memory-experiment/activity.py',
             ROOT/'memory-experiment/launch-stream-aware.sh',ROOT/'memory-experiment/stream-worker.c',
             ROOT/'memory-experiment/stream.c',ROOT/'memory-experiment/run.py',HERE/'policy_matrix.py',HERE/'prepared_tools.py',HERE/'timing.py']
    import importlib.metadata
    packages={name:importlib.metadata.version(name) for name in ['sglang','torch','numpy','requests','psutil','transformers','tokenizers','triton']}
    identity=dict(repository=source_version(ROOT),hardware=dict(nvidia_smi=command_output(['nvidia-smi']),topology=command_output(['nvidia-smi','topo','-m'])),packages=packages,python=sys.version,settings=frozen,job_id=os.environ['SLURM_JOB_ID'],host=socket.gethostname(),
        placement={k:os.environ[k] for k in ['EXP_SERVER_CPUS','EXP_TOOL_CPUS','EXP_NUMA_NODE','CUDA_VISIBLE_DEVICES','EXP_GPU_UUID']},
        worker_sha256=hashlib.sha256(a.worker.read_bytes()).hexdigest(),token_pool_sha256=sha(pool),
        source_sha256={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in sources},
        sglang=source_version(ROOT.parent/'sglang'))
    manifest=a.output/'identity.json'
    if manifest.exists():
        previous=read(manifest)
        old_core={k:v for k,v in previous.items() if k not in ('hardware','repository')}
        new_core={k:v for k,v in identity.items() if k not in ('hardware','repository')}
        if not a.resume or old_core!=new_core:raise ValueError('Resume identity differs; use a new study directory')
    else:
        save(manifest,identity)
        for f in sources:
            target=a.output/'sources'/f.relative_to(ROOT);target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(f.read_bytes())
    schedule=[]
    for repeat in range(a.repeats):
        order=list(a.modes)
        if repeat%2:order.reverse()
        points=list(selected);random.Random(a.seed+repeat).shuffle(points)
        for mode in order:
            todo=[]
            for c in points:
                path=a.output/'episodes'/f'{c["key"]}-rep{repeat}-{mode}.json'
                if path.exists():
                    result=read(path);validate_episode(result)
                    if result['seed']!=a.seed or result['cell']!=c or result['repeat']!=repeat or result['mode']!=mode:
                        raise ValueError('Mislabeled resume episode')
                else:todo.append(c)
            if todo:schedule.append((repeat,mode,todo))
    h=Harness(a,pool)
    save(a.output/'progress.json',dict(status='running',seed=a.seed,requested_cells=selected,repeats=a.repeats,modes=a.modes))
    try:
        calibration=read(a.output/'calibration.json') if (a.output/'calibration.json').exists() else None
        if calibration is None or any(str(k) not in calibration['ratios'] for k in a.ratios):
            h.start('normal','calibration');calibration=h.calibrate(calibration);h.stop()
        for repeat,mode,points in schedule:
            h.start(mode,repeat)
            try:
                for c in points:
                    result=h.episode(c,repeat,calibration)
                    # Publish only after full-array validation at block end.
                    save(a.output/'unvalidated'/f'{c["key"]}-rep{repeat}-{mode}.json',result)
                h.stop()
                for c in points:
                    src=a.output/'unvalidated'/f'{c["key"]}-rep{repeat}-{mode}.json'
                    result=read(src);result['worker_full_validation']=h.validation['full_validation'];result['worker_reaped']=h.validation['reaped']
                    validate_episode(result)
                    save(a.output/'episodes'/src.name,result)
            except BaseException:
                h.stop(failed=True);raise
        save(a.output/'progress.json',dict(status='complete',seed=a.seed,requested_cells=selected,repeats=a.repeats,modes=a.modes))
    except BaseException as exc:
        save(a.output/'progress.json',dict(status='failed',error=str(exc),seed=a.seed,requested_cells=selected));raise
    finally:
        h.stop(failed=True)


if __name__=='__main__':main()
