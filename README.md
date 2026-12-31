# agent-skills

My personal [Agent Skills](https://agentskills.io/) collection for Claude Code.

> 版本策略見 [VERSIONING.md](VERSIONING.md)、變更記錄見 [CHANGELOG.md](CHANGELOG.md)。主線 `v3.x`（自 `v3.0.0` 起移除 9 支零用量 skill 指令與 `agents/` 退出指令清單，仍只依賴 Claude Code 內建 primitives）；`v2.x` 最後版本為 `v2.2.0`；需要 everything-claude-code plugin 的舊版凍結於 `v1.28.0`。

## 情境型 rules 的觸發式安裝

`rules/` 底下的規則一般 symlink 進 `~/.claude/rules/common/`，**每個 session 全文載入**。
對「每次都要守」的紀律是合理的；但情境型規則（`debug-triage-order` 只在 debug 線上 bug
時適用、`worktree-prompt` 只在開工那一刻適用）其餘 session 付了 token 卻用不到——
實測兩份合計約 1,120 tokens。

`scripts/hooks/` 提供同樣規則的 `UserPromptSubmit` 觸發式版本：每 session 成本 0，
命中情境才注入。兩種模式二選一，安裝與取捨見
[`docs/hooks-setup.md`](docs/hooks-setup.md) 第三篇。

## Install

```bash
npx skills add ashe-li/agent-skills --global
```

<details>
<summary>Update / 新增 skill</summary>

```bash
# 更新已安裝的 skills
npx skills update

# 若有新增 skill，需重新 add
npx skills add ashe-li/agent-skills --global
```

</details>

<details>
<summary>安裝後確認載入的版本與 repo 一致</summary>

`npx skills add` 安裝的是 GitHub 的**同步快照**，不是你手上的 checkout——PR 合併後不會自動生效，要跑一次 `npx skills update`。改完 skill 就宣稱「已生效」是錯的，驗一下：

```bash
# 逐支比對安裝端與 repo；有輸出就是落後
for d in ~/.agents/skills/*/; do s=$(basename "$d")
  [ -d "<你的 checkout>/$s" ] && \
    { diff -rq "$d" "<你的 checkout>/$s" >/dev/null 2>&1 || echo "STALE: $s"; }
done
```

另外快照**只同步 `SKILL.md`**，同層的 `scripts/` 不會一起下來。所以 SKILL.md 裡引用的 `scripts/plan_runner.py` 指的是 **repo checkout** 的路徑，不是快照——切分支、關掉 PR、清理殘留之後，回頭確認那些被引用的路徑還在。

若你偏好「改 repo 就立刻生效」，可以把 `~/.claude/skills/<name>` 直接 symlink 到 checkout（`ln -sfn <你的 checkout>/<name> ~/.claude/skills/<name>`）。代價是 `npx skills update` 管不到它，而且**主 repo 切分支會連帶換掉生效中的 skill 版本**——要改的正好是當下在用的 skill 時，請在 sibling worktree 施工。

</details>

## 雲端工作階段（cloud session）

雲端讀不到你電腦上的 `~/.claude/skills/`。把 `scripts/cloud-setup.sh` 設進雲端環境的 Setup script，每個 repo 就能共用這一份，不必把技能複製進各個 repo。步驟、限制與確認方式見 [`docs/cloud-setup.md`](docs/cloud-setup.md)。

## 知識來源設定

agent-skills 只放引擎與流程；驗證 profile、checklist、既往 RCA 等知識放在你自己的知識庫，不進本 repo。要讓相關步驟讀得到，擇一設定知識庫根目錄：

- 環境變數 `AGENT_SKILLS_KB_HOME`
- 或檔案 `${XDG_CONFIG_HOME:-$HOME/.config}/agent-skills/kb-home` 的第一行

兩者都沒設定、或指向不存在的目錄時，用到知識庫的步驟降級（印一行說明、只跑通用步驟），不會報錯。目錄結構、解析順序與降級矩陣見 [`docs/knowledge-source-contract.md`](docs/knowledge-source-contract.md)；解析的參考實作是 `scripts/kb_source.py`。

## 瀏覽器視窗攔截（選用，macOS）

`python3 scripts/headed_guard/install.py` 安裝後，agent 在 Mac 上開自動化瀏覽器視窗的指令會被擋下，Playwright 腳本改成無畫面執行，避免搶走鍵盤焦點。放行方式、移除與限制見 [`docs/hooks-setup.md`](docs/hooks-setup.md) 第六篇。

## 驗證 gate hook（選用）

`scripts/hooks/verify-gate.sh` 提供三個 gate（`pre_pr`、`ui_acceptance`、`ci_evidence`），預設全部關閉，不安裝就沒有任何影響。建議先開 observe：只在本機決策紀錄追加一行，不攔任何動作，不算防護；量到數字之後才逐一決定是否升 enforce，只有 enforce 才會擋。gate 防的是遺漏，不防蓄意偽造。安裝、模式與已知盲點見 [`docs/hooks-setup.md`](docs/hooks-setup.md) 第四篇。

## Usage

```
/pr                        # commit + push + PR（自動偵測 open PR）
/pr 1234                   # 更新指定 PR
/update                    # 更新知識庫（docs + patterns）
/update /pr                # 知識沉澱 + PR 一條龍
/design <需求>              # 建立實作計畫 → plans/active/<slug>.md
/simplify                  # 自動修正程式碼（dead code、命名、nesting）
/notion-plan <URL>         # Notion 需求 → 實作計畫
/notion-report <URL>       # 把成果寫回 Notion（連接器優先，指定收件對象）
/worktree                  # 列出所有 worktree 狀態
/worktree create <name>    # 建立新 worktree
/worktree cleanup          # 跨 repo（全機）清理已 merge 的 worktree；別名 clean／clear／清理／清除
/worktree cleanup --here   # 只清當前 repo（保護與全機相同）
scripts/worktree-cleanup.sh                 # 跨 repo 批次盤點，dry-run（預設）
scripts/worktree-cleanup.sh --fetch --apply # 跨 repo 實際清理（只刪目錄、不刪 branch）
scripts/worktree-cleanup.sh --fetch --apply --only <path> # 只動核准過的路徑
scripts/worktree-cleanup.sh --fetch --apply --evidence-dir <絕對路徑> # 先備份 .verification/、比對一致才移除
/plan-archive              # 歸檔已完成的 plan
/evidence-check <技術決策>     # 四維度獨立證據查驗（single-shot）
/handoff                   # 產出跨 context 接手 prompt（適用 compact 前/換機器/開新 session）
/blast-radius              # 改共用元件前，找出安全所依賴的那一個事實並實跑證明
/ask-advisor               # 請更強的模型讀過整段對話後給方向建議
/ask                       # 整理對話裡還沒裁決的事，用提問視窗逐題問使用者
/ask <主題>                 # 對話裡已在談的主題：只問跟它有關的待決事項
/ask <任務描述>             # 還沒談過的任務：開工前需求訪談，先看現況，分輪問清楚，整理成需求摘要
/artifact-style            # 做 Artifact 時套用晨報風格版型（動手前先問一句）
/plan-run <plan.md>        # 依 plan DAG 推進實作（Stop hook 每輪注入下一步）
/dispatch-loop             # 逐 step 派工 + 抽查驗收 + token 預算的委派迴圈
/figma-verify              # Figma vs local 對齊表 + ship gate
/pr-evidence-comment       # headed 驗收 → 截圖 → 附圖發成 PR comment
/verify-change             # 依 repo profile 在最終 HEAD 跑快檢、挑驗收項目、寫 receipt
```

## Skills 總覽

| Skill | 說明 |
|-------|------|
| [`/pr`](#pr--pr-自動化) | commit + push + PR，自動寫 description |
| [`/update`](#update--更新知識庫) | 文件更新 + 模式提取，可串接 `/pr` |
| [`/design`](#design--開發設計) | 盤點資源 → Plan agent → plan |
| [`/simplify`](#simplify--自動修正) | `/code-review` 後自動修正（並行互補模式） |
| [`/notion-plan`](#notion-plan--notion-需求轉計畫) | Notion URL → 自動建立實作計畫 |
| [`/notion-report`](#notion-report--把成果寫回-notion) | 把成果寫回 Notion，連接器優先，其次 API，最後退回瀏覽器 |
| [`/worktree`](#worktree--git-worktree-管理) | Worktree 建立、狀態、清理 |
| [`/plan-archive`](#plan-archive--歸檔-plan) | 將完成的 plan 歸檔至 `plans/completed/` |
| [`/plan-run`](#plan-run--plan-dag-推進器控制流在-stop-hook) | 依 plan.md DAG 推進實作，控制流在 Stop hook（harness 每輪強制查 state 並注入下一步） |
| [`/dispatch-loop`](#dispatch-loop--委派推進迴圈) | 主模型只指揮不下場：逐 step 派工、抽查驗收、token 預算、回收前 KB gate |
| [`/figma-verify`](#figma-verify--figma-vs-local-對齊與-ship-gate) | Figma MCP + Playwright headed + token/文案對齊表 + `/goal` Haiku visual gate |
| [`/pr-evidence-comment`](#pr-evidence-comment--headed-驗收--截圖--pr-comment-附圖) | headed 驗收 → 截圖 → 主對話目檢 → 逐項 PASS/FAIL + 附圖發 PR comment；由 `/pr` Step 5.5 串接 |
| [`/verify-change`](#verify-change--依-profile-驗證變更) | 依使用者知識庫的 repo profile 判定快檢、驗收項目與 receipt；沒有 profile 或腳本時降級為手動流程 |
| [`/evidence-check`](#evidence-check--獨立證據查驗) | 四維度並行調查(學術/業界/實踐/社群)，偵測跨來源衝突 |
| [`/handoff`](#handoff--跨-context-接手-prompt) | 萃取對話脈絡，產出可貼到新 context/compact 後的自包含 prompt |
| [`/blast-radius`](#blast-radius--改動會在別處弄壞什麼) | 改共用元件或 shared API 前，找出安全所依賴的那一個事實並實跑證明（證據 5 級） |
| [`/ask-advisor`](#ask-advisor--請更強的模型看過整段對話) | 動手前需求不明確或卡關時，把 session 逐字稿交給唯讀顧問判斷方向；接替內建 advisor |
| [`/ask`](#ask--用提問視窗把事情問清楚) | 用提問視窗問使用者：不帶參數整理待決事項，帶已在談的主題只問該主題，帶還沒談過的任務做開工前需求訪談並產出需求摘要 |
| [`/artifact-style`](#artifact-style--晨報風格的-artifact-版型) | 做 Artifact 頁面時套用的晨報風格版型：上半部 30 秒看懂，下半部是能操作圖的長文；動手前先問，同意才套用 |
| [`/rca`](#rca--四路平行-rca--對抗式彙整) | 告警（Sentry／Grafana／CI）→ 四路唯讀平行調查 → 用新證據裁決矛盾 → 根因＋falsifier＋修復 PR 草稿 |
| [`/alert-triage`](#alert-triage--firing-alert-live-data-rca--分類) | firing Grafana/Loki alert → live-data RCA → 分類 benign vs real；real 才開 guardrail PR，report 沉澱到 KB |
| [`/hotfix-fix`](#hotfix-fix--內容交給-subagent-實作--上線分支-pr-掛-preview--preview-驗收) | 指令後面的內容原文交給 subagent 拆任務實作 → 上線分支 PR 掛 preview → fresh-context 驗收員在 preview 逐項檢查並貼回 PR，不 merge |

---

### `/pr` — PR 自動化

總結當前工作、commit、推送並建立或更新 PR。

<details>
<summary>Features & 串接細節</summary>

- Git 分析 + 對話脈絡雙重分析，PR description 涵蓋 what 和 why
- 對話脈絡提取社群共識與反面意見，納入 PR description Context
- Step 2 Quick Review（安全性、正確性、debug code、TypeScript 型別），觸及安全敏感面時委派內建 `/security-review`
- Step 2b 委派內建 `/simplify` 自動修正可修正問題（dead code、命名、nesting、重複程式碼）
- Step 2c 自動檢查已完成的 plan 並歸檔至 `plans/completed/`
- 自動偵測是否已有 open PR，決定建立或更新
- PR description 包含 Summary、Context、Changes、Test plan
- **Linear ticket 強制帶入**：從對話、branch 名、commit message、既有 PR 偵測 `<TEAM>-<number>`（team key 從 branch 名 `<type>/<team>-<number>-<slug>` 或 repo 既有 commit 推斷），PR 標題必須帶字面編號（預設 `(ABC-1234)` 放尾巴）；branch 名走 `<type>/<team>-<number>-<slug>`（Step 3.5），已推上遠端的 branch 不改名
- **Step 5.2 CI 收集檢查**：變更的測試檔，其識別碼是否真的出現在該 PR head 的 CI log（`scripts/ci_collected.py ids`）；綠燈證明不了新測試有被跑到。log 不列識別碼時判 UNVERIFIABLE，不寫「CI 綠」
- **Step 5.5 截圖驗收 gate**：PR 建立/更新後依變更類型分類（UI 互動 → 截圖；純移除/重構 → 量測；API → 測試輸出），需要時用 AskUserQuestion 問使用者要不要現在跑 `/pr-evidence-comment`，跑完把逐項 PASS/FAIL 回填 Test plan。從 `/update` 串接跳過 Step 2 時，此判定不隨之跳過

</details>

### `/update` — 更新知識庫

將 session 工作沉澱為文件與可復用知識。Pipeline: 文件更新（general-purpose）→ 審查 + 安全閘門（general-purpose + `/security-review` 並行）→ context 整理 → pattern 提取（inline 5 維評分）

<details>
<summary>Features & 串接細節</summary>

- 自動掃描變更並更新 docs/codemaps/README（`general-purpose` agent 執行，主模型逐條 `git diff` 驗證，不採信 agent 自述）
- fresh-context `general-purpose` agent 審查文件品質，確保文件與程式碼一致；觸及安全敏感面時並行委派內建 `/security-review`
- **對話 context 整理**：提取決策脈絡、研究成果、使用者偏好，HITL 確認後寫入知識庫
- Step 4 inline 5 維度評分提取可復用 patterns（取代 ECC learn-eval），強制 frontmatter + 至少 3 分才保存
- **Manifest-driven 知識庫驗證**：工作前建立期望清單，完成後用 grep/glob/count 做 set difference 驗證，不依賴 LLM 語意判斷
- **Pipeline 串接**：`/update /pr` 一條指令完成知識沉澱 + PR 交付，自動去重

**`/update /pr` 資源去重：**

| `/pr` 步驟 | 單獨執行 | 從 `/update` 串接 | 原因 |
|-------------|:-------:|:-----------------:|------|
| Step 1a: Git 分析 | 完整 | 完整 | 目的不同 |
| Step 1b: 對話脈絡 | 完整 | 完整 | `/update` 不做此步驟 |
| Step 2: Quick Review | 完整 | **跳過** | `/update` 已做更深度審查 |
| /pr Step 3-6 | 完整 | 完整 | 無重疊 |

</details>

### `/design` — 開發設計

接收功能需求，盤點可用資源，透過內建 **Plan** agent 建立實作計畫。輸出至 `plans/active/<slug>.md`。

<details>
<summary>Features</summary>

**Pipeline:** 資源盤點 → 複雜度評估 → Plan agent（含架構決策 + 社群共識/反面意見）→ 品質與架構審查（`general-purpose` subagent 隔離）→ Plan Mode 呈現 → 寫入 plan 檔案

- 自動盤點內建 agents（`Plan`/`Explore`/`general-purpose`）與內建 skills（`/code-review`、`/security-review`、`/simplify`、`/verify`），資源分配須經盤點確認
- Plan agent 含業界實踐與標準化方案參照（RFC、OWASP、12-Factor 等）、社群共識與反面意見揭露
- 中等以上複雜度：Plan agent 輸出架構決策（替代方案、相容性、可擴展性、效能/安全影響、文件影響評估）
- 品質審查使用 `general-purpose` subagent 隔離執行（已禁用的 `architect` agent 不再使用，見 [`rules/refactor/remove-architect-pipeline.md`](rules/refactor/remove-architect-pipeline.md)），含社群共識與反面意見驗證維度，問題可回饋修正（最多 2 次迭代）
- plan 含 Community Consensus & Dissenting Views 表格和品質保障步驟
- Step 0 追蹤預設用回覆內的文字 Step 清單；只有 session 確實有 Task 工具時才詢問是否改用 TaskCreate/TaskUpdate（見 [`rules/task-tracking-availability.md`](rules/task-tracking-availability.md)）
- Step 4b 用 `EnterPlanMode` 呈現計畫（Claude Code 2.1.77+ accept 時自動觸發 session auto-naming），使用者確認後才寫入檔案
- Step 6 可選進入 worktree 隔離開發
- Step 7 依複雜度推薦推進方式：LLM 自主推進 / `/plan-run`（Stop hook 驅動，裝了 hook 就會自動逐步推進）
- 不自動執行實作，使用者確認後才開始

</details>

### `/simplify` — 自動修正

`/code-review` 後自動修正程式碼品質問題，形成「診斷 → 治療」並行互補 pipeline。

<details>
<summary>Features & 並行互補模式</summary>

**Pipeline:** `/code-review`（只讀、診斷）→ `/simplify`（可寫、治療）

- Claude Code 內建 `/simplify` skill 執行自動修正（reuse/簡化/效率/altitude 面向，只做品質清理不抓 bug，抓 bug 用 `/code-review`）
- 修正範圍：dead code 移除、命名改善、nesting 降低、重複程式碼合併
- HITL 確認：修正完成後讓使用者選擇適用全部 / 逐一確認 / 跳過
- 無可修正問題時自動跳過，不增加額外 token 消耗

**整合位置：**

| Skill | 整合方式 |
|-------|---------|
| `/pr` | Step 2b，Quick Review 後自動修正 |
| `/design` | Plan 模板 Phase 2 品質保障步驟 |
| `/update` | 不整合（文件審查不適用） |

**不加 /simplify 的情況：**
- 文件審查 pipeline（`general-purpose` 審查文件品質，非程式碼）

</details>

### `/notion-plan` — Notion 需求轉計畫

貼上 Notion URL，自動擷取內容並串接 `/design` 建立實作計畫。

<details>
<summary>Features</summary>

- 支援 `notion.com`（新主網域）、`app.notion.com`（含 `/p/` 路徑）、`notion.so`（舊網域）、`notion.site`、短網址等多種 URL 格式
- 優先用 Notion 連接器（MCP）讀取：不開瀏覽器，屬性與完整留言串一併取得
- 沒有連接器或讀不到時退回 `playwright-cli`（Notion 為 CSR，不用 WebFetch），自動處理長頁面捲動載入、Toggle 展開、登入偵測
- 擷取內容整理為結構化 Markdown 後，自動觸發 `/design`

</details>

### `/notion-report` — 把成果寫回 Notion

`/notion-plan` 的反向：那個從 Notion 讀需求進來，這個往 Notion 寫結果出去。

<details>
<summary>Features</summary>

**三條寫入路徑，自動選路**（有連接器走連接器，其次 `NOTION_TOKEN` 有值走 API，否則走 browser；`--via` 可強制）：

| 路徑 | 前提 | 代價 |
|---|---|---|
| **連接器**（優先） | 已連上 Notion MCP 連接器，且帳號對該頁有編輯權限 | 不開瀏覽器、免 token；支援留言、附圖、表格 |
| **API** | 需自建 internal integration，且頁面要加進 Connections | 不開瀏覽器、不注入 snapshot、幾乎不吃 context |
| **browser**（退路） | 沿用 `/notion-plan` 的 `notion-profile` 登入 session，免 token | 要開瀏覽器，較慢 |

公司型 workspace 常需管理員核准才能建 integration，所以沒有連接器時，browser 路徑是很多人的唯一可行路徑。三條路的「定對象 → 組稿 → dry-run」完全共用，只有寫入動作不同。

- **依收件對象調整內容**：`--to pm|design|ops|eng`（可多選），各自有該寫與刻意不寫的項目；未指定時以 `AskUserQuestion` 詢問，不自行推測
- 兩種寫入模式：`--mode append`（預設）／`--mode comment`（連接器與 API 路徑）
- 只做 append 與 comment，**不刪除、不覆寫**既有內容
- 寫入前強制 dry-run 過目，寫入後讀回驗證（browser 路徑另檢查 `occurrences: 1`，防重複寫入）
- browser 路徑用 synthetic paste event 讓 Notion 自己解析 Markdown，**不碰系統剪貼簿、不需 clipboard 權限**

細節見 [`notion-report/SKILL.md`](notion-report/SKILL.md)。

</details>

### `/worktree` — Git Worktree 管理

Worktree 生命週期管理。統一存放至 `~/Documents/<repo>-<name>`。

<details>
<summary>子指令 & Features</summary>

| 子指令 | 說明 |
|--------|------|
| `status`（預設） | 列出所有 worktree + PR 狀態 + 磁碟用量 |
| `create <name>` | 建立新 worktree |
| `cleanup`（別名 `clean`／`clear`／`清理`／`清除`） | 預設跨 repo 清理已 merge/closed PR 的 worktree；`--here` 只清當前 repo；無法辨識的子指令改走 status |
| `prune` | 清理孤立 metadata |

- Repo-agnostic：自動偵測 repo 名稱
- PR 偵測：顯示每個 worktree 對應的 PR 狀態
- 確認閘門：cleanup 前顯示清單等待確認
- Legacy 標記：標記非標準路徑（`.claude/worktrees/` → `[legacy]`）

</details>

### `/plan-archive` — 歸檔 Plan

將 `plans/active/` 中完成的 plan 移至 `plans/completed/`，補上驗證結果與完成時間。

<details>
<summary>Features</summary>

- 自動偵測待歸檔的 plan（或手動指定檔名）
- 補充「狀態：完成」標記與驗證結果段落
- 內建 Hook 設定：`ExitPlanMode` PostToolUse hook 自動存至 `plans/active/`（安裝步驟見 [`docs/hooks-setup.md`](docs/hooks-setup.md)，同一份文件的第二篇是 `/plan-run` 的 Stop hook）
- 內建 Rule 範本：加入 CLAUDE.md 確保主動歸檔

**目錄規範：** `plans/active/` → 進行中 ｜ `plans/completed/` → 已完成 ｜ `plans/archived/` → 長期封存

</details>

### `/evidence-check` — 獨立證據查驗

對單一技術主張從 4 個維度(學術研究、業界標準、最佳實踐、社群共識)做獨立原始研究。

<details>
<summary>Features</summary>

- 2 個並行 subagent(haiku)分組調查：Formal Sources(D1 學術 + D2 業界) / Practitioner Sources(D3 實踐 + D4 社群)
- 跨維度衝突偵測：AGREE / PARTIAL / CONFLICT / NO-DATA 判定
- 整體 Verdict：WELL-SUPPORTED / CONDITIONALLY-SUPPORTED / WEAKLY-SUPPORTED / CONFLICTED / INSUFFICIENT-EVIDENCE
- 輸出格式與 `/design` plan 相容(Industry & Standards Reference + Community Consensus 表格)，可直接貼入
- Step 0 HITL：執行前告知成本預估（2 路 Haiku・中），使用者確認後才啟動
- 與 `/design` 互補：/design 做 inline 驗證(驗證計畫中已有引述)，/evidence-check 做獨立深度調查

**方法論依據：** EBSE 四類證據分類(Kitchenham et al., 2004)、ITIL CMDB Reconciliation、DAMA-DMBOK Completeness

</details>

### `/handoff` — 跨 context 接手 prompt

當你要切換 context（開新對話 / 即將 `/compact` / 換機器繼續 / 隔天再戰），自動萃取本次對話脈絡，產出**自包含的接手 prompt**，貼到任何新 context 都能無縫接手。

<details>
<summary>Features</summary>

- **單一 skill 涵蓋兩種情境**（本質都是缺對話記憶）：新 context 接手、`/compact` 前準備
- **7 區塊 manifest**：任務目標 / 當前進度 / 決策脈絡 / 環境快照 / 重要 context / 待辦項目 / 立即可執行的下一步（對齊 v1.21.0 DAMA-DMBOK Completeness 慣例）
- **環境快照「相關性標註」**：stash、`plans/active/*.md`、其他 untracked 檔案逐項標註相關 vs 不相關，避免接手者誤判（誤 pop stash、誤碰其他任務的 plan）
- **HITL 三選項輸出**：直接顯示 / 寫入 `.claude/handoff/<timestamp>.md` / 兩者皆要
- **完整率閘門**：< 70% 阻止輸出，要求補充對話資訊後重跑
- **與既有方案差異**：純文字 prompt（vs ECC `save-session` 的 JSON），跨環境/跨機器/跨 LLM 通用，不需特定 runtime 載入

**觸發語句範例：**
- 「給我新 context 完整需要的 prompt」
- 「我要準備 compact 了，給我 compact 之後可以用的 prompt」
- 「幫我整理 handoff」
- 「我要換機器繼續，給我接手用的 prompt」

</details>

### `/blast-radius` — 改動會在別處弄壞什麼

改共用元件、shared API／hook／util 之前，找出改動在 diff 之外會弄壞什麼，並用實跑程式證明「它安全所依賴的那一個事實」。模型可自動觸發。

<details>
<summary>Features</summary>

- 不交長篇書面分析：找出整個結論所依賴的一兩個事實，用實跑程式證明
- 證據分 5 級：我說的／我指出那一行／我走過失敗路徑／我實跑過／我在 running app 重現，並說明停在哪一級
- 看 grep 停下的地方：函式庫原始碼與 pinned version、執行時序、API JSON／DB 欄位／wire format、feature flag、三層以外的下游
- 確認的風險與「查過已排除」分開列，引用真實 `file:line`
- 大型改動可派多個 model 各自獨立回答再合併
- 位置在 `/verify-change` 之前，產出的證據可交給 `/evidence-gate` 當宣稱的證據；證據存 `.verification/YYYY-MM-DD/`

**觸發語句範例：**
- 「改共用元件」
- 「這個改動會影響哪裡」
- 「blast radius」「what could this break」
- 「改 shared API／hook／util 前」

**來源：** 移植自 cursor/plugins pstack（a19705b），已改寫。

</details>

### `/ask-advisor` — 請更強的模型看過整段對話

接替 Claude Code 將停用的[內建 advisor](https://code.claude.com/docs/en/advisor)（訂閱與 Console 帳號 2027-01-05）。把目前 session 匯出成精簡逐字稿，交給唯讀顧問（預設 Fable）判斷方向。模型可自動觸發。

<details>
<summary>Features</summary>

- 兩個時機：動手前需求不明確、卡關（同一個錯誤第二次或結果對不上預期）；換做法與宣告完成前由主模型自己檢查
- 顧問讀逐字稿而不是主模型的摘要，避免把主模型的誤解一起帶過去
- 逐字稿分得出使用者親手打的訊息與自動通知；疑似憑證以樣式遮蔽（不保證完整），檔案權限 0600，不含 thinking
- 先給短版，通常約 3 萬字（每一則使用者訊息＋最近一段對話，使用者訊息太多時截短較舊的），完整版另存、段落編號相同，顧問需要時自己搜尋
- 顧問定義 `agents/advisor.md` 只有 Read／Grep／Glob，要 symlink 進 `~/.claude/agents/` 並開新 session 才會註冊
- 看方向，不取代驗收；建議與第一手證據衝突時帶證據再問一次

**觸發語句範例：**
- 「問一下顧問」「請顧問看一下」
- 「第二意見」「這個方向對嗎」

</details>

### `/ask` — 用提問視窗把事情問清楚

把該由使用者決定的事集中成 AskUserQuestion 提問視窗。不帶參數時整理目前對話裡還沒裁決的事項；帶一個對話裡已在談的主題時只問跟它有關的事項；帶一件還沒談過的任務時做開工前需求訪談，問完產出需求摘要。模型可自動觸發。

<details>
<summary>Features</summary>

- 題目寫法：每題自帶脈絡（視窗可能蓋住前文）、區分誰執行時寫「Claude Code」與「使用者」、建議選項查過風險才標、三項以上決策或議題先前沒在對話裡出現過時先在內文列清單
- 出題前先分類：查得到的事實先查、有證據能判的自己決定並回報理由，只有取捨看使用者偏好的才問；不可逆、對外、動到別人東西的一律問
- 待決事項：依相依順序分輪，一輪最多四題；沒有要問的就不開視窗
- 需求訪談：先讀相關檔案再出題，最多三輪，產出含「已決定」與「仍是假設」的需求摘要；需要實作計畫、而且環境裝了 `/design` 時交給它，沒裝就直接動手
- 在 subagent 裡不開視窗，改回報給主對話；非互動環境或工具不存在時寫成編號清單

**觸發語句範例：**
- 「用提問視窗問我」「有什麼要我決定的」
- 「先訪談我」「把需求問清楚再做」

</details>

### `/rca` — 四路平行 RCA ＋ 對抗式彙整

輸入一則告警（Sentry issue、Grafana alert 連結，或 CI 失敗的 URL），同時派出四個唯讀調查 agent，再由一個 fresh-context 的 SYNTHESIS 把結果收斂成可驗證的根因。

<details>
<summary>Features</summary>

- **四路同時跑，各自只有窄範圍的唯讀權限**：OBSERVABILITY 撈 metrics／logs／Sentry events，只收數字不收形容詞；HISTORY 找 30 天內碰過相關路徑的 commit，附日期與作者；KNOWLEDGE 查 KB 裡的過去事故，AD 編號決策逐字引用；INFRA 查 cluster／CDN／terraform 的 drift、orphan PDB、lifecycle rules、spot 事件
- **每一路都要預測其他路會看到什麼**，讓 SYNTHESIS 有明確的對照點找矛盾
- **矛盾只能用新證據裁決**：SYNTHESIS 要自己跑唯讀指令來解，不能挑信心比較高的那一路；解不了的標 `UNRESOLVED`
- **根因要附 falsifier**：寫出「哪條查詢結果是 X 就推翻」；寫不出 falsifier 的，信心最高只能給 LOW
- **四類分類**：`SELF-INFLICTED → CODIFY`、`DRIFT → REVERT`、`REAL DEFECT → FIX`、`EXTERNAL／BENIGN → RECORD`。看到 drift 時，預設先問「這是不是該寫進 IaC 的正確狀態」
- **兩條反模式護欄**：不用字面資源名 grep 判斷 IaC 有沒有管理（要看 `terraform state list`，並追資源名怎麼組）；沒讀到值之前不把 placeholder 當成 secret 回報
- **附 `scripts/obs_http.py`**：subagent 拿不到主對話的 MCP，改用這支 GET-only helper 查 Grafana／Sentry。憑證執行時從 `~/.claude.json` 讀，不落地、不印出
- 修復 PR 只擬草稿，附 rollback checklist；開 PR 前（G1）、動到後端資源時（G3）、根因信心 LOW 時（G4），一律停下來等使用者確認
- 與 `alert-triage` 互補：只需判斷一則 Grafana 告警是 benign 還是 real 時，用 `alert-triage` 就夠

**首跑實例（2026-09-22）**：Sentry `item with id nmsd must have "output" method`，258 個 issue、4,135 次事件，查出來是廣告素材注入的第三方驗證腳本。降噪 PR 已 merge（web-app PR 8228）。

</details>

### `/alert-triage` — Firing Alert Live-Data RCA ＋ 分類

收到一則 firing Grafana／Loki alert，先對 live 資料（grafana MCP、kubectl）做 root-cause analysis，再判斷是 benign false-positive 還是 real regression。real 才提 guardrail fix 並開 PR；benign 只記錄理由、不開 PR。最後產一份繁體中文 RCA report 沉澱到知識庫。

<details>
<summary>Features</summary>

- **分類先驗來自內部 incident KB**，不是通用 SRE 知識：每次先 grep KB 撈既有 RCA 當 priors，再對照當前 alert
- **下結論前必做 live verify**；只靠 alert 描述、runbook、config 推論的結論一律標 `provisional`。runbook 歸因視為待驗證假設，與實測衝突時以 live 為準並寫出「runbook 說 X，實測 Y」
- **benign／real 不是純二元**：同一個 alert 可以拆成 sub-signal 分別處理（例如 imgproxy 422 的 two-classes）
- **HITL Gates（G1–G4）**：開 PR、動後端資源等不可逆動作前停下來等使用者確認
- 附 `fixtures/`：5 個代表案例（imgproxy 422、CF Tunnel 404、ARC arm64 cold-start、cert-manager webhook、Loki OOM）與驗收結果，作為分類決策的回歸樣本
- 與 `/rca` 互補：只需判斷單一 Grafana alert 是 benign 還是 real 用 `alert-triage`；要跨 metrics／git／KB／infra 交叉比對時用 `/rca`

</details>

### `/artifact-style` — 晨報風格的 Artifact 版型

做 Artifact 頁面時套用的版型：米白紙面、襯線大標題、一張能操作的手繪圖、2–4 欄摘要，下半部是能邊讀邊操作圖的長文。模型可自動觸發；動手前會先問一句要不要套用，同意才套。它只管頁面長相與寫法，不會去讀行事曆或信件產生每日晨報。

<details>
<summary>Features</summary>

- 依成品決定套用多少：解說、教學、研究說明套完整版型；報告、摘要、清單、儀表板只套上半部和外觀；簡報、試算表、Claude Doc 只借配色、標題和語氣
- 上半部的圖依題目六選一：線、一群點、時間軸、長短、前後對照、路線，每種都能直接操作（滑桿、切換、拖曳、按鈕）
- 不問也不套用的情況：排程或沒人在場、使用者已指定別的風格；同一段對話答過就沿用那個答案
- 只有一個 `SKILL.md`：頁面樣板 `template.html` 與靜態檢查 `check.py` 放在文末附錄，用文件裡的一行指令取出
- 配色與上半部的版型參考 Claude 內建的 `morning` skill，文字與程式另寫

**觸發語句範例：**
- 「做成一頁」「做個網頁給我看」
- 「把這個機制做成 Artifact 解說」

</details>

### `/hotfix-fix` — 內容交給 subagent 實作 → 上線分支 PR 掛 preview → preview 驗收

用法是 `/hotfix-fix <內容>`。內容可以是要修的問題、錯誤訊息、Sentry／Loki 線索或驗收條件，可以有多項。主對話不先調查，把內容原文交給 subagent。

<details>
<summary>Features</summary>

- **內容原文照轉**：派工 prompt 用引用區塊放使用者原文，主對話的補充另起一段標明，不摘要、不改寫
- **實作 subagent 自己拆任務**：每項寫出「完成的樣子」與「在 preview 怎麼看得出來」，修之前先找證據，修正前紅修正後綠
- **上線分支 PR 掛 preview**：從上線分支開 worktree 與分支，PR base 與 preview label 以目標 repo 的 CLAUDE.md／AGENTS.md 為準，沒寫上線分支才用 `hotfix`
- **實作與驗收分開**：preview 部署後另派 fresh-context 驗收員，只給原文、任務清單與 URL，逐項 PASS／FAIL，先確認 preview 跑的是 PR head；FAIL 交回實作修，同一項二度 FAIL 就問使用者
- **不 merge、production 只讀**；驗收結果貼成 PR comment，回收前把教訓寫進 KB
- 與 `/rca`、`alert-triage` 的分工：要判斷告警真假用 `alert-triage`，要跨 metrics／git／KB／infra 完整 RCA 用 `/rca`，要把一段交辦內容直接修到 preview 驗過用 `/hotfix-fix`

</details>

### `/plan-run` — Plan DAG 推進器

依照 `plan.md` 的 Dependencies DAG 推進實作。**順序、依賴、跨 session 記憶都在 state file**（`plan_runner.py`）；讓它一輪接一輪跑下去的推力有兩種來源：

- **模式 A（預設，零安裝）** — 內建 `/goal`。`init --no-attach` 後下一道 `/goal` 就開始跑，終止條件用 `plan_runner.py` 自己印的 `Progress: N/N`
- **模式 B（選配）** — Claude Code 官方的 **Stop hook**：harness 每輪結束強制執行 `plan_runner.py hook-stop`，讀 state 決定要不要注入下一步。**值得裝的唯一理由是跨 session 續推**（pointer 檔自動接上，不必重下指令）。安裝見 [`docs/hooks-setup.md`](docs/hooks-setup.md)

實測兩種模式**一輪拿到的續推輪數相同**（9 輪，見下），差別只在跨 session。推進本身**不依賴 Task 工具**（順序與依賴都在 state file）。

<details>
<summary>Features</summary>

- **職責分離**：`plan_runner.py` + state file 決定「下一步做什麼」（依賴解析、順序、非法轉移驗證）；`/goal` 或 Stop hook 只決定「還要不要再跑一輪」。搞混這條分界就會誤以為換驅動器能換到別的東西
- **LLM 只負責執行**：把指定的 step 拿來執行，完成後回報 `complete` / `fail` / `skip`；最後一個轉移讓 plan 變成 all_done 時，runner 自動寫出執行報告到 `.plan-state/<slug>.report.md`，並在輸出最上方（header 之後、state view 之前）以 `## 結案報告（plan 已全部完成）` 區塊印出 `Report: <path>`；之後跑 `status` 也會在 `Progress` 行下方顯示 `結案報告：<path>`，不必手動再跑 `report`（純腳本，不呼叫 LLM；`/plan-archive` 歸檔時仍會重新跑一次嵌入 plan）。同時 Stop hook 的完成訊息會附上報告路徑，要求最終回覆貼出精簡版（進度行、各 phase 狀態表、「未完成與例外」全文），只寫進檔案不算交付
- **跨 session 續推（模式 B 專屬）**：pointer 存在 `~/.claude/plan-run/active/`，`/clear`、compaction、開新 session 之後第一輪結束就自動接上（plan 需位於 `$HOME` 底下）。模式 A 的 state file 一樣還在，只是要重下一次 `/goal`
- **State 持久化**：`<plan-dir>/.plan-state/<slug>.state.json` 保存所有 step 狀態 + 已展示過的 instruction（給 delta 模式用）
- **Task 工具 best-effort**：預設模型沒有這些工具（見 [`rules/task-tracking-availability.md`](rules/task-tracking-availability.md)），推進不受影響；有工具時 state machine 指定 subject / activeForm / addBlockedBy，LLM 照表填入，避免串錯依賴
- **Token 策略三層**：
  - `next` — full bootstrap（~2.8KB），首次拿完整模板
  - `complete / fail / skip` — delta 模式（150~2KB），只列本次新解鎖的完整模板
  - `index` — 純 trace（~500 chars），整體狀態一覽
  - `report` — 產執行報告（依 phase 列狀態／耗時／evidence／摘要），all_done 時 runner 自動寫檔，不必手動跑；**不計入推進迴圈 token**：純腳本執行、不呼叫 LLM
- **人工核准關卡（`Requires-Approval`）**：step 標 `- Requires-Approval: true` 後，hook 不指派、`start` 拒絕，要人跑 `approve` 才放行。key 寬鬆比對（大小寫、`-`／`_`／空白、粗體、`*` 或編號清單、全形字、`=` 都認得，漏冒號也擋），值是 **fail-closed**：只有 `false`／`no`／`0`／`none`／空值不需要核准，其他寫法一律擋下，無法辨識的值在 `init` 發 warning；key 拼錯同樣擋下並警告，多行時任一為 true 就需要核准。runner 分辨不出 `approve` 是不是人下的，不經 `start` 直接動手也攔不住，細節見 [`plan-run/SKILL.md`](plan-run/SKILL.md) Step 3.6
- **每 7 步一次 check-in**：實測 harness 對每個 turn 的 Stop 輪數設上限（9 次呼叫、8 次續推被採納），且該上限由所有 blocker 共用——多掛一支 blocker 不會換到更多輪。hook 主動在第 7 步（或更早的 phase 邊界）停下來留一輪餘裕，讓停的那刻落在有意義的檢查點，而不是撞上限被截斷；`PLAN_RUN_BLOCK_BUDGET=8` 可用滿。step `fail` 時 hook 不 block，交還 HITL gate

**何時用：**

| 情境 | Skill |
|---|---|
| 多 step 實作計畫需依序推進、避免漏步亂序 | `/plan-run` |
| 單次 step 執行需人工判斷順序 | LLM 直接派 agent（不需 plan state） |

</details>

### `/dispatch-loop` — 委派推進迴圈

`/plan-run` 決定「下一步做什麼」，`/dispatch-loop` 決定「這一步怎麼派、怎麼驗、花多少 token」。核心是**主模型不下場**：只寫派工 prompt、抽查回報、做視覺與設計裁決，實作一律委派並在 Agent tool 明帶 `model`（不明帶等於每隻 agent 都吃主模型額度）。

<details>
<summary>Features</summary>

- **派工 prompt 六格骨架**：目標／動機／範圍／既有慣例／驗收條件／回報格式，缺一格不發；另附搜尋、實作、重構、研究、審查五種型態的 agent + model 微調
- **抽查驗收**：不信任 subagent 自報——`ls` 驗檔案、`grep` 驗內容、`git log` 比對、測試親跑一次，過了才 `complete`
- **成本預估**：每 step 標【agent 數 × 模型層級 × 複雜度量級（小／中／大）】，不寫具體 token 數字；實際跑成高一級的形狀就停下重估；附 2026-07-10 實測教訓（30-agent 編隊 review 約等於全部實作 step 總和的一半——對小 repo 過度設計）
- **升級階梯與適用邊界**：結果不夠好時依序補自我驗證 → `effort` 升一級 → 升一級模型並從較低 `effort` 起跳；Haiku 只接錯了容易看出來的工作，不當 code 編輯預設路由；一條相依鏈、或單一 context 裝得下的工作不拆派
- **回收前 KB gate**：順序固定不可反過來——(a) 教訓寫進知識庫（`_pending/`，成熟落 `wiki/learned/`），(b) 用 `plan_runner.py complete --summary --evidence` 寫摘要並標記完成；摘要撰寫指引規定四項必寫（做了什麼／偏離 plan 之處／接受的副作用／延後待辦），上限 500 字元超過即拒絕不截斷
- **實證教訓**：派工必寫「禁止再委派」（轉派產生的孤兒 agent 會讓任務靜默蒸發）、視覺裁決不可用縮圖、稀缺配額 MCP 不下放 agent

</details>

### `/figma-verify` — Figma vs local 對齊與 ship gate

UI / 文案 PR mark ready-for-review、merge、production deploy 之前的最後一道把關。流程結尾用 Claude Code 內建的 `/goal` Haiku 評估者做視覺差異 gate。

<details>
<summary>Features</summary>

- **設計流程**：Figma MCP 抓規格 → Playwright MCP headed 抓 local → token + 文案逐項對齊表 → `/goal` Haiku visual gate
- **涵蓋範圍**：visual token / 文案 / icon / spacing / layout 改動的 PR
- **反模式警告**：不另起 `Agent(model="haiku")` subagent 做視覺比對；`/goal` 評估者已內建 Haiku，重複造輪子浪費 token
- **流程保障**：
  - Step 1-3：Figma MCP + Playwright MCP（或 headless fallback）抓設計規格與實機截圖
  - Step 4：列出 Figma → code 對應表，逐項對齊 token name / 字面值
  - Step 4.5：Haiku `/goal` 做純視覺對照（不依賴 token name 相符 — 可能有 font weight / spacing render 差）
  - Step 5：ship 前最後確認

**何時用：**

| 情境 | Skill |
|---|---|
| UI / 文案 PR ship 前確保與 Figma 對齊 | `/figma-verify` |
| 設計規格對齊確認且視覺差異檢測 | `/figma-verify` |
| Bug fix（z-index、布局壓蓋）但無文案/token 改動 | skip；PR 註記讓設計師看 |
| 設計系統明許「工程可自行調整 X 範圍」| skip |

</details>

### `/pr-evidence-comment` — headed 驗收 → 截圖 → PR comment 附圖

把一次 headed 驗收變成 PR 上 reviewer 打得開的證據。`.verification/` 不進版控，所以 **PR comment 的 `user-attachments` 是截圖唯一的持久化與共享管道**——上傳不是加分項，是流程成立的必要條件。

<details>
<summary>Features</summary>

- **Step 0 先分類**：移除類變更拍不出來（截圖只能顯示「看起來正常」，證不了「東西真的不在了」），改用量測（grep 殘留、bundle diff、目錄不存在）；混合型則截圖 + 量測都要
- **Step 1 先列清單再開瀏覽器**：`B*` 未登入態、`C*` 登入態，一個編號一個可判 PASS/FAIL 的斷言
- **Step 2 headed 驗收**：附 Radix Tabs 不觸發、無 role 巢狀 div、`.env.local` 帶引號三種已知卡點的解法；範圍外 error 如實記錄但不列 FAIL
- **Step 2.5 主對話目檢抽驗**：截圖會以使用者本人身分公開發文，發文前主模型必須實際 Read 幾張 PNG（每個編號段各一張 + 所有 FAIL/WARN），檢查拍對斷言、無 email/token 外流、編號對得上
- **Step 4 上傳（核心）**：預設用 `gh pr comment --attach`（gh 2.99.0 以上，需要 repo 寫入權限），不開瀏覽器；不能用時退回 stock Chrome + 獨立 `--user-data-dir` + CDP。Claude Code 雲端 session 兩條都不能用，改交回本機執行
- **Step 5 驗證落地**：`gh pr view --json comments` grep `user-attachments` 數量須等於檔案數，不用「沒有報錯」當成功

**何時用：**

| 情境 | Skill |
|---|---|
| PR 的 UI 變更要留下 reviewer 打得開的驗收證據 | `/pr-evidence-comment` |
| preview env 驗收結果要回貼 PR | `/pr-evidence-comment` |
| 想確認「有沒有照設計稿做」 | `/figma-verify`（比規格，不是比 PR 行為） |
| 純移除／重構、API 正確性 | skip；改用量測或測試輸出 |

</details>

### `/verify-change` — 依 profile 驗證變更

把「這個 repo 要驗哪些項目、最終 HEAD 有沒有跑過快檢」交給腳本（`scripts/verify_engine.py`）判定，不靠模型每次重新判讀。判定依據是你自己知識庫裡的 repo profile，agent-skills 本身不帶任何 repo 的驗證知識。

<details>
<summary>Features</summary>

- **做什麼**：`checks` 在最終 HEAD 跑 profile 宣告的快檢並寫快檢 receipt；`select` 依 diff 挑出該驗的 checklist 項目與命中原因；另有驗收 receipt、CI receipt、PR 註冊表（`pr register`）、漏接回寫候選（`candidate`）與空 profile 產生器（`init-profile`）
- **何時用**：開 PR 前要驗證變更；想知道快檢是否跑過最終 HEAD；`/pr`、`/pr-evidence-comment`、`/figma-verify` 偵測到 profile 時會串接進來
- **需要什麼**：`python3` 與 repo checkout 裡的 `scripts/`（只用 `npx skills` 安裝的快照沒有 `scripts/`）、已設定的知識來源（見「知識來源設定」）、知識來源 `verification/` 下對得上該 repo 的 profile
- **降級**：沒設定知識來源或沒有對應 profile，從 repo 自己的 CI 與 `package.json` 推出檢查清單並印一行說明，不報錯；腳本不存在就用同一套手動流程，加上 `/pr` 的 CI 收集檢查，回報註明「無 receipt，手動驗證」
- **強制力**：引擎、receipt 有效性判定是腳本，機械化；UI 驗收員的限制只是提示（見「Agents 目錄」）；三個 gate hook 預設關閉（見「驗證 gate hook」）

</details>

<details>
<summary>Quality Management</summary>

### 品質評估框架

每個 skill 用 5 維度評估（來自 [skills-ecosystem-eval](https://github.com/ashe-li/skills-ecosystem-eval) 研究）：

| 維度 | 說明 | 來源 |
|------|------|------|
| Specificity | 指令和範例的具體程度 | 結構分析 |
| Actionability | 載入後是否真的改善輸出 | 消融實驗 |
| Scope Fit | 描述是否精準觸發 | 描述品質 |
| Non-redundancy | 與其他 skills 的重疊度 | Jaccard 比對 |
| Coverage | 章節和內容的完整度 | 結構分析 |

### 研究發現

- **靜態品質 != 動態效用**（r = -0.04）：結構漂亮不代表有幫助
- **82% 的 skills 確實有幫助**：平均提升 44 百分點 pass rate
- **33% 是「沉默浪費」**：結構好但消融測試無效果

### Triage 結果（2026-03-15）

基於 616 ablation runs 的四層分流處理：

| 動作 | 數量 | 效果 |
|------|------|------|
| 退役 degraded (T1) | 5 learned | delta -0.13~-0.25，幫倒忙 |
| 退役 Q3 delta=0 (T2) | 5 learned | 無效 context token |
| 補 frontmatter (T3) | 7 learned | delta +0.50~+1.00 的高效用 skills |
| Q4 審查清單 | 10 learned | 待人工判斷 |

Learned skills：144 → 134（-6.9%）。所有操作可逆（`skills-triage.sh restore`）。

#### 歷史決策記錄：Agent 退化（2026-03）

消融實驗（616 runs）顯示以下 ECC agent 退化輸出品質：

| Agent | Delta | 說明 |
|-------|-------|------|
| `architect` | **-0.50** | 消融實驗中表現最差 |
| `build-error-resolver` | **-0.13** | 同為負向效果 |

決策與替代方案細節見 `research/architect-removal-decision.md` 與 [`rules/refactor/remove-architect-pipeline.md`](rules/refactor/remove-architect-pipeline.md)。當時的替代方案是改用 `general-purpose` subagent 隔離審查，取代這兩個 agent；退役標記記錄於 harness 端 `~/.claude/skills/retired/RETIRED_LOG.md`（documented-only）。

#### ECC 解耦（2026-07-04）

`/design`、`/assist`、`/update`、`/pr` 對 ECC agent 的 hard-runtime 依賴已全數移除，改用 Claude Code 內建 primitives：`planner`/`architect` → `Plan` agent、`code-reviewer`（審程式碼）→ `/code-review`、`code-reviewer`（審文件）→ `general-purpose` fresh 驗收 agent、`security-reviewer` → `/security-review`、`refactor-cleaner` → `/simplify`、`doc-updater` → `general-purpose`（明確 prompt + 主模型 `git diff` 驗證）。`security-guidance` 機制 A（見 [`rules/security-guidance/skill-integration.md`](rules/security-guidance/skill-integration.md)）同步改委派 `/security-review`。上述兩個退化 agent 因此也不再出現在任何路由中，此節僅作歷史記錄保留。

**動機：** 模型能力升級後，原本為補償能力落差而設計的過細指令與 manifest 儀式已成冗餘；同時移除 ECC plugin 依賴。全 repo 18 個 SKILL.md 總行數 4,338 → 2,976（-31%；其中 4 檔去 ECC 重寫、13 檔精簡、1 檔小幅修正）。

**來源 plan：** `plans/active/ecc-decoupling-and-model-adaptation.md`

### CI 品質閘門

PR 修改 `SKILL.md` 時自動觸發 structural eval（0 tokens）。
完整評估（含消融）可在本地執行 bridge：

```bash
python ~/Documents/skills-ecosystem-eval/src/learn_eval_bridge.py <skill>.md --mode full
```

</details>

---

## 開發：公開 repo 字樣守衛

本 repo 是公開的，不該出現特定公司、內部 repo／infra 名稱與內部票號。黑名單本身不進 repo，由使用者自行提供（Python `re` 語法、不分大小寫）；沒設定黑名單時所有檢查直接放行，fork 與一般使用者不受影響。

- **掃描腳本**：`scripts/check-banned-terms.sh`，模式 `--staged`（暫存區新增行）、`--range <base>..<head>`（範圍內新增行與 commit message）、`--all`（整個 tree）。黑名單來自環境變數 `BANNED_TERMS_REGEX`，沒有就讀 `${BANNED_TERMS_FILE:-$HOME/.config/agent-skills/banned-terms.regex}`。命中時只印 `path:line`（commit message 印 sha），不印命中內容。
- **本機 hook**：clone 後執行一次 `git config core.hooksPath .githooks` 啟用 `.githooks/pre-commit`（commit 前跑 `--staged`）。repo-local `core.hooksPath` 會蓋掉全域設定，所以 `pre-commit`、`pre-push` 都會先執行全域 `core.hooksPath` 目錄下的同名 hook（若存在且可執行；非 0 就直接中止，`pre-push` 的 stdin 原樣傳入），`pre-commit` 再跑字樣守衛；全域目錄指向本 repo 的 `.githooks` 時不重複執行。串接邏輯在 `.githooks/_chain-global.sh`。
- **CI**：`.github/workflows/banned-terms.yml` 讀 repo secret `BANNED_TERMS_REGEX`；secret 不存在（例如 fork PR）時跳過並留 notice。

---

## Agents 目錄

`agents/` 存放本 repo 自持的 agent 定義（`complexity-triage` / `doc-reviewer` / `doc-updater` / `tdd-guide`，以及兩個驗收員 `readonly-verifier`、`headed-verifier`），不依賴 everything-claude-code (ECC) plugin。索引、選用時機、呼叫慣例（含撞名禁令）與路徑解析請見權威文件 [`agents/README.md`](agents/README.md)，本節不重複。`planner`/`code-reviewer`（程式碼）/`security-reviewer`/`refactor-cleaner`/`learn-eval` 維持 v2.0.0 的內建 primitive 替代，不在 `agents/` 目錄重建。

兩個驗收員要把定義檔 symlink 進 `~/.claude/agents/` 註冊成真正的 subagent，工具白名單才會套用（做法見 [`agents/README.md`](agents/README.md)）。**強制力邊界**：白名單由 harness 強制，但只擋得掉 Write 與 Edit 兩個工具，Bash 仍能寫檔；定義檔內其餘限制（不執行 rm、憑證邊界、驗收基準取使用者原話等）都只是提示。這份定義換掉的是「每次派工重寫限制」，不是機械化防越權。

## Rules / 整合設定

非 skill、但隨此 repo 版本控管的設定來源：

| 路徑 | 說明 |
|------|------|
| [`rules/security-guidance/`](rules/security-guidance/README.md) | `security-guidance` plugin 的擴充檔（guidance + patterns）與省 token 設定記錄；symlink 到 `~/.claude/` 全域生效 |
| `rules/plan-management.md` | 每次都要守的紀律：symlink 進 `~/.claude/rules/common/` 常駐載入 |
| `rules/worktree-prompt.md` / `rules/debug-triage-order.md` | 情境型：不 symlink 常駐，改由 `scripts/hooks/` 的 `UserPromptSubmit` hook 命中情境才注入（見上方「情境型 rules 的觸發式安裝」）；`/design` Step 6 另引用 worktree-prompt 的跳過條件與路徑慣例 |
| [`rules/design-token-reuse-first.md`](rules/design-token-reuse-first.md) | 情境型：改 UI 樣式對應 Figma token 時先 grep 現成 utility／token 再手寫值；不 symlink 常駐，實作設計稿時按需讀 |
| [`rules/task-tracking-availability.md`](rules/task-tracking-availability.md) | `TodoWrite` / `TaskCreate` / `TaskGet` / `TaskUpdate` / `TaskList` 自 Claude Code v2.1.233 起在 Opus 4.8、Sonnet 5、Fable 5、Mythos 5 及更新模型上**預設不註冊**：官方立場、三條有效 opt-in 途徑、以及「SKILL.md frontmatter 的 `allowed-tools` 不構成 opt-in」這個實測結論；含本 repo 撰寫守則（主線不得依賴 Task 工具、不得拿 task 數當完成率分母）與可觀察的驗證指令 |
| [`rules/merge-by-human-preview-first.md`](rules/merge-by-human-preview-first.md) | 情境型：merge 進 prod 等價分支（例如會部署到 prod 的 `hotfix` 分支）一律由人執行，且每個 PR 先 preview／staging live 驗證；stacked PR 不可借用前一個 PR 的驗證。不 symlink 常駐 |
| [`rules/teammate-fleet.md`](rules/teammate-fleet.md) | Teammate 編隊委派：預計並行 ≥2 個背景 subagent 時先 HITL 詢問啟用（附「模型 × 複雜度量級」預估，`effort` 不是預設值時一併標出，不寫具體 token 數字），含量級判準、模型層級相對牌價、編隊守則與資源紀律——小模型只放錯了容易看出來的工作，相依鏈或單一 context 裝得下的工作不開編隊（HITL 做法比照 Task Tracking，但本身不依賴 Task 工具）。可攜版本，**不預設 symlink 常駐**（本機若已有 CLAUDE.md 觸發行＋playbook 詳版，再 symlink 會重複載入）；新環境接線：CLAUDE.md 加一行指到本檔，或 symlink 進 `~/.claude/rules/` |
| [`rules/refactor/remove-architect-pipeline.md`](rules/refactor/remove-architect-pipeline.md) | 禁用規則：不可使用已退化的 `architect` agent，`/design` 一律改用內建 `Plan` agent |

---

## 選什麼？

```
你現在要做什麼？
│
├─ 程式碼寫完了 ──────→ /pr
├─ Session 要收尾 ───→ /update（或 /update /pr）
├─ 準備開始新工作 ───→ /design <需求>
├─ 程式碼要簡化 ────→ /simplify
├─ 組合使用 ─────────→ /design → 實作 → /update /pr
├─ 依既有 plan 推進 ─→ /plan-run <plan.md>
├─ UI PR ship 前對 Figma → /figma-verify
├─ PR 驗收要留證據附圖 → /pr-evidence-comment
├─ 改共用元件／shared API 前 → /blast-radius
├─ 方向要第二意見 ───→ /ask-advisor
├─ 有事要使用者裁決／需求要先問清楚 → /ask
├─ 要做 Artifact 頁面 ─→ /artifact-style
├─ Plan 要收尾 ─────→ /plan-archive
├─ 需要 worktree ───→ /worktree create <name>
├─ Worktree 要清理 ─→ /worktree cleanup
├─ 有 Notion ticket ─→ /notion-plan <URL>
├─ 成果要回報進 Notion → /notion-report <URL> --to pm|design|ops|eng
└─ 技術決策需要深度查驗 → /evidence-check <做法>
```

<details>
<summary>各 skill 使用範例</summary>

### `/pr`

```
/pr                  # 自動偵測 open PR
/pr 1234             # 更新指定 PR
/update /pr          # 搭配 /update（推薦）
```

**適合：** 程式碼寫好、測試通過、準備交給 reviewer
**注意：** 有 UI 視覺面時，Step 5.5 會用 AskUserQuestion 問是否現在跑 `/pr-evidence-comment` 做截圖驗收

### `/update`

```
/update              # 更新文件和提取 patterns
/update /pr          # 知識沉澱 + PR 一條龍（自動去重）
/update /pr 7238     # 知識沉澱 + 更新指定 PR
```

**適合：** 完成開發後同步文件、提取 patterns
**不適合：** 開發中途、程式碼尚未穩定

### `/design`

```
/design 實作使用者認證系統，支援 OAuth 和 JWT
/design 將 monolith API 拆分為獨立模組
/design 在 README 加上 CI badge          # 低複雜度快速路徑
```

**適合：** 不確定怎麼實作、跨多檔案變更、需要架構審查
**不適合：** 已知道怎麼做的小修改

### `/notion-report`

```
/notion-report https://app.notion.com/p/workspace/abc123 --to pm
/notion-report <URL> --to pm,design         # 多對象，各自分區
/notion-report <URL> --to ops --mode comment
/notion-report <URL> --to eng --via browser # 強制走瀏覽器（沒有連接器與 API token 時自動）
/notion-report <URL> --to eng --dry-run     # 只出稿不寫入
```

**適合：** 工作做完了，要把結果回報給 PM／設計／營運／工程，且不想開瀏覽器

### `/notion-plan`

```
/notion-plan https://www.notion.com/workspace/TICKET-1234-abc123
/notion-plan https://app.notion.com/p/workspace/TICKET-1234-abc123
/notion-plan https://workspace.notion.site/public-page-abc123
```

**適合：** 需求在 Notion，想一鍵轉為實作計畫

</details>

---

<details>
<summary>Benchmark</summary>

Output quality evaluation using [Anthropic skill-creator](https://github.com/anthropics/skills/tree/main/skills/skill-creator).

### `/design` — Output Quality Eval (2026-03-04)

**Method:** 2 test cases (with-skill vs without-skill baseline), model: `opus`

| | With Skill | Baseline | Delta |
|---|:---:|:---:|:---:|
| **Pass Rate** | **100%** | 32.5% | **+67.5%** |
| **Avg Time** | 167s | 138s | +29s |
| **Avg Tokens** | 61,294 | 68,903 | -7,609 |

<details>
<summary>Eval details</summary>

#### Eval 1: Webhook Notification System (medium-high complexity)

| Assertion | With Skill | Baseline |
|-----------|:---:|:---:|
| plan.md 被建立 | PASS | PASS |
| 包含 `## Overview` | PASS | FAIL |
| 包含 `## ECC Resources` 表格 | PASS | FAIL |
| 包含 `## Implementation Steps` (分 Phase) | PASS | FAIL |
| 包含 `## Risks & Mitigations` | PASS | FAIL |
| 包含 `## Acceptance Criteria` | PASS | PASS |
| 包含品質保障步驟 (code-reviewer/security-reviewer) | PASS | FAIL |
| 狀態標記 PENDING APPROVAL | PASS | FAIL |

#### Eval 2: CI Badge (low complexity)

| Assertion | With Skill | Baseline |
|-----------|:---:|:---:|
| plan.md 被建立 | PASS | PASS |
| 包含 `## Overview` | PASS | FAIL |
| 包含 `## Implementation Steps` | PASS | FAIL |
| 正確跳過架構審查 (低複雜度快速路徑) | PASS | PASS |
| 狀態標記 PENDING APPROVAL | PASS | FAIL |

#### Key Findings

- **結構化格式** — Skill 嚴格遵循 plan 模板，baseline 自由格式
- **ECC 資源整合** — Skill 盤點 agents 並分配到步驟，baseline 不知有哪些 agent
- **複雜度路由** — Skill 正確識別低複雜度並跳過架構審查
- **產出精簡** — Skill 產出更短（256 vs 451 行）但涵蓋所有區塊
- **安全閘門** — Skill 強制 PENDING APPROVAL，baseline 無此控制

</details>

### Other Commands

| Command | Eval Status | Note |
|---------|:-----------:|------|
| `/pr` | Pending | 涉及 git push + GitHub API，需 mock |
| `/update` | Pending | nested agents (`general-purpose` 文件更新 + 審查 + inline pattern 提取) |
| `/notion-plan` | Pending | 依賴外部 Notion 頁面 |
| `/notion-report` | Pending | 寫入外部 Notion 頁面；連接器路徑需已連線的帳號，API 路徑需 mock，browser 路徑需登入 session |

</details>
