"""Build an editable English presentation from audited summaries.

Requires python-pptx==1.0.2; no model, raw trace or GPU needed.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / 'docs/policy-study-20261109'
NAVY, TEAL, RED, GRAY = '17324D', '168A8A', 'D66045', '526779'
FONT = 'Aptos'


def text(slide, x, y, w, h, value, size=22, color=NAVY, bold=False):
    shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    frame = shape.text_frame
    frame.word_wrap = True
    for i, line in enumerate(value.split('\n')):
        p = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        p.text = line
        p.font.name = FONT
        p.font.size = Pt(size)
        p.font.bold = bold
        p.font.color.rgb = RGBColor.from_string(color)
        p.space_after = Pt(10)
    return shape


def add_slide(prs, title, subtitle, notes):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    text(s, .55, .25, 12.2, .7, title, 30, bold=True)
    text(s, .6, 1.05, 12.1, .7, subtitle, 16, GRAY)
    text(s, .6, 7.1, 12, .3,
         f'{len(prs.slides):02d} | Nov 9–10 audited study; 3 trials/cell; descriptive results', 10, GRAY)
    s.notes_slide.notes_text_frame.text = notes
    return s


def table(s, headers, rows, x=.65, y=2, w=12, h=3.4, font=19):
    t = s.shapes.add_table(len(rows)+1, len(headers), Inches(x), Inches(y), Inches(w), Inches(h)).table
    for i, row in enumerate([headers]+rows):
        for j, v in enumerate(row):
            c = t.cell(i, j); c.text = str(v)
            c.fill.solid(); c.fill.fore_color.rgb = RGBColor.from_string(NAVY if i == 0 else ('F0F6F8' if i % 2 else 'FFFFFF'))
            for p in c.text_frame.paragraphs:
                p.font.name = FONT; p.font.size = Pt(font)
                p.font.bold = i == 0
                p.font.color.rgb = RGBColor.from_string('FFFFFF' if i == 0 else NAVY)
    return t


def chart(s, x, title, categories, normal, skip):
    text(s, x, 1.9, 3.8, .6, title, 20, bold=True)
    data = CategoryChartData(); data.categories = categories
    data.add_series('Normal', normal); data.add_series('Skip', skip)
    c = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(x), Inches(2.5),
                          Inches(3.85), Inches(3.65), data).chart
    c.has_legend = True; c.legend.position = XL_LEGEND_POSITION.BOTTOM
    c.legend.include_in_layout = False
    c.chart_style = 10
    c.value_axis.minimum_scale = 0
    for ser, color in zip(c.series, (TEAL, RED)):
        ser.format.fill.solid(); ser.format.fill.fore_color.rgb = RGBColor.from_string(color)
    c.plots[0].has_data_labels = True
    c.plots[0].data_labels.font.size = Pt(12)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, default=DOC/'presentation/policy-findings-en.pptx')
    args = p.parse_args()
    provenance = json.loads((DOC/'provenance.json').read_text())
    metrics = {}
    for profile in ('baseline', 'token4x'):
        path = DOC/profile/'summary.csv'
        if hashlib.sha256(path.read_bytes()).hexdigest() != provenance['profiles'][profile]['summary_sha256']:
            raise ValueError('Reference CSV hash mismatch')
        for r in csv.DictReader(path.open()):
            metrics[(profile, r['configuration'], r['tool_workload'], r['metric'])] = float({'True': '1', 'False': '0'}.get(r['median'], r['median'])) if r['n'] != '0' else None
    char = json.loads((DOC/'presentation/characterization.json').read_text())
    for profile in ('baseline', 'token4x'):
        expected = {r['sha256'] for r in provenance['profiles'][profile]['raw_results'].values()}
        if {r['sha256'] for r in char['profiles'][profile]['raw_files']} != expected:
            raise ValueError('Characterization does not describe the published raw cohort')
    def metric(profile, base, mode, m):
        return metrics[(profile, f'{base}--{mode}--all', 'stream', m)]
    def phase(profile, base, mode):
        return next(r for r in char['profiles'][profile]['rows'] if
            r['configuration'] == f'{base}--{mode}--all' and r['condition']=='stream' and
            r['phase']=='post_tool_tail_fixed_prompt')
    prs = Presentation(); prs.slide_width = Inches(13.333); prs.slide_height = Inches(7.5)
    s = add_slide(prs, 'Less KV traffic does not guarantee faster execution',
        'HiCache backup policies: all 15 configurations at two input scales',
        'Claims apply to this synthetic replay and hardware. No consistent overall speedup over normal was established.')
    text(s, .8, 2.1, 11.8, 1.5, 'Skip reduces backup traffic\nbut can sacrifice subsequent cache reuse', 34, TEAL, True)
    text(s, .85, 4.35, 11.7, 1.5, '4x inputs: backup traffic down 38–68%\nRequest latency up 33–34%; no consistent replay-time gain', 26)
    s = add_slide(prs, 'All configurations completed: 180 valid trials',
        '3 base policies x 5 variants x 2 scales x 2 tool conditions x 3 repetitions',
        'The five variants are normal, skip, defer/all, defer/victim and defer/through-victim. Each scale has 90 trials. Exclude 30 warmups and two pilots; do not pool earlier interrupted allocations.')
    table(s, ['Item', 'Setting / status'], [
        ['Base policies', 'Write-through / selective write-through / write-back'],
        ['Controller variants', 'Normal / skip / defer-all / victim / through-victim'],
        ['Scales / conditions', 'Baseline and 4x inputs; delay and STREAM'],
        ['Hardware / model', 'Blackwell MIG 48 GB; Qwen3-0.6B; 16 cores'],
        ['Completion / validation', '15/15 at each scale; all 180 trials validated']], font=18)
    text(s, .8, 6, 11.8, .6, 'Pinned model, seed, workloads and CPU/NUMA placement; raw JSON and hashes retained', 20, TEAL)
    s = add_slide(prs, '4x inputs: less copying, higher request latency',
        'STREAM condition; each bar is the median of three trial-level statistics',
        'WT: latency 376.7 to 505.2 ms, D2H 7.195 to 4.474 GB, reuse 65.9 to 47.5%. Selective WT: latency 375.2 to 498.3 ms, D2H 5.402 to 1.729 GB, reuse 71.5 to 43.0%. Bars omit min/max; see CSV ranges. No significance claim.')
    bases=['write_through','write_through_selective']; labels=['WT','Selective WT']
    for x, title, key, scale in [(0.6,'Request latency (ms)','whole.latency_median_seconds',1000),
        (4.7,'GPU-to-host backup (GB)','whole.backup_GB',1),
        (8.8,'Input-token reuse (%)','whole.server_prefix_hit_rate',100)]:
        chart(s,x,title,labels,[metric('token4x',b,'normal',key)*scale for b in bases],
              [metric('token4x',b,'skip',key)*scale for b in bases])
    text(s,.8,6.35,11.7,.5,'Observation: reduced traffic coincides with lower reuse and higher latency.',22,TEAL,True)
    s = add_slide(prs, 'Post-hoc finding: higher latency on reuse-tail requests',
        'Exclude variable-prompt positions; retain three fixed-prompt tail requests per trial',
        'Take the latency median over three fixed-prompt tails per trial, then across three trials. These are three replicates, not nine independent samples. Selection uses prompt identity, not speed. Post-hoc, not independent confirmation; prior execution state and outputs may still vary.')
    rows=[]
    for profile,label in [('baseline','Baseline'),('token4x','4x inputs')]:
        for base,name in zip(bases,labels):
            a=phase(profile,base,'normal')['latency_ms'];b=phase(profile,base,'skip')['latency_ms']
            rows.append([label+' / '+name, f'{a["median"]:.1f} [{a["min"]:.1f}, {a["max"]:.1f}]',
                         f'{b["median"]:.1f} [{b["min"]:.1f}, {b["max"]:.1f}]'])
    table(s,['Fixed-prompt reuse tails','Normal（ms）','Skip（ms）'],rows,font=18)
    text(s,.8,5.85,11.7,.9,'4x: WT approximately 62 to 298 ms; selective WT 43 to 256 ms\nHigher reuse-tail latency accompanies skipped backups.',22,TEAL,True)
    s = add_slide(prs, 'Configuring defer does not establish actual deferral',
        'Pressure safeguards can force submissions; values are STREAM trial medians',
        'Deferred decisions count repeated polls, not unique nodes. Partial selections count events. Zero deferred decisions at 4x is an observation, not evidence that the policy was disabled or broken.')
    table(s,['Policy','Baseline defer polls','4x defer polls','4x overrides'],[
        ['WT / defer-all','26,132','0','24'],
        ['WT / defer-victim','26,063','0','13'],
        ['WT / through-victim','26,052','0','13']],font=20)
    text(s,.8,5.9,11.7,.8,'Selective victim variants: zero partial selections at both scales.\nThe data do not establish the benefit of this mechanism.',22,TEAL)
    s = add_slide(prs, 'Match the metric to the question',
        'Timed tools do not measure completion time for a fixed amount of tool work',
        'Total time includes about 5.3–5.5 seconds of counter settling. Inspect execution_seconds. A tool chain of about 80 seconds dominates runtime. Per-tool STREAM rates are not aggregate socket bandwidth. Write-back variants have identical transfer counts but varying timings.')
    table(s,['Question','Metric','Limitation'],[
        ['Faster complete replay?','execution_seconds','Long tool waits mask small effects'],
        ['More CPU-tool progress?','Blocks / worker-seconds','Timed surrogate, not original tools'],
        ['Is less copying beneficial?','Latency + reuse + D2H/H2D','Traffic reduction alone is insufficient'],
        ['Did the mechanism act?','Deferrals, overrides, partial events','Inactive branches give no benefit estimate']],font=18)
    text(s,.8,6,11.7,.7,'4x selective through-victim: Triad rate +10.3%,\ncompleted-work rate only +0.5%; not a 10% system speedup.',20,TEAL)
    s = add_slide(prs, 'Supported conclusions',
        'Report observed tradeoffs rather than selecting the fastest noisy configuration',
        'All 180 trials validated. Scope: four sessions, synthetic tokens/tools, small model, MIG and three repeats. No statistical significance claim. Scaling also changes prefill, admission and host-cache pressure; it does not isolate physical DMA interference.')
    text(s,.85,2.0,11.7,2.8,
        '1. Less backup traffic does not guarantee lower latency.\n2. Skip has lower measured reuse and higher latency at 4x.\n3. Deferral decisions are zero at 4x; overrides remain active.\n4. No consistent overall policy speedup was established.',27,TEAL,True)
    text(s,.85,5.6,11.7,1,'Scope: four sessions, synthetic tokens/tools, small model, MIG; three repeats.\nThese observations do not generalize to all TraceLab workloads.',20,GRAY)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(args.output))
    print(f'Saved {len(prs.slides)} editable slides: {args.output}')


if __name__ == '__main__':
    main()
