---
name: release-pr
description: 為 release PR（如 hotfix → master / develop → master）自動產生標題 + description。掃描 base...head 的 commit 範圍，依 Conventional Commit prefix 分類為 Features / Bug Fixes / Improvements，輸出繁體中文 release notes，並寫回 PR 標題與 body。觸發：使用者說「release pr」「寫 release pr」；**或**要為 base 是 master/main、head 是 hotfix/develop/release-* 的 PR 寫標題或說明——即使沒講「release pr」三個字也適用，例如「這批要上線的 PR 幫我寫說明」「發版說明」「hotfix 合回 master 那個 PR 的 description」。不適用 feature PR（那走 /pr）。
allowed-tools: Bash, Read, AskUserQuestion, Agent, Skill
argument-hint: [PR 號碼或 PR URL]
---

# /release-pr — Release PR 標題 + Description 產生器

為 release PR（彙整多個已 merge feature 的「往 master 發版」PR）自動產生**標題**與**description**並寫回。

適用情境：`hotfix → master`、`develop → master`、`release/* → master` 這類把一段期間累積的變更發版的 PR。**不是** feature PR（feature PR 用 `/pr`）。

## 執行模式：精簡（預設）／完整

**預設跑精簡模式，目標約 5 分鐘內寫回 PR。** 完整模式只在兩種情況跑：使用者明說「完整驗證／完整模式」，或大型批次（>200 檔）。要不要跑完整模式在派工前決定，不要派出去之後才傳訊息改模式：訊息要等 agent 下一次 tool call 才送達，已經做完的步驟不會回收。

精簡模式相對完整模式拿掉的步驟（其餘照原步驟走）：

| 步驟 | 精簡模式 | 完整模式 |
|---|---|---|
| Step 2.5 ledger 格式 | 只留總表，每條附一行證據指令與關鍵輸出，不寫小節 | 總表加每條一個小節 |
| `claim_schema.py lint` | 不跑 | 跑 |
| 檔案聯集比對 | 改用表下的枚舉指令，列出上次 release PR merge 之後合進 head 的 PR | 每個 PR 的檔案聯集與 compare 逐項對帳 |
| 委派 agent 的 prompt | 寫明「5 分鐘內交回」，查核只做三件事：批次內自我修正、否定式敘述、prefix 與檔案範圍是否矛盾 | 四項查核加 ledger 全文 |
| Step 3.5 fixtures 自檢 | 只列命中的 fixture，沒有命中就寫一行「fixtures 自檢：無命中」 | 每條 fixture 一列 |
| Step 4.5 驗收 | 不派 fresh-context agent；主對話把每條 bullet 對回 ledger 編號，確認沒有 ledger 以外的說法、也沒有用到「無法佐證」的條目 | 另派 fresh-context agent 重跑全部證據指令 |
| Step 5 讀回 | 照跑，這一步是精簡模式唯一的外部證據 | 照跑 |

精簡模式的枚舉指令（以上次同 base／head 的 release PR merge 時間為界；`--limit 200` 避開 `gh pr list` 預設只回 30 筆）：

```bash
LAST=$(gh pr list --repo <repo> --state merged --base <base> --head <head> --limit 1 \
  --json mergedAt --jq '.[0].mergedAt')
gh pr list --repo <repo> --state merged --base <head> --search "merged:>$LAST" --limit 200 \
  --json number,title,mergedAt --jq '.[] | "\(.number)\t\(.mergedAt)\t\(.title)"'
```

不論哪個模式都保留：證據只取自 diff，不取自 commit message；「無法佐證」的說法不進 body；批次內自我修正不列為 Bug Fix。

依據：2026-12-01 web-app 一支 release PR（28 commits／70 檔）實測，完整模式光 ledger agent 就跑了約 11 分鐘、33 次 tool call，lint 與檔案聯集比對都過了，沒有抓到任何錯誤。真正改變 body 內容的只有三件事：批次內自我修正的判定、被後續 commit 推翻的說法，以及 diff 佐證不了的說法。2026-12-09 web-app 另一支 release PR（83 commits／222 檔）跑完整模式，ledger agent 跑了約 19 分鐘、66 次 tool call。查核指令本身只花約 1 分鐘，約 7 分鐘耗在 ledger 組裝 script 每修一次 lint 格式就把 26 條證據指令全部重跑，前後約 8 輪。

## 模型路由（誰做哪一步）

本 skill 有兩處會派 agent：Step 2.5 的查核與 claim ledger、Step 4.5 的驗收。兩處都**明帶 `model`**，不讓 agent 繼承主對話的模型——繼承時每一路都跑在主對話那個模型上，而這兩路的工作主要是重跑 `gh api` 與對表，預設不需要那一級。

| 工作 | 誰做 | `model` |
|---|---|---|
| Step 0–1 取 PR、量規模；Step 5 寫回與讀回 | 主對話 | — |
| Step 2–2.5 分類、四項查核、產 claim ledger | 依下方「是否委派」判斷 | 委派時 `sonnet` |
| Step 3–4 起草 body、範圍相稱性判讀、標題 | 主對話 | — |
| Step 4.5 寫回前驗收 | 完整模式另派 fresh-context agent；精簡模式由主對話對表 | `sonnet`；大型批次 `opus` |

**先量規模**（Step 1 之後跑一次，數字同時給下方判斷與 Step 2.5、Step 4.5 用）：

```bash
gh api repos/<repo>/compare/<base>...<head> \
  --jq '"\(.total_commits) commits / \(.files | length) files"'
```

**Step 2–2.5 是否委派**——下列任一成立，就派**一個** agent（`subagent_type: "general-purpose"`、`model: "sonnet"`）全包分類、四項查核與 ledger；都不成立則主對話自己做：

1. **大型批次**：>20 commits 或 >200 檔，與主對話是哪個模型無關。
2. **主對話模型的層級高於 Sonnet（Opus、Fable）**，且批次超過 3 commits 或超過 3 檔。不確定主對話是哪個模型時，當作高於 Sonnet。

委派時主對話只做 Step 0、Step 1 的 commit 標題清單（第一個指令）、量規模、讀回 ledger 檔，接著進 Step 3；完整 commit message 與 patch 由 agent 撈，主對話不撈。

判斷的理由與邊界：

- **微型批次不派**：ledger 只有幾列，預期派工的啟動成本高過省下的。
- **主對話本身是 Sonnet 或更低時，中小批次不派**：委派換不到較低的模型層級；只有大型批次為了不把大量 `gh` 輸出留在主對話才派。
- **只派一路，不拆多路並行**：跨 PR 並排後才浮現的矛盾（Step 2.5 第 1 項）要整批放在同一個 context 才看得到。
- **兩處都不用 `haiku`**：兩者都是長的工具呼叫迴圈，而且漏判是無聲的——否定式敘述或 ledger 外說法沒被抓到時不會有任何錯誤訊息——不符合 [`/dispatch-loop`](../dispatch-loop/SKILL.md) 角色分工對 Haiku 的條件「錯了很容易看出來」。
- **Step 4.5 大型批次用 `opus`**：驗收員放行之後沒有下一道關卡，而大型批次實測的錯誤集中在否定式敘述與跨 PR 一致性（見 Step 2.5 的依據）。這一條是推論，尚未量測。
- **`effort` 不帶**，沿用模型預設值。
- **agent 回報不合格時**（漏列、格式不符、判定與它自己貼的輸出矛盾）：照 [`/dispatch-loop`](../dispatch-loop/SKILL.md) 的「升級階梯」與既有停損處理，本 skill 不另立重試次數。
- Agent tool 的 `model` 參數只收 alias，不能傳完整模型 ID（見 [`agents/README.md`](../agents/README.md)）。

上面的門檻（3 commits／3 檔、20 commits／200 檔）與模型選擇都是起跳點，尚未量測；量法見 [`/dispatch-loop`](../dispatch-loop/SKILL.md) 的「何時不用本模式」。

## Step 0：取得目標 PR

- 引數有給 PR 號碼 / URL → 用它。
- 沒給 → `gh pr list --repo <repo> --state open` 找出 head 為 hotfix/develop/release 的 release PR；若多筆，用 AskUserQuestion 讓使用者選。**要同時比對 base**：`hotfix → develop` 的回合 PR 不是 release PR。
- 沒有 open 的 release PR，且使用者要「開」release PR → 走**建立路徑**：照該 repo 過去 release PR 的 head 慣例（`gh pr list --repo <repo> --state merged --base master --limit 5`）決定 head。下方 `gh pr view <PR>` 只適用於已存在的 PR，建立路徑略過；Step 1 起一律用 `<base>...<head>` 的 compare，Step 4.5 的 base/head 改以 `gh api repos/<repo>/compare/<base>...<head>` 現查，Step 5 用 `gh pr create` 建立並從輸出取 PR 號碼做讀回。
- repo 從引數 URL 推斷，或當前目錄 `gh repo view --json nameWithOwner`。

```bash
gh pr view <PR> --repo <repo> --json number,title,body,baseRefName,headRefName,state,url
```

## Step 1：取得 commit 範圍（關鍵 — 用遠端比較，不用 local）

⚠️ Local base branch 可能落後遠端數十個 commit，務必用 GitHub compare API 取「真正只屬於這個 PR」的範圍：

```bash
gh api repos/<repo>/compare/<base>...<head> \
  --jq '.commits[] | .commit.message | split("\n")[0]'
```

需要完整 message（取 feature 細節寫進 notes）時，對重要 commit 再撈 full body：

```bash
gh api repos/<repo>/compare/<base>...<head> --jq '.commits[].commit.message'
```

## Step 2：分類

**忽略 merge commit**（`Merge pull request ...` / `Merge branch ...` / `Merge remote-tracking ...`）— 它們不是內容，只是合併動作。從非 merge commit 的 Conventional Commit prefix 分類：

| Prefix | 歸類 |
|---|---|
| `feat` | **Features** |
| `fix` | **Bug Fixes** |
| `perf` / `refactor` / `chore` / `docs` / `ci` / `build` / `style` | **Improvements** |

判斷原則：
- `refactor` 若實質是新行為（如串接新 vendor API）可放 Features，由語意判斷而非死守 prefix。
- 同一 feature 的多個 fixup commit 合併成一條，不要逐 commit 列。
- 盡量帶上對應的 feature PR 編號（從 merge commit 的 `#NNNN` 對應回去），格式用 `#NNNN`（同 repo auto-link 正確）。
- 每條一句話講清楚「改了什麼 + 為什麼 / 效益」，不要只貼 commit headline。
- **`fix(` 不蘊含「線上有 bug」**：若該 commit 修的是同批次前面 commit 剛引入的問題，那個問題從未上線，放進 Bug Fixes 會讓 reviewer 誤判線上事故、觸發不必要的影響評估與客訴回溯。判別器見 Step 2.5。

## Step 2.5：對 diff 查核（強制，不可略過）

Step 1 拿到的是 **commit message**，不是事實。commit 自述會錯，而且**寫得越詳實越容易被照抄**。先拉一次檔案清單當共同底稿：

```bash
gh api repos/<repo>/compare/<base>...<head> \
  --jq '.files[] | "\(.status)\t+\(.additions)/-\(.deletions)\t\(.filename)"'
```

拿這份清單跑四個檢查（成本都是零，不必讀任何 patch）：

1. **否定式敘述**——commit 說「不動 X」「不新增 X」時，其真值範圍是**寫下它的那個 PR 當下**，release notes 的 scope 是整個批次。X 只要出現在檔案清單就直接推翻；正確修法是補回 scope 限定詞（「本 PR 不…；後續 #NNNN 才…」）而非刪句。**跨 PR 並排後才浮現的矛盾同理**：整份 body 寫完通讀一次，專找互斥的兩句。
2. **本機執行結果數字**——commit 尾段的「N unit suites / M tests 綠、build 成功」在 diff 裡永遠查不到，且後續 PR 進版後必然失效。**不轉載**，改指向本 PR 的 check runs；要保留品質訊號（如 mutation testing 結果）就標明「PR #NNNN 當時的本機驗證」。
3. **批次內自我修正**——`.files[] | select(.filename=="X") | .status` 為 `added` ⇒ 該檔在 base 根本不存在 ⇒ 檔內所有「修復」必然都是批次內自修，移出 Bug Fixes、降級成對應 Improvements 條目的括號註記並明寫「批次內自我修正，未上線」。
4. **分類與檔案範圍矛盾**——`fix:`／`feat:`／`refactor:` 等 prefix 宣稱的分類，與該 commit 實際觸及的檔案清單矛盾時（例：訊息說「修正 X」但檔案清單全是新檔、或改動範圍遠超訊息描述），以 diff 為準重新分類，不採信 prefix 字面；判準對齊 `evidence-gate` skill 第 2 節 Diff-Grounding 規則。

**驗證「彙整了哪 N 個 PR」**：取那 N 個 merge commit 的檔案聯集，與 compare 的檔案數比對，差額必須逐項解釋得通（base 本就沒有的檔，其 delete 不會出現在 compare 裡）。

符合「模型路由」的委派條件時（大型批次，或主對話模型高於 Sonnet 且批次超過 3 commits 或超過 3 檔），派一個 agent（`subagent_type: "general-purpose"`、`model: "sonnet"`）全包查核，prompt 必含兩句：**「commit message 的自述不能當證據，commit 與 diff 衝突時 diff 是真相」**、**「逐條給 正確／錯誤／無法佐證 三分類，diff 沒有直接證據一律歸『無法佐證』，不要為了讓 body 看起來對而放寬」**。

（依據：web-app #7969 實測，28 commits / 64 檔，~62 條 claim 錯 2 條、誤導 5 條，且**檔案路徑與符號名稱 0/30 錯**——查核預算要放在否定式敘述與跨 PR 一致性，不是路徑。結論：release notes 若照 commit message 轉寫會繼承其錯誤，同批次內後來被修正的改動不算 bug fix）

### 產出 claim ledger（起草前，強制）

四項查核做完、**動筆寫 body 之前**，依 `evidence-gate` 第 1 節的格式列 ledger：一張總表（只留編號、PR、分類、說法、判定五欄），加每條說法一個小節，證據指令放小節內的 bash fenced block，不放表格儲存格：
````markdown
## 總表

| # | PR# | 分類 | 說法（一行） | 判定 |
|---|---|---|---|---|
| 1 | NNNN | Features | 新增 `utils/foo.ts`，status=added | 正確 |
| 2 | NNNN | Improvements | 本機 12 suites 全綠 | 無法佐證（不進 body，改指向 check runs）|

## 1. 新增 `utils/foo.ts`，status=added
```bash
gh api repos/<repo>/compare/<base>...<head> --jq '.files[] | select(.filename=="utils/foo.ts") | .status'
```
關鍵輸出：`added`
判定：PASS
````

- **`分類` 欄填 Step 2 與上方第 3、4 項查核後的最終歸類**（Features／Bug Fixes／Improvements）。Step 3 照這一欄把 bullet 放進對應 section，不重做分類；委派時，分類結果靠這一欄交回主對話。總表判定 **正確** = 小節的 PASS、**無法佐證** = UNVERIFIABLE；ledger 最終只留這兩種。產 ledger 一律走 `scripts/claim_schema.py` 的三步，**禁止自己寫組裝 script**（實測自寫 script 每次排版都把 26 條證據指令全部重跑，約 8 輪、7 分鐘）：
  1. 把每條宣稱寫進 `claims.json`（每條 `n`／`pr`／`category`／`claim`／`command`／`verdict`，UNVERIFIABLE 的 `command` 寫 `null`；頂層可選 `appendix`），先跑 `python3 scripts/claim_schema.py run claims.json`：只執行還沒有輸出快取的條目，輸出寫回同一個 JSON，失敗或 timeout 記在該條、不中斷其他條。
  2. `python3 scripts/claim_schema.py render claims.json -o <ledger 檔>`：只讀 JSON 排版（不執行指令），先出 `## 總表`，再每條一個小節，最後是附錄；輸出缺漏會拒絕並列出條目。附錄段落用**非數字開頭**的二級標題（如 `## 檔案聯集對帳`），lint 視為邊界、底下的內容不算進任何宣稱。
  3. `python3 scripts/claim_schema.py lint <ledger 檔>` 確認 0 錯誤。
  格式有問題只改 JSON 再 `render`，不重跑指令；只有改寫過說法或指令的條目，才用 `run --only <n,n>` 重跑。腳本不存在時照上方格式手寫、逐條自己跑一次貼實際輸出。委派時把這一整段（三步與「禁止自寫組裝 script」）寫進派工 prompt。
- **證據只能來自 diff**：`gh api .../compare`、`gh pr view <PR> --json files`、`git show <base>:<path>` 等；**commit message 與 PR 標題不能當證據**（只能用來定位該查哪段 diff，見上方 Step 2.5 開頭與 `evidence-gate` 第 2 節）。
- 說法與證據矛盾（如否定式敘述被檔案清單推翻）時，先依上方四項改寫成 diff 支持的版本（補 scope 限定詞），以改寫後的說法**重列**再判定。**判定「無法佐證」的說法不得進 body**：改寫成可查證的版本重列，或整條剔除，不保留原句。
- 委派時沿用上方規則由 agent 產 ledger（prompt 要求不變，輸出為本格式）。agent 把 ledger 寫到下一條的路徑，回報只給路徑、各判定的條數、被改寫或剔除的說法清單；主對話讀回該檔再進 Step 3。ledger 落檔 `.verification/YYYY-MM-DD/release-pr-<PR>-claim-ledger.md`（沿用 `evidence-gate` 第 3 節路徑），不得刪除；Step 4.5 的驗收員要用它。**不設人工關卡**：ledger 產完直接進 Step 3，整條鏈跑完才回報使用者。

## Step 3：產生 description

沿用該 PR 既有 template 結構（通常是 `# Features` / `# Bug Fixes` / `# Improvements`，以 `---` 分隔）。若原 body 是空 template，填入分類結果即可。**保留原有的 section 標題語言與分隔線格式。**

每條 bullet 用 `- **重點**（#PR）：說明`。

**body 的每條 bullet 只能來自 claim ledger 中判定為「正確」的條目，並放進該條 `分類` 欄指定的 section，不得新增 ledger 沒有的說法**；寫作中想補一句 ledger 沒有的，先回 Step 2.5 補列並跑證據指令，再寫。

### Canary 段落（條件式，只在 repo 有 canary 流程時產生）

只在目標 repo 有 canary 標注流程（`docs/canary/labeling.md` 存在）時才加這一段；沒有就整段略過，不要為了格式一致而補空段。

1. **列出所含的 candidate**：feature PR 作者勾了「建議 canary」、並加上 `canary-candidate` label。用 ledger 已列出的 PR 編號查：

```bash
# <N> 取自 claim ledger 內的 feature PR 編號，逐一查
gh pr view <N> --repo <repo> --json number,title,labels \
  --jq 'select(.labels | map(.name) | index("canary-candidate")) | "#\(.number) \(.title)"'
```

   列出的 candidate 只能是這個 release PR 範圍內（ledger 內）的 feature PR；範圍外的不列。這份清單是參考，不是決定。
2. **附必答題**（逐題答，答案要能溯源到 diff 或 deployment 端的實際檔案，不採信 commit 自述；答不出來就寫「無法確認」，不要寫「無」）：
   - 這版有沒有改 cookie 或 localStorage 的格式？有的話附雙向相容說明，否則不得標注。
   - 這版有沒有改 `public/` 底下的檔案？屬於哪一類？
   - 這版有沒有改 `/api/createOgImage` 或 `/api/help_center/search`？（放量期間登入使用者打這兩支一律由 stable 回應。）
   - 這版有沒有新增最後一段會含 `.` 的頁面類型？（分流 route 的前綴清單要不要補。）
   - deployment 端的 CF cache rule 自上次確認後，有沒有新增「沒有 cookie 條件，而且路徑落在 `/_next/static/`、`/_next/data/`、`/api/` 底下，或最後一段不含 `.`」的規則？（有的話要補進排除清單。）
   - 觀察負責人是誰？
3. **標注由使用者決定**，因為使用者是 merge release PR 的人。skill 不加 label、不設 variable。要標注時，使用者做兩件事：
   - 在 release PR 加上 `canary` label
   - 自己執行 `gh variable set CANARY_ARMED --body "<PR號>:<YYYY-MM-DDTHH:MM:SSZ>"`（到期時間用 UTC、精確到秒、結尾帶 `Z`，例如 `8600:2026-12-05T10:00:00Z`；其他格式會被 `canary-guard.sh` 判成格式錯誤）

   body 的 canary 段落只寫 candidate 清單、必答題與答案，並附上這兩條指令的樣板讓使用者決定時取用；不替使用者下「要不要標注」的結論，也不自己執行這兩條指令。
4. 流程細節與各題的由來見目標 repo 的 `docs/canary/labeling.md`。

## Step 3.5：範圍相稱性擋門（scope proportionality）

Step 3 寫完，送進 Step 4 之前，對 body 的**每一個段落**問一句：

> **reviewer 為了決定「要不要核准並部署這次變更」，需要知道這件事嗎？**

- 需要 → 留下（改了什麼、會不會改變 serving 行為、何時生效、怎麼回滾、部署後看什麼）
- **「出事時／查證時才需要」→ 外連，不內嵌**（完整證據表、根因推導、機制教學、對其他文件的更正）
  - 具體動作：**把整段換成一行指路 + 連結**（「背景與完整證據見 #NNNN／`path/to/report.md`」），不是刪掉不提
  - **命中的段落沒改完之前不得進 Step 4**（詳見下方「執行方式」）

判準的鋒利處：被外連的內容**不是不重要，而是它的完整版本已經存在別處**（feature PR、KB 報告、runbook）。在 release PR 再寫一次只會製造第二個維護點與第二個會過期的副本。

**這不是「越短越好」。** 修剪的對象是與核准決策無關的內容，不是長度本身——64 檔的批次寫 7897 字元完全正當。

### 次指標：聞味道用，不是硬上限

body 字元數應隨改動規模**次線性**成長。既有房規（2026-09-06 實測）：

| PR | 檔案 | body 字元 | 每檔字元 |
|---|---:|---:|---:|
| #7969 | 64 | 7897 | 123 |
| #8117 | 8 | 3108 | 389 |
| #8121 | 3 | 2658 | 886 |
| #8124 | 1 | 1053 | 1053 |

**「每檔字元」顯著高於同規模鄰居就停下來重跑主指標。** 單檔但語義極重的變更（feature flag、schema migration、安全修補）可以合理偏高，但要說得出理由。

### 為什麼需要這道關卡

失效模式不是判斷力問題，是**位置壓力**：作者剛做完調查、脈絡都在手上，而 PR body 是離手前最後一個可以傾倒的地方。**傾倒的動機來自作者的狀態，與讀者的需求無關。**

同構前例：106 條 Grafana rule 裡 15 條把 RCA 全文塞進每次 firing 都會整份推進 Slack 的 `description`。結論可直接移植：「根本問題不是寫太多，是寫錯地方。」

實測回歸：#8124（1 檔／+23−7）初版 body **3993 字元**，含四個完整版本已存在於 #8123 與 KB 報告的區塊（P95 證據表、因果推導、CodePipeline 機制、對某份 KB 文件的更正），修正後 1053 字元。

### 執行方式（不是「參考」，是要跑的）

**送進 Step 4 之前，讀 `fixtures/coverage.md`，對每一條列出的 failure mode 逐條自檢，並把結果寫成表輸出：**

```
| fixture | failure mode | 本次是否命中 | 依據 |
|---|---|---|---|
| 01 | scope bloat | 否 | 每檔字元 1053，落在區間；四個可外連區塊均已外連 |
| 04 | commit message 照抄 | 否 | 每條 claim 都溯源 diff，非 commit 自述 |
| …  | … | … | … |
```

**任一條命中就回 Step 3 改寫，不得帶著命中項進 Step 4。**

`fixtures/` 若不在本機（`npx skills` 的快照可能只帶 `SKILL.md`），從 repo 取：
`https://github.com/ashe-li/agent-skills/tree/main/release-pr/fixtures`。**取不到就明講「golden set 未取得，本次未做涵蓋率自檢」，不要跳過還宣稱做了。**

> **這一層是判讀，不是機械檢查。** CI 的 `scripts/check_release_fixtures.py` 只驗 golden set 自身的完整性（manifest 對得上檔案、有 negative-control、新增 Step 必須同步動 fixtures），**它驗不了「這次的取捨對不對」**。兩層的強度不同，不要把 CI 綠當成本步驟做過了——同構失效見 KB `ci-green-doesnt-mean-your-new-test-ran-check-collected-count`。

## Step 4：產生標題

格式：`Release：<主軸1>、<主軸2>、…`

- 從 Features + 重大 Improvements 抽 3-5 個主軸，用頓號連接。
- 若使用者偏好版本號 / 日期，可改 `Release YYYY-MM-DD：…`（不確定時用 AskUserQuestion 問一次，之後沿用偏好）。

## Step 4.5：寫回前的擋門（強制）

精簡模式不派下方的 fresh-context agent，改由主對話對表，見上方「執行模式」。

Step 3、4 的 title + body 進 Step 5 之前，派一個 **fresh-context** `Agent`（`subagent_type: "general-purpose"`，需 Bash 跑 `gh`/`git`；`model: "sonnet"`，大型批次 `model: "opus"`，見「模型路由」）重跑一次 Step 2.5 的四個查核——不是新規則，是換一個沒看過草稿產生過程的人重驗一次（核心紀律 #2「驗證不自驗」；Step 2.5 的 agent 只在符合委派條件時才派，且屬產出前自查）。Step 2.5 有委派時，驗收員必須是另外新派的 agent，不可續用產 ledger 的那一個。

本步驟即 `evidence-gate` skill 的 caller 落地（該 skill 第 6 節 Caller 呼叫契約已列本步驟為對應實作）；可直接 `Skill({ skill: "evidence-gate" })` 取用其 Claim Schema（第 1 節）與 Fact-Checker 派遣模板（第 4 節），不必重新定義格式。套用第 4 節派遣模板時補上 `model`（模板本身未帶）。

**輸入**：draft title/body 全文、**Step 2.5 的 claim ledger**、PR 號、repo。

**做法**：驗收員拿 ledger 與 body 一起核對，兩件事都要做：

1. **重跑 ledger 的全部證據指令**（`extract` 一次抽出，不沿用 ledger 的「關鍵輸出」），確認判定與實際輸出一致。
2. **反向檢查 body 有沒有 ledger 以外的說法**：逐條 bullet 對回 ledger 的條目；對不上的、或對到「無法佐證」的，各記一列 `通過?=否`（CLAIM 欄標「ledger 外說法」）。

驗收員仍是 fresh-context：不給它草稿產生過程，ledger 只當「要重跑的指令清單」，不當結論。

**輸出**：每條 claim 一列 `CLAIM | 驗證指令 | 實際結果 | 通過?`。base/head/state 一律現查 `gh pr view <PR> --repo <repo> --json baseRefName,headRefName,state`，不沿用記憶或先前對話推斷的值。

**擋門**：任一列「通過?=否」、或 evidence-gate 回報任何 SCHEMA-DEFECT，就停手，把未過的列回報，**不自動寫回 PR**；修正後重跑本關卡，全過才進 Step 5。

## Step 5：寫回並驗證（write-then-verify）

```bash
gh pr edit <PR> --repo <repo> --title "<title>" --body-file /tmp/release-body.md
gh pr view <PR> --repo <repo> --json title,body --jq '.title, .body'
```

建立路徑（Step 0）改用：

```bash
URL=$(gh pr create --repo <repo> --base <base> --head <head> --title "<title>" --body-file /tmp/release-body.md)
gh pr view "${URL##*/}" --repo <repo> --json title,body,baseRefName,headRefName --jq '.title, .baseRefName, .headRefName, .body'
```

務必 `gh pr view` 比對標題與 body 實際生效（tool success ≠ 已生效）。

## 規則對齊

- 標題 + body 一律**繁體中文**；Conventional Commit prefix 與技術 keyword 保留英文。
- 外部 / 跨團隊 ref 用全名格式；同 repo PR 編號用 `#NNNN`。
- 不臆造未在 commit 範圍內的變更；分類有疑義時據 commit 語意判斷，必要時問使用者。
