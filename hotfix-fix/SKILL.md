---
name: hotfix-fix
description: 把 `/hotfix-fix` 後面接的內容原文交給 subagent，由它拆成任務並逐項完成：從上線分支（預設 `hotfix`）開分支、修正、寫修正前紅修正後綠的測試、開 base 為上線分支的 PR 並掛 preview label、等 CI 與 preview 部署；完成後另派 fresh-context 驗收員在 preview 環境逐項檢查，結果貼回 PR。不 merge。觸發：`/hotfix-fix <內容>`、「把這段交給 subagent 修並開 hotfix PR」「修完到 preview 驗收」。只要判斷告警是不是真的用 alert-triage；要跨 metrics／git／KB／infra 做完整 RCA 用 /rca。
allowed-tools: Bash, Read, Grep, Glob, Write, Agent, AskUserQuestion
argument-hint: <內容：要修的問題、錯誤訊息、Sentry／Loki 線索、驗收條件，可多項>
---

# /hotfix-fix — 內容交給 subagent 實作 → 上線分支 PR 掛 preview → preview 驗收

主對話只做三件事：把內容原文交出去、讓實作與驗收由不同的 subagent 做、讀回結果並回報。主對話不寫修正程式碼，也不替 subagent 先做調查。

## 交辦內容（使用者原文）

下面兩行標記之間是 `/hotfix-fix` 後面接的全部內容，本文其他地方說的「交辦內容」都指這一段。

<交辦內容>
$ARGUMENTS
</交辦內容>

## 硬規則

- **內容原文照轉**：上面「交辦內容」一字不改放進派工 prompt 的引用區塊，不摘要、不改寫、不補主對話自己的推測。主對話若有已確認的事實要補充，另起一段標明「主對話補充」。
- **不 merge**：任何 PR 都不 `gh pr merge`、不 `--auto`。上線分支等同 production，merge 由人按。
- **production 只讀**：不登入、不寫入 production 或上線分支的部署環境。preview 環境依目標 repo 的規則操作，規則沒寫就只讀。
- **實作與驗收分開**：preview 驗收一律另派 fresh-context subagent，不交給寫程式的那個 subagent 自己驗。
- **PR base 與 preview 規則以目標 repo 為準**：讀目標 repo 的 `CLAUDE.md`／`AGENTS.md`。有寫上線分支與 preview 觸發方式（label 名稱、URL 規則）就照它；沒寫上線分支才用 `hotfix`，沒寫 preview 觸發方式就停下來問。

## Step 1: 收下內容、確認目標 repo

```bash
git -C <repo> fetch -q origin
git -C <repo> rev-parse --verify "origin/<上線分支>"
```

- 交辦內容是空的：用 AskUserQuestion 問要交辦什麼，不自己找題目。
- 目標 repo：內容有提到就用它，否則用目前工作目錄所在的 repo；兩者都判斷不了，或內容橫跨多個 repo，就停下來問。
- 讀目標 repo 的 `CLAUDE.md`／`AGENTS.md`，記下上線分支、preview label 名稱與 preview URL 規則、測試與 lint 指令、不可順手改的行為。
- 上線分支不存在就停下來問。

## Step 2: 派實作 subagent

只派一個，`model: "sonnet"`，背景執行。派工 prompt 照下面骨架，`<內容原文>` 換成上面「交辦內容」的完整原文（subagent 看不到本文件，不能只寫「見上文」）：

```text
在 <repo> 依下面的內容完成任務，開 base 為 `<上線分支>` 的 PR 並掛 preview。回報與 PR 用使用者的語言。

## 交辦內容（使用者原文，照此拆任務）
> <內容原文>

## 主對話補充（沒有就刪掉這段）
- <已確認的事實，附證據路徑>

## 做法
1. 讀 repo 的 CLAUDE.md／AGENTS.md 並照做
2. 把交辦內容拆成編號任務清單，每項寫出「完成的樣子」與「在 preview 怎麼看得出來」；內容含糊或任務彼此無關到不該放同一支 PR，就停下回報，不自行解讀
3. 修之前先找證據：stack、觸發實例或重現步驟、出錯的程式位置；對外只允許公開 GET 與唯讀觀測查詢
4. 從 origin/<上線分支> 開新 worktree 與分支，不在主 worktree 切分支；repo 用 husky 時，新 worktree 裝好依賴後跑 `pnpm exec husky install`（或對應 package manager 的 exec，用 repo 鎖定的版本）；還沒裝依賴就從主 worktree 複製 `.husky/_/husky.sh`。不要裸跑 `npx husky install`：worktree 沒有 node_modules 時 npx 會抓到別的 husky 版本（例如 v9），把所有 worktree 共用的 `core.hooksPath` 改掉，pre-commit 從此靜默不跑。commit 前確認 `git config core.hooksPath` 沒被改動，且 hook 輸出看得到 lint 與 type-check
5. 逐項修正；既有正確輸入的行為不變；舊資料呈現會改變時停下回報
6. 測試：每項修正前紅、修正後綠，加 null／缺欄位／有效輸入回歸案例
7. 跑相關測試、type-check、lint，全綠。使用者或 repo 有本機資源規則時以它為準（例如重型檢查交給 CI、本機只跑單檔快檢）；沒有這類規則才在本機全跑。交給 CI 的每一項都要在步驟 10 對到一個實際跑過且通過的 check；CI 沒有涵蓋、規則又不准本機跑，就停下回報缺口，不算全綠。commit hook 自帶的檢查照常跑，規則明文禁止它在本機跑時停下回報，不繞過 hook
8. 只 stage 改到的檔；不 --no-verify、不 git add -A、不 git stash -u
9. push，gh pr create --base <上線分支>，掛 `<preview label>`；PR 描述寫結論、每項任務的根因與修法、Test plan（只勾實際驗過的），Test plan 留一項「preview 驗收」不勾
10. 等 CI 跑完、等 preview 部署完成，取得 preview URL（PR 上的部署留言或 repo 規則）

## 禁止
- 不 merge、不 --auto
- 不登入或寫入 production／上線分支環境
- <repo 內刻意保留、不可順手改的行為>

## 回報（≤ 30 行）
PR URL／分支／head、任務清單（每項：根因、修法、preview 上怎麼驗）、紅綠證據、本機檢查結果（交給 CI 的項目註明）、CI 各 check、preview URL 與部署狀態、偏離交辦內容之處與原因
```

派出後告訴使用者完成的定義（PR、每項任務的紅綠證據、CI、preview 驗收結果、KB 紀錄），然後等到 Step 4 結束再一次回報；中途只在卡住或需要使用者裁決時出聲。

## Step 3: 派 fresh-context 驗收員到 preview 檢查

實作 subagent 回報 preview 已部署後，另派一個驗收員（`readonly-verifier` 這類唯讀 agent；沒有就用一般 agent 並在 prompt 寫明只讀）。給它的東西只有：

- 交辦內容原文
- 實作 subagent 回報的任務清單與每項「在 preview 怎麼看得出來」
- PR URL、preview URL、head commit

不要給實作的推理過程，避免驗收員被帶著走。

**派工前先拆出需要登入的項目**：逐項確認在未登入狀態下看不看得到。只在特定帳號狀態才出現的 UI 也算，例如「每人只顯示一次」的提示。需要登入的項目不要交給唯讀驗收員，它不讀憑證，最後只會回報 UNVERIFIABLE。派工當下就安排好：

- 先查知識庫（根目錄依 `docs/knowledge-source-contract.md` 解析）的規則與 learned，關鍵字用「<repo> preview 登入 驗收 測試帳號」。找到測試帳號與登入步驟就直接用，**不問使用者**。
- 另派一個一般權限 agent（不能是實作者）登入取證。prompt 要寫明：
  - 帳密不可以印出，也不可以出現在截圖裡
  - 先掛寫入攔截再登入
  - 帳號狀態不對時，只在瀏覽器端攔截回應來模擬，不打後端去改
  - 元件關閉時送出的寫入請求也要攔下
- 唯讀驗收員只比對它的產出，再做判定。
- KB 和 repo 都找不到測試帳號時，在派工前就問使用者，不要等驗收跑完才問。

驗收員要做：

```bash
gh pr view <PR> --json headRefOid,labels
curl -sS -A "<明確的 UA>" -o /dev/null -w "%{http_code}\n" "<preview URL>/<路徑>"
```

1. 確認 preview 跑的是 PR 的 head（頁面版本、部署留言或 build id），不是舊版。
2. 逐項驗收：每項給 PASS／FAIL／UNVERIFIABLE，附指令與關鍵輸出或截圖。改到 UI 或使用者看得到的行為時用 headed 瀏覽器並截圖。
3. 證據存到 `.verification/YYYY-MM-DD/<slug>/preview/`。
4. 有 FAIL 就回報，不自己修。

驗收有 FAIL 時，把 FAIL 項目與證據交回實作 subagent（SendMessage 續派）修正，修完再派一次新的驗收員；同一項第二次仍 FAIL 就停下來問使用者。

## Step 4: 讀回、貼 PR、回報

```bash
gh pr view <PR> --json baseRefName,headRefOid,labels,mergeable
gh pr checks <PR>
gh pr diff <PR> --name-only
```

- 確認 base 是上線分支、preview label 有掛、diff 只有預期的檔、驗收時的 head 與目前 head 相同。
- CI 有 pending 就寫「CI pending」，不寫「CI 綠」。
- 把 preview 驗收結果（逐項 PASS／FAIL、證據摘要）貼成 PR comment；有截圖時用 `/pr-evidence-comment` 上傳。勾掉 Test plan 的「preview 驗收」前先確認全數 PASS。
- 回收前把根因與修法寫進 KB 的 learned 目錄並掛 INDEX（KB 根目錄依 `docs/knowledge-source-contract.md` 解析，未設定就略過並說明）。

## 回報格式

結論先出（≤ 5 行）：PR 連結、每項任務一句話結果、preview 驗收 PASS 數／總數、CI 狀態、還差什麼才能 merge。使用者說「展開」再給證據細節。
