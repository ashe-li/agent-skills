---
name: encode-lessons
description: 找出使用者一再糾正 agent 的重複錯誤，優先用架構、型別、lint、hook、測試讓它無法再發生，文件放最後；每個新 check 都要在真實過去錯誤上證明會失敗。只產出提案與可驗證的 check，不自行安裝 hook。僅限手動 /encode-lessons。
disable-model-invocation: true
allowed-tools: Bash, Read, Grep, Glob, Write, Agent, AskUserQuestion
redundancy-peers: [no-prose]
---

# encode-lessons — 把重複的糾正升級成機制

使用者一再糾正 agent 同樣的錯。目標：改 repo 或環境，讓下一個 agent 做不出這個錯。同一句話寫第二次，就是該升級成機制的訊號；機制能解的，只用機制，文字只是症狀。

預設每個 contributor 都是 agent：只看自己打開的檔、照最近的範例抄、走編譯得過的最短路徑。要讓「單一檔案看起來對」的改動在整個 repo 也是對的。

## 輸入來源

- KB 行為規則：`$KB_HOME/wiki/rules/`（`KB_HOME` 解析見 `docs/knowledge-source-contract.md`）（`INDEX.md` 是目錄）。每則規則的 Why 常記載「被糾正幾次」。
- Session 紀錄：`$KB_HOME/raw/sessions/`，搜「不要」「又」「說過」「為什麼又」等重複糾正的字句。
- 以上兩個 KB 來源存在才讀：`KB_HOME` 未設定或目錄不存在就略過，改以下面的 hooks 與目標 repo 紀錄為主，並在回報註明「未讀 KB」。
- 既有 guard hooks：`~/.claude/hooks/*.py`。`memory-kb-routing-guard.py`、`kubectl-explicit-context-guard.py` 就是「規則升級成機制」的既有範例，新 check 照它們的寫法與輸入輸出慣例。
- 目標 repo 的 recent commits、revert、review comment、解釋 workaround 的註解。

## Step 1: 找錯誤類別

把上面來源的糾正分群。同一類發生兩次才算一類。每類記錄至少兩筆證據（檔案路徑或 commit／session 檔名）。起手式：

```bash
# 規則檔裡記載被糾正過的條目
[ -n "$KB_HOME" ] && [ -d "$KB_HOME/wiki/rules" ] && \
  grep -nE "糾正|喊停|又|再次" "$KB_HOME/wiki/rules/"*.md | head -50
# session 紀錄裡重複出現的糾正字句（依修改時間，最近 60 份）
[ -n "$KB_HOME" ] && [ -d "$KB_HOME/raw/sessions" ] && \
  ls -t "$KB_HOME/raw/sessions/"*/*.md | head -60 | xargs grep -nE "不要|說過|為什麼又" | head -80
```

## Step 2: 逐類決定修法層級

由高到低選第一個可行的：

1. **架構**：每份狀態一個 owner、每件事一種受支援做法；藏起內部實作讓錯的 import 直接失敗；手動同步的清單改成單一來源；刪掉 agent 會照抄的舊路徑與死碼。
2. **型別**：讓壞狀態寫不出來。
3. **lint／CI check**：型別擋不住時加。錯誤訊息必須寫出修法（該改用哪個檔、型別或函式）。若壞 pattern 已很普遍，只在「新增更多」時失敗。
4. **hook**：行為發生在 agent 工具呼叫層（Bash 指令、檔案寫入、WebFetch）而非 repo 程式碼時，用 PreToolUse hook，拒絕時的訊息同樣要寫出替代做法。
5. **測試**：修掉或刪掉「行為壞了仍會過」或「只改內部就失敗」的測試。
6. **文件／規則最後**：只留給必須靠判斷、無法機械檢查的事，並附失敗案例範例使其醒目。

## Step 3: 證明新 check 會擋下真實錯誤

每個新 check 必須在一個真實的過去錯誤上實跑並失敗（重現該次的輸入，貼出失敗輸出），再在修正後的輸入上通過。證據存 `.verification/YYYY-MM-DD/`。同一指令在本機與 CI 都能跑。例外寫在該行，附理由、到期日與人工核准。

## Step 4: 維護規則對照表

在 agent 指令檔維護「規則 → 由什麼強制」的表。使用者糾正時，修錯並補規則；若規則本來就在、卻沒有東西強制，那是 repeat，同一次改動就要升到最高可行層級。錯誤已不可能發生的規則就刪。

## 約束：本 skill 只提案，不安裝

使用者的 `~/.claude/playbooks/40-maintenance-protocol.md` 規定下列變更一律先問：

- 新增或修改 `~/.claude/settings.json` 的 hook
- 新增或修改 `~/.claude/rules/` 下常駐載入的規則檔
- 新增或修改任何 CLAUDE.md

做法：先備份到 `~/.claude/backups/YYYY-MM-DD[-slug]/`，產出完整 diff，用 AskUserQuestion 讓使用者核准，核准後才寫入。未核准前，hook 腳本與 lint 只能放在 scratchpad 或 `.verification/` 內驗證，不得放進生效路徑。repo 內（非 `~/.claude/`）的 lint、型別、測試改動，照該 repo 一般流程，一類一個 commit，但仍不自行 push。

## 回報

每個錯誤類別一段：證據（至少兩筆）、選的層級、為什麼更高層級不可行、check 在哪個真實過去錯誤上失敗的輸出路徑、待使用者核准的 diff。結論先出（最多 5 行），使用者說「展開」才給細節。

來源：移植自 https://github.com/cursor/plugins pstack/skills/correct 與 principle-encode-lessons-in-structure（a19705b，2026-12-05），已改寫。
