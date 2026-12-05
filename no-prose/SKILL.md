---
name: no-prose
description: 盤點常駐 prompt（CLAUDE.md、rules、playbooks、SKILL.md）的散文，可強制的規則先改成程式，剩下的用盲測刪減（全文／僅領域／最小三條件）證明值得留才留，產出刪減提案與實驗證據。僅限手動 /no-prose。
disable-model-invocation: true
allowed-tools: Bash, Read, Grep, Glob, Write, Agent, AskUserQuestion
redundancy-peers: [encode-lessons]
---

# no-prose — 常駐 prompt 的散文審計與盲測刪減

審計 scope 內給 agent 看的非結構化文字，能機械強制的改成程式，剩下的只留在盲測中證明有價值的散文。

預設 scope（呼叫者可指定覆寫）：

- `~/.claude/CLAUDE.md`
- `~/.claude/rules/` 下常駐載入的規則檔
- `~/.claude/playbooks/*.md`
- `~/Documents/agent-skills/` 的 `*/SKILL.md`

## Step 1: 盤點與分類

列出 scope 內每個檔，記錄 byte 數與總量（改前改後都記）。對每一條宣稱（不是整檔）分三類：重述程式或型別、可機械強制、不可化約的判斷。

## Step 2: 先強制，再刪死文字

任何刪減實驗之前，先套用 `encode-lessons` skill。

1. 刪掉重述程式、script、設定，或既有 linter／hook 已強制的宣稱。
2. 把可機械強制的宣稱轉成 hook、lint、測試（錯誤訊息要寫出修法）。每個新 check 先在真實違規上證明會失敗，才可刪對應散文；不得留著與 check 重複的散文。
3. 不得僅憑「想像中的程式草稿」刪除運維、runtime 或安全規則。在真正的強制程式存在且驗證通過之前，運維、風險與政策類護欄一律保留。
4. 常駐檔（CLAUDE.md、rules）縮到 check 抓不到的精簡倖存者；只在特定任務才需要的判斷搬到按需載入的 skill 或 playbook，不要塞回常駐檔。

若 Step 2 後已無散文，或只是單一短檔且倖存者都是不可編碼的運維／政策護欄，到此為止，簡短回報，不要硬做 ablation 與 byte 統計。

## Step 3: 盲測刪減實驗（僅對仍需證明價值的散文）

1. 挑 1 至 2 個真實任務，各有客觀 rubric 與自動化探針測試。
2. **事先登記刪減規則**，在跑任何一組之前寫下。例：較大文字集除非中位數比較小集高至少 2 分且無探針退步，否則刪。
3. 每個條件各跑 3 次，用 fresh-context 的 Agent（隔離 worktree，各條件只差被測文字）：
   - 條件 A：全文（現有完整指引與 skills）
   - 條件 B：僅領域指引
   - 條件 C：最小根指引，零 skills、零額外文件
4. 稽核每次執行的 transcript：實際打開過哪些檔（與只是躺在 system prompt 的區分），並標記跨條件讀取 git 歷史、兄弟 branch 或其他 run 的洩漏。
5. 評分只看去除 branch 名、commit SHA、agent 備註後的 diff 與產物。自動探針加獨立評分者，成對比較時交錯順序。

**跨廠商評分（降級說明）**：Claude Code 沒有 Cursor 的多模型選擇。改用 Agent tool 的 `model` 參數派不同 model（haiku、sonnet、opus）當評分者；若 `codex` plugin 可用，加一路 codex 評分。這仍同屬 Anthropic 或僅多一路，獨立性低於原文的跨廠商評分，報告中必須註明此限制，結論信心相應下調。

## Step 4: 報告與刪減提案

1. 三條件記分卡：中位數、重複間離散度、探針通過率、前後 byte 數。
2. 列出從未被打開的文件與 skill、發現的洩漏或盲測缺陷、額外文字有幫助或有害的案例。
3. 依事先登記的規則列出該刪的項目。不得為「保留」編理由。
4. 實驗中重複出現的失敗模式，轉成 check 提案（走 `encode-lessons`），不要補新散文。

產出為刪減提案加實驗證據，存 `.verification/YYYY-MM-DD/`，不刪。**實際刪除或修改 `~/.claude/` 下任何檔，須先備份到 `~/.claude/backups/YYYY-MM-DD[-slug]/`、列 diff、用 AskUserQuestion 取得使用者核准**（依 `40-maintenance-protocol.md`）；agent-skills repo 內的 SKILL.md 走一般 PR 流程。本 skill 自己不動手刪。

來源：移植自 https://github.com/cursor/plugins pstack/skills/no-prose（a19705b，2026-12-05），已改寫。
