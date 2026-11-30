# 簡報重點：什麼情況下，少搬 KV 資料才可能划算？

2026-11-30 重新核對原始資料。**所有組合都完成了**：每個規模 15/15，
兩種工具條件各三次，合計 **180 次有效測量**。不混用早期 allocation 的
中斷實驗；30 次 warmup 與兩個 pilot 不計入這 180 次。

- [9 頁可編輯 PowerPoint](policy-findings-zh-TW.pptx)，每頁附中文講者備註。
- [原始結果報告](../README.md)、[所有組合的比較](../COMPARISONS.md)。
- [新加入的分階段統計與原始檔案雜湊](characterization.json)。

## 可以主張什麼？

建議主張：**在目前的合成重播中，減少備份流量不保證改善延遲；策略的
價值取決於後續快取重用，以及系統是否有允許延期的餘裕。**

目前資料足夠呈現這個取捨，不需要為了簡報再重跑所有組合。
目前**不支持**「我們的新策略普遍比 normal 更快」或「已找出所有工作負載
的最佳策略」。不要從 15 個組合中挑最小的一個時間就宣稱勝利。

### 1. Skip 省流量，但可能讓後續請求更慢

4× 輸入、STREAM 工具條件，數值為三次 trial 統計量的中位數：

| 基礎策略 | D2H 備份流量變化 | 輸入 token 重用：normal → skip | 請求延遲：normal → skip |
|---|---:|---:|---:|
| Write-through | −37.8% | 65.9% → 47.5% | 377 → 505 ms（+34.1%） |
| Selective write-through | −68.0% | 71.5% → 43.0% | 375 → 498 ms（+32.8%） |

白話：現在少做備份，不代表整個流程少做事。下一輪需要重用時，可能要
重新計算。資料呈現「少搬資料、少重用、延遲上升」同時發生，與這個解釋
一致；但我們沒有單獨操弄每個因素，不能把所有差異都當成已隔離的因果效應。

### 2. 備份成本與價值，不能只看工具正在跑的那一段

新增的事後分析，將 trace 請求與工具結束後的 tail 重用請求分開。
每個規模有一個 tail 位置的 prompt hash 會變動；為了讓比較更乾淨，另做
一個排除該位置的子集，保留 **每個 trial 三個固定 prompt 的 tail 請求**。
這個篩選只依據輸入是否一致，沒有依照速度挑選資料。

先對每次 trial 的三個請求取 latency median，再對三次 trial 取中位數。
括號是三個 trial-level medians 的最小值與最大值，**不是信賴區間**。

| 規模／策略 | Normal（ms） | Skip（ms） |
|---|---:|---:|
| 原始縮放／WT | 43.1 [39.1, 43.8] | 46.0 [46.0, 46.5] |
| 原始縮放／selective WT | 42.7 [42.0, 46.1] | 46.0 [42.6, 46.3] |
| 4×／WT | 61.8 [61.7, 61.9] | 298.0 [297.4, 298.3] |
| 4×／selective WT | 42.9 [42.6, 43.3] | 255.9 [255.7, 258.7] |

白話：大規模下，省略備份的代價在工具後的重用請求特別明顯。
這是**事後探索**，不是預先登記的獨立驗證；固定 prompt 不表示前置排程、
快取狀態與生成輸出完全一致。三個 trial 仍是三次重複，不是九個獨立樣本。

### 3. Defer 沒贏，可能是沒有足夠的延期機會

4× STREAM 下，defer 的 deferred decisions 中位數都是 0，壓力覆寫仍非零。
WT defer/all 有 24 次壓力覆寫，victim／through-victim 各 13 次。
Selective WT 的 victim 類策略在兩個規模都沒有 partial selection。

因此，不能把「設定了 defer，但效能沒變好」直接解讀成「延期永遠沒用」。
安全條件可能迫使系統提交備份，而某些選擇策略根本沒有被工作負載啟動。
延期輪詢計數不是不同快取節點數。2 秒最大延期也不保證能避開整段長工具。

### 4. 工具固定執行時間，會讓整體時間不容易顯示干擾

STREAM 工具做到 trace 規定的截止時間才停止。慢一些可能只代表同樣時間
內完成較少 blocks，整段 replay 時間未必變長。長工具鏈約 80 秒，主導
整體流程。總時間另包含約 5.3–5.5 秒 counter settling。

所以要一起看 execution_seconds、完成 blocks／worker-seconds、請求延遲、
重用、D2H/H2D 與策略啟動事件。Triad GB/s 不是整台機器的總頻寬；
例如 4× selective through-victim 的 Triad 約 +10.3%，實際完成工作率只
約 +0.5%。不能把前者寫成「系統加速 10%」。

## 原本想做的 workload characterization，能不能做？

**可以，但現在只能畫出已觀察到的區域與待驗證假說，還不能給出完整適用邊界。**
目前兩個規模使用相同四個 sessions，不是大量不同工作負載的抽樣。
不要把 STREAM／delay 的標籤當成真實工具完整的記憶體行為分類。

建議用三個軸來刻畫：

1. **未來重用需求**：工具結束後還會不會用到同一份 KV？看後續請求的
   prefix／cached tokens，而不只看當下的 cache hit。
2. **CPU 記憶體競爭**：工具是否真的受記憶體頻寬限制，備份是否在關鍵
   時段競爭？現有邏輯事件不能直接證明實體 DMA overlap。
3. **KV 壓力與備份突發大小**：還剩多少 GPU 空間？單次提交量相對於
   pending threshold 多大？延期是否被 age／pressure 保護條件覆寫？

| 情況 | 推測的策略適用性 | 目前證據 |
|---|---|---|
| 後續重用重要 | 不應隨意 skip | 已觀察 skip 重用損失與較高延遲 |
| 重用低、CPU 記憶體競爭高 | skip 可能划算 | 未驗證，不能當結論 |
| KV 壓力高、備份批次大 | defer 可能被覆寫 | 已觀察 4× 延期決策為 0 |
| 有 KV 餘裕、備份能安全等到工具後 | defer 可能有幫助 | 未驗證，不能當結論 |

這也解釋為何「再把輸入加大」未必有用：它可能增加保護條件的觸發，
反而讓策略更沒有選擇空間。4× 同時改變 prefill、admission 與固定 host cache
下的壓力，不是只改一個 DMA 因素。

## 值得做的小實驗：先診斷，再決定要不要追加 policy 實驗

這次**沒有新增 GPU 實驗或申請資源**。以下是可以執行的建議；時間為粗估，
不包含排隊、首次安裝／編譯與模型下載，也不保證特定時間內完成。

### A. 優先選擇：固定工作量的 copy-only 干擾診斷

現有 [contention_check.py](../../../trace-replay/contention_check.py) 已支援
`--completion fixed-work`：比較一樣多的 STREAM blocks，在有／無 D2H
搬移時的完成時間。不需要模型 server。

- 兩種 copy rate：64 MiB 每秒一次、連續搬移；後者只是合成正控制，不能
  說它代表 trace 真實流量。先估計現有 trace 的流量／突發，再判斷適用性。
- 每個 rate 六個 paired trials，交替 alone-first／copies-first。
- 每個條件約 5 秒目標工作量，完成固定 blocks 才停。約 5–15 分鐘運算
  是規劃值；實際看 GPU、worker quantum、驗證與初始化時間。
- 檢查相同 blocks、完整數值驗證、copy overlap；報告每對的完成時間比值
  與分布。預先固定次數，不因結果正負而加跑／停止。
- 能回答「這個平台有沒有干擾機制」，**不能**回答「HiCache 策略已勝過 normal」。

先完成 allocation／worker 的 [設定手冊](../../../trace-replay/REPRODUCE.md)。
從該 allocation 的工具 CPU 清單選三顆，填入 `DIAG_TOOL_CPUS`；不要抄舊 CPU ID。
單次命令示意（沒有 `--run` 是 CPU-only dry-run）：

```bash
numactl --physcpubind="${EXP_SERVER_CPUS},${DIAG_TOOL_CPUS}" \
  --membind="$EXP_NUMA_NODE" \
  python scripts/trace-replay/contention_check.py \
    --completion fixed-work --seconds 5 --copy-mib 64 --copy-period 1 \
    --threads 3 --server-cpus "$EXP_SERVER_CPUS" --tool-cpus "$DIAG_TOOL_CPUS" \
    --numa-node "$EXP_NUMA_NODE" --order alone-first \
    --output-dir scripts/results/fixed-work-copy-pilot/rate1-pair1 --run
```

### B. 只有 A 顯示可重現干擾時，再做小型 policy 試驗

只選 WT normal 與 defer/all，測「低 KV 壓力／高 KV 壓力」兩種合成 regime，
各三次（2 policies × 2 regimes × 3 = 12 measured STREAM trials）。
低壓力要維持足夠 headroom，讓 pending backup 在工具期間真的可延期；
高壓力則確認安全覆寫。每個 regime 內維持同樣請求形狀、重用、工具工作量
與資源；先通過 timing preflight。交替策略順序，保留每次初始化與清理紀錄。

這需要新 plan、受控的 KV 壓力設計與 validation，**現有重播工具仍是固定時間**。
若要聲稱縮短固定工具工作的完成時間，還要整合 fixed-work 到重播與驗證器，
不能把它當成只改一個 CLI flag。估約 1–2 小時以上含實作／診斷，有不確定性；
不能保證是快速追加。若趕簡報，建議不做 B，將它列為 future work。

無論結果正負都保留。若 A 沒看到穩定干擾，不必為了得到勝利案例盲目擴大；
用現有完整資料，呈現重用取捨、保護條件與量測限制，已經有清楚的研究故事。

## 建議 9 頁 PPT 順序

| 頁 | 主旨 | 放什麼 |
|---|---|---|
| 1 | 少搬 KV 不一定更快 | 主張與 4× 的流量／延遲取捨 |
| 2 | 實驗已完整 | 15 組合、兩規模、180 trials、硬體／模型 |
| 3 | 核心數據 | normal vs skip：延遲、重用、D2H 三張圖 |
| 4 | 成本何時出現 | 固定 prompt 的工具後請求延遲與三次範圍 |
| 5 | Defer 是否真的作用 | deferred decisions、pressure overrides、partial selections |
| 6 | 指標不能看錯 | 固定時間 vs 固定工作量；Triad vs completed blocks |
| 7 | Workload characterization | 重用、記憶體競爭、KV 餘裕三軸；標明哪些是假說 |
| 8 | 小實驗與停損 | copy-only 診斷先行；policy regime 試驗為選配 |
| 9 | 結論與限制 | 支持取捨、不支持普遍加速；四 sessions／三次重複／MIG |

## 重現分析與簡報

從包含 scripts/ 的 workspace 執行；原始檔案在 PACE，沒有放入 Git。

```bash
python scripts/trace-replay/characterize_results.py \
  --raw-root scripts/results/pace-6912917-rtx_pro_6000_blackwell-numa1-t12 \
  --output scripts/docs/policy-study-20261109/presentation/characterization.json

# 使用獨立的 presentation venv／環境，避免改動量測 venv。
python -m pip install 'python-pptx==1.0.2'
python scripts/trace-replay/build_presentation.py \
  --output scripts/docs/policy-study-20261109/presentation/policy-findings-zh-TW.pptx
```

簡報產生器只需 committed CSV、characterization.json 與 provenance，不需 GPU。
它會核對 CSV 雜湊及 characterization 是否來自同一批原始檔案。
圖表與表格為 PowerPoint 原生可編輯物件。字型使用 Microsoft JhengHei，
若閱讀端未安裝，請換成 Noto Sans CJK TC；未內嵌字型。
