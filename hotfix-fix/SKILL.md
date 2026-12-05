---
name: hotfix-fix
description: 依一句目標提示（錯誤訊息片段、Sentry issue、Loki msg、檔名或一句描述）找出 production 錯誤的具體證據與根因，再派一個 subagent 從上線分支開 worktree 修正、寫修正前紅修正後綠的測試、開 base 為上線分支（預設 `hotfix`）的 PR、掛 preview、等 CI，不 merge。觸發：`/hotfix-fix <提示>`、「派 subagent 修這個錯誤並開 hotfix PR」「這個 production 錯誤修一下開 PR 到 hotfix」。只要判斷告警是不是真的用 alert-triage；要跨 metrics／git／KB／infra 做完整 RCA 用 /rca。
allowed-tools: Bash, Read, Grep, Glob, Write, Agent, AskUserQuestion, mcp__sentry__list_sentry_issues, mcp__sentry__get_sentry_issue, mcp__sentry__get_sentry_event_details, mcp__grafana__query_loki_logs, mcp__grafana__query_loki_stats, mcp__grafana__list_loki_label_names, mcp__grafana__list_loki_label_values, mcp__grafana__list_datasources
argument-hint: <目標提示：錯誤訊息片段 | Sentry shortId／URL | Loki msg | 檔名 | 一句描述>
---

# /hotfix-fix — 目標提示 → 證據 → 派 subagent 修正並開上線分支 PR

主對話負責「找到目標並證明根因」，subagent 負責「修、測、開 PR、等 CI」。主對話不寫修正程式碼；subagent 不重查主對話已確認的事實。

## 硬規則

- **不 merge**：任何 PR 都不 `gh pr merge`、不 `--auto`。上線分支等同 production，merge 由人按。
- **對外只讀**：只允許公開 GET 與觀測工具查詢；不登入、不寫入 production 或上線分支的環境。
- **證據先於派工**：根因沒有 live 證據（stack 加一個實際觸發案例）之前不派 subagent。只靠讀程式碼推論的根因標 provisional，並在派工 prompt 裡要求 subagent 先實跑確認。
- **目標不唯一就停**：提示對到 0 個或 ≥2 個候選時，列出候選用 AskUserQuestion 讓使用者挑，不猜。
- **PR base 以目標 repo 規則為準**：先讀目標 repo 的 `CLAUDE.md`／`AGENTS.md`。有寫上線分支就照它，沒寫才用 `hotfix`；repo 沒有 `hotfix` 分支時停下來問。

## Step 1: 解析目標提示

依 `$ARGUMENTS` 的形狀決定第一個查詢，只跑對應的那一條：

| 提示形狀 | 第一個查詢 |
|---|---|
| Sentry shortId（如 `PROJ-ABC1`）或 issue URL | 先用 `list_sentry_issues` 查到數字 id，再 `get_sentry_issue`；`get_sentry_issue` 不吃 shortId |
| 看起來像錯誤字串 | 同時搜 Loki 的 `msg` 與 Sentry 標題 |
| 檔名或路徑 | 讀該檔，再用檔名或函式名回搜 Loki／Sentry |
| 一句描述 | 先撈 KB 經驗（見下），再拿關鍵字搜 Loki／Sentry |

開工先撈經驗：KB 根目錄依 `docs/knowledge-source-contract.md` 解析，用使用者指示裡的檢索方式查 `$KB_HOME/wiki/learned/`（沒有指定就對該目錄 grep 錯誤關鍵字）；未設定 KB 就略過。

```bash
grep -rln "<錯誤關鍵字>" "$KB_HOME/wiki/learned/" | head
```

Loki 的 stream selector 要有正向 label，先用 `list_loki_label_values` 找出前端或服務的 `namespace`／`container`，不要用 `{}`。查詢量超過上限時縮短時間窗，不要拿掉 selector。

## Step 2: 收證據、定根因

要湊齊四樣，缺一樣就不進 Step 3：

1. **stack**：至少一筆完整 stack（Loki 原始行或 Sentry event）。
2. **量**：上線前後各 24 小時的筆數，用 instant 的 `count_over_time` 加 `sum by (msg)`，兩個時間窗用同一個 selector。
3. **觸發實例**：一個能重現的具體輸入。例如查同一 pod、同一秒的鄰近 log 找出 `articleId`／`traceId`，再用公開 GET 取回原始資料，確認資料形狀與 stack 對得上。
4. **程式位置**：在上線分支上 `git grep` 找到出錯的函式，指出是哪一行、為什麼遇到這個輸入會壞。

證據存到 `.verification/YYYY-MM-DD/<slug>/`，至少包含觸發實例的原始回應與一份 `summary.md`。實例資料不要放進目標 repo，只讓 subagent 從中擷取最小 fixture。

```bash
mkdir -p ".verification/$(date +%F)/<slug>"
git -C <repo> fetch -q origin
git -C <repo> grep -n "<函式或欄位>" "origin/<上線分支>" -- '*.ts' '*.tsx' '*.js'
```

## Step 3: 派 subagent

只派一個，`model: "sonnet"`，背景執行。派工 prompt 照下面骨架填，「已確認的事實」只寫 Step 2 有證據的項目，並附證據路徑：

```text
在 <repo> 修一個 production 錯誤，開 base 為 `<上線分支>` 的 PR。回報與 PR 用使用者的語言。

## 已確認的事實（不用重查）
- 錯誤與量：<msg>，上線前 <N1>／上線後 <N2>（24h），stack：<關鍵 frame>
- 根因：<檔案:函式> 在 <輸入條件> 時 <壞法>
- 觸發實例：<公開 GET URL>，原始回應在 <證據路徑>，只擷取最小 fixture
- 已排除：<查過但不是的路徑>

## 要做的事
1. 先讀 repo 的 CLAUDE.md／AGENTS.md 並照做
2. 從 origin/<上線分支> 開新 worktree 與分支，不在主 worktree 切分支；repo 用 husky 時新 worktree 先跑 `npx husky install`
3. 修正：<修正方向>；既有正確輸入的行為不變
4. 確認舊資料修正後的呈現與修正前一致；不一致就停下回報，不自行設計新行為
5. 用 fixture 實跑證明修正前的實際影響（整頁失敗／退回／只少一塊），不要只讀程式碼推論
6. 測試：修正前紅、修正後綠，加 null／缺欄位／有效輸入回歸案例
7. 本機跑相關測試、type-check、lint，全綠
8. 只 stage 改到的檔；不 --no-verify、不 git add -A、不 git stash -u
9. push，gh pr create --base <上線分支>，repo 規則要求時掛 preview label；PR 描述寫結論、根因（附量與 stack）、修法、對舊資料的影響、Test plan（只勾實際驗過的）
10. 等 CI 跑完，回報每個 check

## 禁止
- 不 merge、不 --auto
- 不登入或寫入 production／上線分支環境
- <repo 內刻意保留、不可順手改的行為>

## 回報（≤ 25 行）
PR URL／分支／head、修法摘要、舊資料呈現、修正前實際影響（附指令與關鍵輸出）、紅綠證據、本機檢查結果、CI 各 check、preview URL、偏離 prompt 之處與原因
```

派出後告訴使用者完成的定義（PR、紅綠證據、舊資料影響、CI、KB 紀錄），然後等 subagent 回來再一次回報，中途只在卡住或需要使用者裁決時出聲。

## Step 4: 驗收與回收

subagent 回來後，主對話不能只憑它的回報說完成：

```bash
gh pr view <PR> --json baseRefName,headRefOid,labels,mergeable
gh pr checks <PR>
gh pr diff <PR> --name-only
```

- 確認 base 是上線分支、label 有掛、diff 只有預期的檔。
- CI 有 pending 就寫「CI pending」，不寫「CI 綠」。
- 修正影響 UI 或使用者看得到的行為時，提醒使用者在 preview 驗收（可串 `/pr-evidence-comment`）；沒有 preview 證據之前，不把 merge 列為選項。
- 回收前把根因與修法寫進 KB 的 learned 目錄並掛 INDEX（未設定 KB 就略過並說明）。

## 回報格式

結論先出（≤ 5 行）：PR 連結、根因一句話、修正前的實際影響、CI 狀態、還差什麼才能 merge。使用者說「展開」再給證據細節。
