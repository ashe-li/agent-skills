# agents/ — 自持 Agent 定義目錄（不是 skill）

> **本目錄不是 skill。** 它沒有 `SKILL.md`、不會被註冊成 `/agents`、不會出現在指令清單裡，也不能被直接呼叫。這裡只是一份給 `design`、`update` 等 skill 引用的定義檔索引。

本目錄存放本 repo 自持的 agent 定義（一 agent 一檔，ECC 式架構：frontmatter `name`/`description`/`tools`/`model` + 輸入防禦基線 / 職責 / 流程 / 輸出格式 / 判準或檢查清單 / 紅旗）。不依賴 everything-claude-code (ECC) plugin，供 `design/SKILL.md`、`update/SKILL.md` 等呼叫方在啟動 `general-purpose` subagent 時引用其定義。本文件是這份索引與呼叫慣例的唯一權威版本，其他文件（README、design/SKILL.md、update/SKILL.md）一律只留一句指標過來，不重複內容。

## Step 1 — Problem：選定義檔

呼叫方在派 subagent 前，先依任務類型從下表選出對應定義檔：

| 定義檔 | 用途 | 何時用 | 被誰引用 |
|--------|------|--------|---------|
| `complexity-triage.md` | 任務複雜度分診（low/medium/multi-session） | 進入完整規劃儀式前，先粗估影響面決定走快速路徑或完整流程 | `/design` Step 2a |
| `doc-reviewer.md` | 計畫／文件審查，逐項 PASS/FAIL 找碴 | Plan agent 產出計畫後、或文件更新完成後，需要隔離 context 找碴而非背書 | `/design` Step 4a、`/update` Step 2 |
| `doc-updater.md` | 文件同步（README/docs/CODEMAPS），輸出變更 Manifest | 程式碼變更後需同步文件，且需要主模型事後逐條驗證 | `/update` Step 1 |
| `tdd-guide.md` | TDD 紅－綠－重構引導，80% 覆蓋率門檻 | 新功能或修 bug 前缺測試覆蓋，需要先寫失敗測試再實作 | `/design` Step 1 資源盤點列出、Step 3 計畫步驟視需要引用 |
| `readonly-verifier.md` | 唯讀驗收員，fresh-context 事實查核、PR／部署驗收 | 需要「驗證不自驗」的第二雙眼睛；派工 prompt 需指定證據目錄與引用使用者原話 | `/rca` 硬規則 1 與 Step 3 |
| `Explore.md` | 唯讀搜尋定位，覆寫內建 Explore，預設 Haiku；工具只有 Read／Grep／Glob | 找檔、找符號、找設定，應要求說明呼叫路徑；範圍模糊或跨多命名慣例時呼叫帶 `model: "sonnet"` 升級；要查 git 歷史改派有 Bash 的 agent | `/dispatch-loop` 型態微調「搜尋定位」 |
| `log-reader.md` | 讀測試輸出與 log，逐筆回報失敗，Haiku | 跑完測試或拿到 CI／執行 log 後，只需要失敗清單、不需要根因判斷 | `/dispatch-loop` 角色分工 Haiku 列 |
| `advisor.md` | 唯讀顧問，讀整段對話逐字稿後判斷方向；工具只有 Read／Grep／Glob，預設 Fable，要註冊後白名單才生效 | 動手前、卡關、換做法、宣告完成前；不做逐項驗收 | `/ask-advisor` Step 2 |
| `headed-verifier.md` | Headed 驗收員，真實瀏覽器（CLI）視覺與行為驗收，非 GET 請求逐筆記錄 | UI 或行為變更需要 headed 驗收；派工 prompt 需引用使用者原話並明文授權（或不授權）寫入型驗收 | `/pr-evidence-comment` Step 1、`/verify-change` Step 4 |

選錯定義檔的常見徵兆：把「審查」誤派成「更新」（doc-reviewer 只讀不寫，doc-updater 才會 Edit 檔案）、把「分診」誤派成「審查」（complexity-triage 只做影響面粗估，不做逐項 PASS/FAIL）。

## Step 2 — Solution：呼叫慣例

一律經 `general-purpose` + 明確 prompt 引用定義檔內容執行，不直呼定義檔的 `name` 當 `subagent_type`：

```
Agent(subagent_type="general-purpose", model="sonnet")  # model 取自定義檔 frontmatter（doc-reviewer/doc-updater/tdd-guide=sonnet、complexity-triage／log-reader=haiku）
```

prompt 需包含：「依 agents/<name>.md 的定義與檢查清單執行 <任務>」+ 呼叫方傳入的 context。例如審查計畫時：「依 agents/doc-reviewer.md 的定義與檢查清單執行審查」+ Step 3 產出的完整計畫內容。

**撞名禁令：禁止 `Agent(subagent_type="tdd-guide")`、`Agent(subagent_type="doc-updater")` 這類直呼。** 環境中存在同名的 ECC 遺留 agent type（`tdd-guide`、`doc-updater` 皆為 ECC plugin 曾註冊過的 agent 名稱），直呼會靜默載入舊的 ECC 定義而非本目錄的定義，且不會有任何錯誤或警告提示——這是本目錄從 ECC 解耦後最容易被繞過的一點，呼叫方必須明確走 `general-purpose` + 定義引用，不可貪圖簡潔改用 `subagent_type=<name>`。

## `haiku` alias 指到哪個模型

定義檔 frontmatter 寫的是 alias，不是版本。依 [Anthropic 2026-11-09 文章](https://claude.dev/blog/which-claude-model-should-you-build-with/)：走 Anthropic API 時 `haiku` 解析為 Haiku 5.5（需 Claude Code v2.1.293 以上）；走 Amazon Bedrock、Google Cloud、Microsoft Foundry、Claude Platform on AWS 時仍是 Haiku 4.5。要固定版本用環境變數 `ANTHROPIC_DEFAULT_HAIKU_MODEL`。例外：主對話本身就跑 Haiku 系列時，帶 `haiku` alias 的 subagent 會跟主對話用同一個模型，不看 alias 指到的版本，`ANTHROPIC_DEFAULT_HAIKU_MODEL` 也擋不住這個例外。subagent 一定要用特定版本時，在定義檔 frontmatter 的 `model` 填完整模型 ID（例如 `claude-haiku-5-5`）；[官方文件](https://code.claude.com/docs/en/sub-agents)的例外條文只針對 alias，完整 ID 不在其列。Agent tool 呼叫時的 `model` 參數只收 alias，不能傳完整 ID，所以要用 ID 固定版本只能寫在定義檔。Haiku 5.5 的 prompt 超過 100K token 後單價變 5 倍。

## 例外：權限型 agent 與強制力邊界

`readonly-verifier.md`、`headed-verifier.md` 這類靠工具白名單限縮權限的定義，不適用上面「一律經 `general-purpose`」的慣例：

- **必須註冊成真正的 subagent，白名單才生效。** 把定義檔 symlink 進 `~/.claude/agents/`（例如 `ln -sfn <你的 checkout>/agents/readonly-verifier.md ~/.claude/agents/readonly-verifier.md`），再以 `subagent_type="readonly-verifier"`（或 `"headed-verifier"`）派工。
- **未註冊時降級**：走 `general-purpose` 加定義引用，此時 frontmatter 的 `tools` 不會被套用，回報第一行必須標明「白名單未生效」。
- **強制力邊界**：工具白名單由 harness 強制，但只擋得掉 Write 與 Edit 兩個工具；Bash 仍能寫檔。定義檔內其餘限制（不執行任何 rm、憑證邊界、驗收基準取使用者原話、多輪上限；headed-verifier 另有寫入攔截、非 GET 紀錄、寫入型驗收授權）全是提示，不是機械強制。集中成一份定義換掉的是「每次派工重寫限制」，不是「不會越權」，不要把它描述成機械化防越權。
- 撞名禁令仍適用於其他定義檔；`readonly-verifier`、`headed-verifier` 的註冊是刻意為之，不算直呼舊 ECC 定義。

### `Explore.md`、`log-reader.md`：註冊後才省得到錢

這兩份的用處是讓 frontmatter 的 `model: haiku` 生效，所以同樣要 symlink 進 `~/.claude/agents/` 註冊，再以 `subagent_type="Explore"`、`subagent_type="log-reader"` 派工。

- **`Explore.md` 會覆寫內建 Explore。** 依 [官方文件](https://code.claude.com/docs/en/sub-agents)，user 層同名定義優先於內建版本並保留自己的 `model`。內建 Explore 不帶 `model` 時跟著主對話的模型走；註冊後，沒帶 `model` 的 Explore 派工一律落在 Haiku。
- **先確認沒有優先序更高的同名定義**：專案層 `.claude/agents/` 的同名定義優先於 user 層 `~/.claude/agents/`（優先序見[官方文件](https://code.claude.com/docs/en/sub-agents)）。專案若已有自己的 `Explore`，user 層這份不會被載入，沒帶 `model` 的派工就照那份的設定。
- **升級不必改定義**：Agent tool 呼叫時帶的 `model` 參數優先於 frontmatter，範圍模糊時帶 `model: "sonnet"` 即可。
- **例外：強制單一模型**：設了 `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1` 時，所有 subagent 都跑 `CLAUDE_CODE_SUBAGENT_MODEL` 指定的模型，frontmatter 與呼叫時的 `model` 都不生效，這兩份的 Haiku 預設和上面的升級方式都不成立。
- **未註冊時**：照舊走內建 Explore 或 `general-purpose`，並在呼叫時明帶 `model: "haiku"`。這樣只換到同一個模型，不會載入定義檔的指示；需要定義檔的行為（例如 log-reader 只回報失敗清單、不診斷）時，prompt 要附上定義內容或引用路徑，做法同上方 Step 2。
- **強制力**：`Explore.md` 沒有 Bash，唯讀由 harness 強制（註冊後才生效）。`log-reader.md` 要跑測試，必須有 Bash，所以和 verifier 一樣只擋得掉 Write 與 Edit，「不改檔」是提示。
- **`tools` 裡的 `Bash(<樣式>)` 不會限制指令**：2026-11-30 實測，subagent 定義寫 `tools: Read, Grep, Glob, Bash(git log:*), Bash(ls:*)`，派工後 `touch` 照樣建檔成功。要讓 agent 真正唯讀，只能把 Bash 整個拿掉。

## Step 3 — When to Use：驗收

subagent 回報完成後，呼叫方（主模型）對照定義檔的「輸出格式」章節逐項核對回報是否符合契約（例：doc-reviewer 的回報是否為逐項 PASS/FAIL 表格，而非摘要式印象分）。

- **doc-updater 額外要求**：回報的「變更 Manifest」不可直接採信，主模型必須親眼 `git diff` 逐條比對其宣稱的每一項變更——這類 agent 有編造修改記錄的前科，見 `agents/doc-updater.md` 的紅旗章節
- **doc-reviewer / complexity-triage**：回報本身即為審查/分診結果，主模型的驗收工作是核對「是否逐項給了 PASS/FAIL 或固定 JSON 格式」，而非重新審查一次

## Context — 路徑解析

呼叫方引用 `agents/*.md` 時，實際路徑依執行環境而異：

```
repo checkout：                 agents/<name>.md
symlink 進 ~/.claude/skills：    ~/.claude/skills/agents/<name>.md
```

**本目錄不再經 `npx skills` 派送。** 它不是 skill 之後，skills CLI 不會再把 `agents/` 同步進 `~/.agents/skills/`；既有安裝殘留的舊快照可能還在原地，但不會再更新，不要拿它當權威版本。要在 repo checkout 之外使用，把 checkout 的 `agents/` symlink 過去即可：

```bash
ln -sfn <你的 checkout>/agents ~/.claude/skills/agents
```

（與 README「安裝後確認載入的版本與 repo 一致」段落給的 symlink 做法同一套；代價也一樣——`npx skills update` 管不到它，主 repo 切分支會連帶換掉生效中的版本。）

找不到對應檔案時視為「`agents/` 目錄不存在（安裝不完整）」：從 https://github.com/ashe-li/agent-skills 的 `agents/<name>.md` 取得；`/design` Step 4a 等呼叫方文件內的 fallback 一律指回這一段，不各自重複。
