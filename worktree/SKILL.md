---
name: worktree
description: Git worktree 生命週期管理 — 建立、列出狀態（含 PR 進度）、清理已 merge 的 worktree。cleanup（含 clean／clear／清理／清除）預設跨 repo 全機盤點，加 --here 才只清當前 repo
allowed-tools: Bash, AskUserQuestion
argument-hint: "[status|create <name>|cleanup [--here]|prune]"
---

# /worktree — Git Worktree 生命週期管理

管理 worktree 的建立、狀態查詢、清理。統一存放位置為 `~/Documents/<repo>-<name>`。

## 子指令解析

從 `$ARGUMENTS` 的第一個詞判斷子指令（英文不分大小寫）：

| 輸入 | 子指令 |
|------|--------|
| （空）或 `status` | status |
| `create <name>` | create |
| `cleanup`、`clean`、`clear`、`清理`、`清除` | cleanup（預設跨 repo；`--here` 只清當前 repo） |
| `prune` | prune |

**不在表裡的輸入，不准自己猜意圖。** 一律當成 status 執行，並在輸出最前面加一行：

```
無法辨識子指令「<輸入>」，已改走 status。可用子指令：status、create <name>、cleanup [--here]（別名 clean／clear／清理／清除）、prune
```

使用者說「清 worktree」「clear worktree」幾乎都是指**全機**，不是當前 repo；別名都導向 cleanup 的跨 repo 流程。

---

## 共用：偵測 Repo 資訊

所有子指令開始前，先取得 repo 資訊：

```bash
REPO_ROOT=$(git rev-parse --show-toplevel)
REPO_NAME=$(basename "$REPO_ROOT")
```

若不在 git repo 中，提示使用者切換到 git repo 目錄。

---

## status（預設）

列出所有 worktree 及其狀態。

**步驟：**

1. `git worktree list --porcelain` 取得所有 worktree
2. 排除 main worktree（即 `REPO_ROOT` 本身）
3. 對每個 worktree：
   - 取得路徑和分支名稱
   - `gh pr list --head <branch> --state all --json number,state,mergedAt --limit 1` 查 PR 狀態
   - `du -sh <path>` 取得磁碟用量
   - 判斷路徑類型：
     - `~/Documents/<repo>-*` → 標準路徑（無標記）
     - `.claude/worktrees/` → `[legacy]`
     - `/tmp/` 或 `/private/tmp/` → `[non-standard]`
     - 其他 → `[non-standard]`

4. **一致性檢查**（manifest vs. 實際目錄的 set difference）：
   - 對每個 `git worktree list` 回傳的路徑，執行 `test -d <path>` 確認目錄實際存在
   - 若路徑在 git 清單中但目錄不存在 → 標記 `[orphan]`，並在輸出最後顯示警告：
     ```
     警告：偵測到 N 個孤立 worktree metadata（目錄已不存在但 git 仍有紀錄）
     執行 `/worktree prune` 清理孤立 metadata。
     ```

**輸出格式：**

```
Repo: <repo-name>  |  Base: <current-branch>  |  N worktrees (+ main)

Path                                    Branch                          PR      State    Disk
─────────────────────────────────────────────────────────────────────────────────────────────
~/Documents/<repo>-<name>               worktree-<name>                 —       no PR    196M
~/Documents/<repo>-<name2>              feat/<name2>                    #1234   MERGED   1.8G
.claude/worktrees/<name3>               worktree-<name3>                #5678   OPEN     800M  [legacy]

Tip: 有 MERGED/CLOSED 的 PR → `/worktree cleanup`（全機）或 `/worktree cleanup --here`（只清當前 repo）
```

> Tip 行只在有可清理 worktree 時顯示。

---

## create <name>

建立新 worktree。

**步驟：**

1. 從 `$ARGUMENTS` 解析 name（`create` 後的部分）
2. 計算路徑：`~/Documents/<repo>-<name>`
3. 計算分支名：`worktree-<name>`
4. 檢查路徑是否已存在（`test -d`）→ 已存在則提示並中止
5. 檢查分支是否已存在（`git branch --list`）→ 已存在則提示並中止
6. 使用 AskUserQuestion 詢問 base branch：

   > 從哪個分支建立 worktree？
   >
   > 1. **<current-branch>**（目前分支）
   > 2. **master**
   > 3. **其他**（請指定）

7. 建立 worktree：
   ```bash
   git worktree add -b worktree-<name> ~/Documents/<repo>-<name> <base-branch>
   ```
8. 輸出結果：
   ```
   Worktree 已建立：
   - 路徑：~/Documents/<repo>-<name>
   - 分支：worktree-<name>
   - Base：<base-branch>

   開新 Claude Code session 在該目錄開發：
   cd ~/Documents/<repo>-<name> && claude
   ```

---

## cleanup

自動偵測並清理已 merge/closed PR 的 worktree。**預設跨 repo（全機）**；`cleanup --here` 才只清當前 repo。

背景：曾有一次「clear worktree」只清了當前 repo 的 1 個，全機其實有 93 個、其中 25 個可清。

### 預設：跨 repo（呼叫腳本）

腳本是 `~/Documents/agent-skills/scripts/worktree-cleanup.sh`（在 agent-skills repo 根目錄，不在本 skill 目錄下）。**先讀它的檔頭註解**，了解旗標與硬規則：dry-run 預設；`--fetch --apply` 才動作；`--only <path>`（可重複）限定 apply 只動核准過的路徑；`--du` 加算磁碟用量；`--kill-blockers` 連佔用行程一起清；`--evidence-dir <絕對路徑>` 先備份 `.verification/` 並比對一致才移除（不帶時，有證據檔的 worktree 標 `skip-evidence` 並保留；只備份最上層；其他位置的 `.verification`、含 symlink 的證據一律保留、要手動處理；`node_modules`、`.next`、`.venv` 裡面不查）；`--root` 覆寫找主 repo 的根目錄。腳本除了 PR 狀態與工作區乾淨，還驗「有無未推送 commit」與「有無行程以該 worktree 為 cwd」，並且**永遠不刪 branch**。不需要先 cd 到任何 repo。

檢查失敗或看不到時一律保留，沒有旗標可以略過，原因印在該列下方：

| 動作 | 為什麼保留 | 怎麼處理 |
|------|-----------|----------|
| `skip-fetch` | 該 repo fetch 失敗，origin ref 是舊的 | 修好網路或認證再跑；其他 repo 不受影響 |
| `skip-lsof` | lsof 失敗或輸出不完整，不知道有沒有行程佔用（`--kill-blockers` 也不放行） | 先讓 `lsof -d cwd` 能正常執行 |
| `skip-nested` | 裡面有另一個 worktree 或獨立 repo（含 bare repo），會一起被刪；`node_modules`、`.next`、`.venv` 裡的獨立 repo 不查 | 先處理內層 |
| `skip-hidden` | 有檔案標了 assume-unchanged／skip-worktree，git status 看不到修改 | 用 `git update-index --no-assume-unchanged`／`--no-skip-worktree` 取消後看 diff |
| `skip-ignored` | 有看起來是使用者資料的忽略檔，例如 `.env.local` | 請使用者看過清單，搬走或確認不要後再處理 |

忽略檔只有兩種不擋清理：名稱在腳本 `is_rebuildable` 名單內（`node_modules`、`.next`、`dist`、`__pycache__` 等可重建的），或主 checkout 同一路徑有內容相同的檔案。其餘都當成使用者資料。可重建目錄裡若有 `.env*`、`*.pem`、`*.key`、`*.local` 這類名稱的檔案，或這類名稱的目錄裡有檔案（例如 `build/prod.local/token`），也會保留；名單是腳本的 `USER_DATA_NAMES`，`.env.example` 等範本不算。`node_modules`、`.next`、`.venv` 等工具目錄（`TOOL_DIRS`，含 `dist/node_modules` 這種巢狀的）只看直接放在最上層的檔案。

只認名稱，所以 `dist/`、`build/`、`coverage/` 裡名字看不出來的檔案（例如 `coverage/筆記.md`）仍會一起刪掉。腳本輸出不會列出這些目錄，所以請使用者核准前固定提醒這一點。行程佔用也只在開頭掃一次，之後才啟動的不會發現。

**步驟：**

1. **dry-run**：`bash ~/Documents/agent-skills/scripts/worktree-cleanup.sh`（不加 `--apply`；要磁碟用量再加 `--du`）。腳本若以 exit 3 中止（PR 查詢整排失敗），先修 gh 認證再跑，不要把壞掉的清單交給使用者。
2. **整理成表格**給使用者看，欄位：

   | 動作 | PR 狀態 | 路徑 | branch | 未推送 | 標記 | PR | 最後 commit | 備註 |
   |------|---------|------|--------|--------|------|----|-------------|------|

   「標記」對應腳本的 `dirty`／`blocked`／`evidence=N`／`squash-fp`／`remote=N`；`skip-*` 與 `keep` 在備註寫原因。先講總數（例如「共 93 個，判定可移除 25」），表格以 `remove` 列為主，保留的依 repo 分群摘要即可，不必逐列貼。
3. **AskUserQuestion 確認**要清哪些（全部 remove、依 repo 挑、或取消）。使用者核准的路徑集合就是「核准清單」。
4. **apply**：`bash ~/Documents/agent-skills/scripts/worktree-cleanup.sh --fetch --apply --only <路徑1> --only <路徑2> ...`，每個核准路徑一個 `--only`（完整字串，不用萬用字元）。需要時才加 `--kill-blockers`（先告知使用者有哪些行程會被 kill）。
5. **對帳**：把 apply 實際輸出的 `[OK]` 清單與核准清單逐條比對，報告「核准 N、實際移除 M」。
   - 帶 `--only` 時，apply 重新判定出、但不在核准清單的路徑會被略過並印出「略過（…不在 --only 核准清單內）」，把這些列給使用者，它們是 dry-run 之後才變成可清的（例如剛 merge 的 PR），留給下一輪。
   - 若沒帶 `--only`（舊版腳本或手動呼叫），apply 會重新判定，可能多刪 dry-run 之後才 merge 的 worktree（曾多刪 1 個 PR 8592）。多出來的項目一定要明確告訴使用者。
   - 核准清單內但沒被移除的（`[失敗]`、警告「這次不是 remove」），逐條說明原因。
   - branch 一律保留；誤刪時 branch ref 是唯一的救命索。

   背景：KB `worktree-cleanup-apply-rejudges-so-diff-against-approved-dryrun-set`。

### 沒有 remote 的 repo（狀態 `local`）

repo 沒有 remote 時，PR 查不到、未推送數算不出來（`?`），腳本標 `local` 並**一律保留**。這類 worktree 不代表不能清，改對照本地 base 判定（唯讀指令）：

1. 找本地 base：`git -C <主repo> symbolic-ref --short HEAD`
2. `git rev-list --count <base>..<branch>`：0 代表 tip 已在 base 上。
3. 大於 0 時 `git cherry <base> <branch>`：每行都是 `-` 代表 patch 已以 squash 或 cherry-pick 進 base。
4. 堆疊式 branch（s0 → s1 → …）的下層：用 `git branch --contains <sha>` 看 tip 是否被另一條本地 branch 包含，是的話移除下層 worktree 也不會遺失 commit。

**為什麼可以放心移除**：`git worktree remove` 不刪 branch，只要 branch ref 還在，commit 就還在。乾淨的 branch worktree 移除不會遺失任何 commit。真正會遺失的只有兩種：沒 commit 的修改（dirty），以及 detached HEAD 上沒被任何 branch 包含的 commit（要先確認 `git branch --contains HEAD` 有結果，或 `git cherry` 判定已在 base 上）。dirty 的內容要看實際 diff，不要只看行數；worktree 裡有 `??` 未追蹤檔時，「branch 已 merge」不代表成果都 commit 了，先看那些檔案是什麼。

`local` 的 worktree 由主模型照上面步驟判定後，把判定結果併入同一張表讓使用者核准，再用 `git worktree remove <path>`（逐一、具體路徑）處理；腳本本身不會移除它們。背景：KB `worktree-cleanup-no-remote-repo-judge-by-local-base-and-branch-ref-safety`。

### `cleanup --here`：只清當前 repo（互動式）

**步驟：**

1. `git worktree list --porcelain` 列出所有非 main worktree
2. 對每個 worktree 判斷是否符合清理條件：
   - 先執行 `gh pr list --head <branch> --state all --json number,state,mergedAt --limit 1` 查詢 PR 狀態
   - 若 `gh` 指令失敗（非零 exit code）或回傳空結果 → PR 狀態標記為 `[unknown]`，**不靜默跳過**，仍列入清理候選並在表格中顯示 `[unknown]`（依據：ITIL CMDB Reconciliation — 查詢失敗需明確標記，不得隱式忽略）
   - PR 狀態為 MERGED 或 CLOSED → 符合清理條件
   - PR 狀態為 `[unknown]` → 列入清理候選，表格標記 `[unknown]`，讓使用者自行判斷
   - 或無 PR 且分支已 merged into base（`git branch --merged <base> | grep <branch>`）
3. 對符合條件的 worktree，檢查髒目錄：
   - `git -C <path> status --porcelain` 若有輸出 → 標記 `[dirty]` 並警告
4. 若無可清理的 worktree → 提示「沒有需要清理的 worktree」並結束
5. 顯示清理清單，使用 AskUserQuestion 確認：

   > 以下 worktree 符合清理條件：
   >
   > | Path | Branch | PR | State | Disk | Note |
   > |------|--------|----|-------|------|------|
   > | ~/Documents/<repo>-<name> | worktree-<name> | #1234 | MERGED | 800M | |
   > | .claude/worktrees/<name2> | worktree-<name2> | — | merged | 200M | [legacy] |
   > | ~/Documents/<repo>-<name3> | worktree-<name3> | #5678 | CLOSED | 1.2G | [dirty] ⚠️ |
   >
   > 確認清理？（dirty worktree 將被跳過）
   >
   > 1. **確認** — 清理上述 worktree（跳過 dirty）
   > 2. **全部清理** — 包含 dirty worktree（未 commit 變更將遺失）
   > 3. **取消**

6. 依使用者選擇執行：
   ```bash
   git worktree remove <path>
   ```
   **只移除 worktree 目錄，不刪 branch**（與 `scripts/worktree-cleanup.sh` 硬規則 1 一致）：誤刪 worktree 時 branch ref 是唯一的救命索，`git worktree remove` 本身不動 branch。使用者明確要求清 branch 時，才另外逐一列出 branch 名稱確認，且只用 `git branch -d`（不用 `-D`），並跳過 long-lived branch（`hotfix` / `develop*` / `dev*` / `release-*`）。
7. **操作驗證**（expected vs. actual count）：
   - 刪除後重新執行 `git worktree list --porcelain`，確認已刪除的路徑不再出現於列表
   - 逐條對照清理清單（manifest）：

     | Path | 預期結果 | 實際結果 |
     |------|----------|----------|
     | ~/Documents/<repo>-<name> | 已移除 | PASS / FAIL |

   - 若任何路徑仍在列表中 → 輸出 `[FAIL]` 並提示手動執行 `git worktree prune`
8. 報告結果：
   ```
   已清理 N 個 worktree，回收 X 磁碟空間。
   驗證：N/N 個 worktree 已從 git 列表移除。
   ```

---

## prune

清理孤立 worktree metadata（worktree 目錄已被手動刪除但 git 紀錄仍在）。

**步驟：**

1. `git worktree list --porcelain` 檢查每個 worktree 路徑是否存在
2. 若有孤立 metadata，顯示清單
3. 執行 `git worktree prune`
4. 報告清理結果
