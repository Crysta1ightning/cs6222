"""Build an editable Traditional Chinese presentation from audited summaries.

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
FONT = 'Microsoft JhengHei'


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
         f'{len(prs.slides):02d} | 來源：Nov 9–10 audited study；每條件 3 次；描述性結果，不代表顯著性', 10, GRAY)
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
    p.add_argument('--output', type=Path, default=DOC/'presentation/policy-findings-zh-TW.pptx')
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
    s = add_slide(prs, '少搬 KV 資料，不一定讓工作負載更快',
        'HiCache 備份策略：完整 15 組合 × 兩種輸入規模',
        '主張限定在這個合成重播與硬體設定。結果支持效能取捨與策略適用條件的重要性，尚未證明新策略普遍勝過 normal。')
    text(s, .8, 2.1, 11.8, 1.5, 'Skip 減少備份流量\n卻可能犧牲下一輪可重用的快取', 34, TEAL, True)
    text(s, .85, 4.35, 11.7, 1.5, '4× 工作負載：備份流量 −38%～−68%\n請求延遲 +33%～+34%；整體時間沒有一致改善', 26)
    s = add_slide(prs, '所有組合都已完成：180 次有效測量',
        '3 種基礎策略 × 5 種控制方式 × 2 個規模 × 2 種工具條件 × 3 次重複',
        '15不是3乘所有笛卡兒積：normal、skip各一種；defer有all/victim/through-victim三種。基礎策略為WT、selective WT、WB。每規模90次。排除30次warmup與兩個pilot；不混用早期失敗/中斷allocation。')
    table(s, ['項目', '設定／完成狀態'], [
        ['基礎策略', 'Write-through / selective write-through / write-back'],
        ['控制方式', 'Normal / skip / defer-all / victim / through-victim'],
        ['規模與條件', '原始縮放、4× 輸入；delay、STREAM'],
        ['硬體與模型', 'Blackwell MIG 48 GB；Qwen3-0.6B；16 核'],
        ['完成與驗證', '每規模 15/15；90 + 90 次全部通過原始資料審核']], font=18)
    text(s, .8, 6, 11.8, .6, '固定模型版本、種子、工作負載、CPU/NUMA；保留原始 JSON 與雜湊', 20, TEAL)
    s = add_slide(prs, '4× 規模：流量下降，延遲反而上升',
        '僅顯示 STREAM 條件；每根柱為 3 次 trial-level 統計量的中位數',
        'WT latency376.7→505.2ms，D2H7.195→4.474GB，reuse65.9→47.5%。Selective latency375.2→498.3ms，D2H5.402→1.729GB，reuse71.5→43.0%。柱圖未繪min/max，完整範圍見CSV；不能當成顯著性證據。')
    bases=['write_through','write_through_selective']; labels=['WT','Selective WT']
    for x, title, key, scale in [(0.6,'請求延遲（ms）','whole.latency_median_seconds',1000),
        (4.7,'GPU → host 備份（GB）','whole.backup_GB',1),
        (8.8,'輸入 token 重用（%）','whole.server_prefix_hit_rate',100)]:
        chart(s,x,title,labels,[metric('token4x',b,'normal',key)*scale for b in bases],
              [metric('token4x',b,'skip',key)*scale for b in bases])
    text(s,.8,6.35,11.7,.5,'觀察：省下資料搬移，並沒有抵銷快取重用降低所伴隨的成本。',22,TEAL,True)
    s = add_slide(prs, '新分析：成本在工具結束後的重用請求更明顯',
        '事後分析：排除 prompt hash 會變動的位置，只保留每次 3 個固定輸入的 tail 請求',
        '每trial先取3個固定prompt tail的latency median，再對3個trial取median。不是9個獨立樣本。篩選條件只有prompt identity，沒有依速度選點；屬事後探索，還不是獨立驗證。固定prompt也不保證前置排程狀態或輸出完全一致。')
    rows=[]
    for profile,label in [('baseline','原始縮放'),('token4x','4× 輸入')]:
        for base,name in zip(bases,labels):
            a=phase(profile,base,'normal')['latency_ms'];b=phase(profile,base,'skip')['latency_ms']
            rows.append([label+' / '+name, f'{a["median"]:.1f} [{a["min"]:.1f}, {a["max"]:.1f}]',
                         f'{b["median"]:.1f} [{b["min"]:.1f}, {b["max"]:.1f}]'])
    table(s,['固定 prompt 的工具後請求','Normal（ms）','Skip（ms）'],rows,font=18)
    text(s,.8,5.85,11.7,.9,'4×：WT 約 62 → 298 ms；selective WT 約 43 → 256 ms\n顯示備份的價值，可能在後續重用時才出現。',22,TEAL,True)
    s = add_slide(prs, 'Defer：有設定，不代表真的有延後',
        '工具期間的壓力保護仍可強制提交；每項為 STREAM 條件的 trial 中位數',
        'deferred_decisions是輪詢計數，不是唯一cache節點數；partial-selection是事件數。不要把26132解讀成26132份獨立備份。4×是觀察到0延期決策，不代表策略停用或程式錯誤。')
    table(s,['策略','原始延期決策','4× 延期決策','4× 壓力覆寫'],[
        ['WT / defer-all','26,132','0','24'],
        ['WT / defer-victim','26,063','0','13'],
        ['WT / through-victim','26,052','0','13']],font=20)
    text(s,.8,5.9,11.7,.8,'Selective victim 類策略：兩個規模的 partial selection 都是 0。\n目前工作負載不足以比較這個機制的潛在收益。',22,TEAL)
    s = add_slide(prs, '量測指標要對準研究問題',
        '固定時間的工具工作，不能用整段 replay 時間推論固定工作量的完成速度',
        '總時間含約5.3–5.5s counter settle，優先對照execution_seconds。長工具鏈約80s主導。STREAM GB/s是每tool kernel rate，不能視為aggregate socket bandwidth，也不是完成工作量。WB變體transfer相同但時間不同，是noise sanity check。')
    table(s,['想知道什麼','應該看什麼','目前限制'],[
        ['整段流程是否更快','execution_seconds','長工具等待掩蓋小差異'],
        ['CPU 工具是否更有效率','完成 blocks / worker-seconds','固定時間，不是原始工具'],
        ['是否值得少備份','延遲＋重用＋D2H/H2D','不能只看流量降低'],
        ['策略機制有沒有作用','延期、壓力覆寫、partial events','未啟動的分支不能推論效果']],font=18)
    text(s,.8,6,11.7,.7,'反例：4× selective through-victim 的 Triad 約 +10.3%，\n實際完成工作率僅 +0.5%，不是可靠的 10% 系統加速。',20,TEAL)
    s = add_slide(prs, '如何刻畫「什麼工作負載適合什麼策略」？',
        '以下是可測試假說；只有第一、第三列已有目前資料支持的觀察',
        '三軸：未來reuse需求、CPU memory interference、KV headroom/backup burst。現有實驗只有相同4session的兩種scale，不能估完整適用區域。低reuse+高干擾只是候選機會，不能說已證實skip會贏。')
    table(s,['工作負載特徵','候選策略／預期','證據狀態'],[
        ['後續重用高','保留備份可能更划算','已觀察 skip 的重用損失與延遲'],
        ['重用低＋CPU 記憶體競爭高','skip 可能有利','尚待驗證'],
        ['KV 壓力高／大批提交','defer 可能被保護條件覆寫','4× 已觀察延期決策為 0'],
        ['KV 餘裕足＋可延後的備份','defer 可能避開工具競爭','尚待驗證']],font=18)
    text(s,.8,6,11.7,.6,'多加輸入不等於更好的實驗：要讓策略有作用空間，也要量到真正瓶頸。',21,TEAL,True)
    s = add_slide(prs, '若要補小實驗，先做能排除問題的診斷',
        '無需為簡報重跑 180 次；GPU 排隊與環境準備時間另計',
        '第一階段copy-only固定工作量診斷已有contention_check.py，無模型。兩種traffic rates各6pair，交替順序；執行預估5–15min非保證。只證明機制可能，不能當policy win。第二階段只有前者有效再測normal/defer兩個壓力區間；需新plan/preflight，預算約1–2h有不確定性。')
    table(s,['階段','做法','能回答的問題'],[
        ['0：已完成／不需 GPU','180 trials 的 phase 與策略啟動分析','成本出現在哪裡？哪些機制沒啟動？'],
        ['1：約 5–15 分鐘運算','固定 STREAM 工作量；有／無 D2H copy','這個平台是否存在明顯記憶體競爭？'],
        ['2：約 1–2 小時含新診斷','Normal vs defer；低／高 KV 壓力','足夠餘裕時，延期是否真的有幫助？']],font=17)
    text(s,.8,6,11.7,.6,'停損：階段 1 看不到穩定干擾，就用現有資料發表取捨與限制。',22,TEAL,True)
    s = add_slide(prs, '簡報可以支持的結論',
        '研究價值在於找出適用條件，而不是挑一個剛好最快的數字',
        '完整性15/15×2；180trial。樣本同4sessions、synthetic tokens/tools、small model、MIG、3trials；無顯著性主張。4×同時改prefill/admission/cache regime，不能歸因physical DMA。簡報參考CSV/provenance/characterization.json；圖表皆原生可編輯。')
    text(s,.85,2.0,11.7,2.8,
        '1. 減少 KV 備份流量，不保證降低請求延遲。\n'
        '2. 策略是否有效，取決於後續重用與可延後的空間。\n'
        '3. 高壓力可能讓安全條件壓過排程策略的選擇。\n'
        '4. 目前沒有足夠證據宣稱新策略普遍快於 baseline。',27,TEAL,True)
    text(s,.85,5.6,11.7,1,'範圍：4 sessions、合成 tokens／工具、小模型、MIG；每條件 3 次。\n適合呈現可重現的現象與機制限制，不宜推廣成所有 TraceLab 工作負載的結論。',20,GRAY)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(args.output))
    print(f'Saved {len(prs.slides)} editable slides: {args.output}')


if __name__ == '__main__':
    main()
