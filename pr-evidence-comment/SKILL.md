---
name: pr-evidence-comment
description: 對 PR 做 headed 驗收 → 截圖存證 → 主對話目檢抽驗 → 把逐項 PASS/FAIL 與截圖一起發成 PR comment。截圖上傳預設走 `gh pr comment --attach`（gh 2.99.0 以上），不能用時退回 stock Chrome + CDP。觸發：「headed 驗收這個 PR」「把驗收結果貼上去」「驗收 comment 附截圖」「preview env 驗收」，或 UI 變更 ship 前的視覺驗收；亦由 `/pr` Step 5.5 的截圖驗收 gate 串接。**狀態型觸發（不需使用者開口）**：PR 已存在、含 UI／行為變更、且尚無截圖證據時就該提醒——**包含由 subagent 或手動 `gh pr create` 建立的 PR，繞過 `/pr` 不代表免驗收**；以及本機已產出截圖／trace 但只落在 `.verification/` 等本機路徑、尚未上傳到 PR 時。
allowed-tools: Bash, Read, Grep, Glob, Write, Edit, AskUserQuestion
argument-hint: <PR 編號 / preview 或 staging URL / 驗收項目清單>
---

# /pr-evidence-comment — headed 驗收 → 截圖 → PR comment 附圖

把一次 headed 驗收變成 PR 上**別人打得開**的證據。開頭先跑 `E pr register --repo . --from-gh`（只做驗收、沒有 push 的 session 靠這一步進入檢查；`E` 是 shell function，定義行見 `/verify-change` Step 1，要放在同一則指令開頭）；沒有 profile 或引擎不可用，照現行流程，行為與現在完全相同。

## 為什麼一定要上傳，不能只留本機路徑

驗證產物目錄（慣例 `.verification/`）通常被 `.gitignore` 或 `.git/info/exclude` 排除——因為裡面常含 node id／instance type／成本等內部資訊，不該進版控。因此：

- 截圖**只存在你這台機器**
- report 或 comment 裡寫 `.verification/2026-08-20-xxx/C1.png` 對 reviewer 是**死連結**
- **PR comment 的 `user-attachments` 是這些截圖唯一的持久化與共享管道**

所以「上傳」不是加分項，是這條流程成立的必要條件。

## Step 0 — 先判斷這次變更該不該用截圖驗收

**移除類變更拍不出來。** 「某個 slice 下架了」「某段 dead code 移除了」——截圖只能顯示「看起來正常」，證不了「東西真的不在了」。這類要**量測**：grep 殘留、bundle size diff、reducer key 列表、`ls` 目錄不存在。

| 變更類型 | 驗收手段 |
|---|---|
| UI 視覺／互動行為 | ✅ headed 截圖 |
| 狀態遷移後「行為不變」 | ✅ headed 截圖（證明沒壞）＋ 量測（證明真的遷了） |
| 純移除／重構 | ❌ 改用量測，別追截圖 |
| API／資料正確性 | ❌ 改用 curl／測試輸出 |

混合型（常見）：截圖證「沒壞」、量測證「真的移除」，兩者都要，**別只交截圖**。

> 由 `/pr` Step 5.5 串接進來時，該步驟已做過同一張表的分類並取得使用者授權；此處只需覆核分類是否仍成立（例如 PR 範圍在 gate 後又擴大），不必重問。

## Step 1 — 定驗收項目並編號

**先列清單再開瀏覽器**，不要邊看邊想要驗什麼——臨場發揮會漏掉 regression 面。有 profile 時清單起點取自其 `Flows` 與 `E select` 命中的項目（`/verify-change` Step 3、4），驗收員用 `agents/headed-verifier.md`。

編號慣例：

```
B1, B2, B3 …   未登入態（baseline）
C1, C2, C3 …   登入態（changed / core flows）
C8b            同一項的補充視角（scrolled / 展開後）
```

C 開頭（登入態）的項目在派工當下就要排好帳號與取數路徑，不要等驗收員回報 UNVERIFIABLE 才問使用者；做法見 `/verify-change` Step 4「需要登入的項目」。

每個編號對應**一個具體斷言**，不是「看一下頁面」。例：

> `C6-statistics-week-toggle` — 日/週/月 toggle 點「週」後 active 狀態切換、百分比同步更新，且**無頁面重整**

斷言要寫得能被判 PASS/FAIL，「無頁面重整」這種才是重點（它證明 local state 生效）。

## Step 2 — headed 驗收與截圖

存放路徑：`<專案或知識庫>/.verification/<YYYY-MM-DD>-<slug>/<env>/`
（`<env>` 例：`staging-v2`、`preview-8051`、`hotfix`）

檔名 = `<編號>-<kebab-描述>.png`，與 Step 1 的清單一一對應。開拍前記下該 PR branch 的 head：`git rev-parse <PR branch>`（不是目前 checkout 的 `HEAD`；Step 5 寫驗收 receipt 前要比對）。

```bash
agent-browser open <url>              # 預設無畫面，不搶使用者的焦點
agent-browser snapshot -i             # 互動元素清單（~3.5K token）
agent-browser screenshot <path>
```

「headed 驗收」指的是用真實瀏覽器看畫面，不是一定要開視窗。整批截圖共用同一個瀏覽器，拍完 `agent-browser close` 關掉自己開的 session。問題只在有畫面模式才重現時，先問使用者；同意後才用 `HEADED_OK="<理由>" agent-browser open <url> --headed`（無畫面起過的 session 要先 close 再重開才會套用）。

### 已知會卡住的三種元素

| 症狀 | 成因 | 解法 |
|---|---|---|
| Radix UI Tabs 點了沒反應 | `role=tab` + `tabindex=-1`，`click @ref` 與 `element.click()` 都不觸發 | eval 分派完整序列 `pointerdown → mousedown → focus → pointerup → mouseup → click` |
| 下拉選單項目不在 snapshot 裡 | 可點擊項是**無 role 的巢狀 `<div>`** | eval 找 leaf text node 往上找有 onclick 語意的祖先，直接對該 div 分派事件 |
| 登入表單 email 驗證失敗 | `.env.local` 的值帶雙引號 | `awk -F= '...' \| tr -d '"'` 再餵給 `fill` |

⚠️ **不要把帶引號的值直接印進 snapshot 輸出**——曾意外把 email 印出來一次。密碼欄位 agent-browser 會 mask，email 不會。

### 範圍外的錯誤怎麼處理

console 出現與本次變更無關的 error（第三方元件、既有 API 403/400、第三方登入元件行為），**如實記錄但不列為 FAIL**，並寫明判讀理由與「建議另案追查」。把範圍外問題算進 FAIL 會讓驗收失去裁決力。

## Step 2.5 — 主對話目檢抽驗（發文前的最後一道人眼關卡）

截圖會**以使用者本人身分公開發到 PR**，且發出去就進 GitHub 的 `user-attachments`（刪 comment 不一定收得回連結）。所以送出前，**主對話必須實際 Read 幾張 PNG 看過**，不能只信派工 agent 的文字回報。

理由：視覺判讀（截圖比對）是主模型的職責，且「驗證不自驗」——產截圖的 agent 不能自己判定截圖合格。

抽驗範圍：**至少每個編號段各一張**（B 段一張、C 段一張），加上所有被判 FAIL／WARN 的那幾張全看。

看三件事：

| 檢查 | 為什麼 |
|---|---|
| **畫面是不是真的拍到那個斷言** | 常見失敗是拍到 loading 態、空白頁、或滾動位置不對，agent 卻回報 PASS |
| **有沒有不該外流的東西** | email／測試帳號／內部 URL／token。密碼欄 agent-browser 會 mask，**email 不會** |
| **編號與內容是否對得上** | `C6-statistics-week-toggle.png` 裡真的有 toggle 切到「週」嗎 |

任一項不過 → 退回 Step 2 重拍，不要「先發了再說」。

## Step 3 — 寫驗收 comment（繁體中文）

```markdown
## <驗收名稱>（<情境>, <日期>）：PASS / PASS（附 N 個範圍外 WARN）/ FAIL

於 <base/commit> fresh-context 驗收：

**未登入態**
- B1 首頁：PASS。<觀察到什麼>
- B2 文章頁：PASS。…

**登入態**
- C1 登入 → header 不重整立即變會員態：PASS。點擊登入後 URL 未變，header 由「註冊/登入」變成頭像＋通知鈴。
- …

**範圍外（不列 FAIL）**
- `<某 endpoint>` 403：判讀為帳號權限層，非本次變更引入。建議另案追查。

**量測項**（移除類必附）
- `redux/<module>/`、`saga/<module>/` 目錄已不存在；四份 root reducer 無該條目
```

原則：**逐項對應 Step 1 的編號**，一項一行一結論。內文先存成截圖目錄裡的 `comment.md`，Step 4 連同圖片一次發出。

## Step 4 — 上傳截圖（★ 本 skill 的核心，其他步驟都可替代，這步不行）

### 先選路徑

```bash
gh --version | head -1                                              # 需要 2.99.0 以上
gh pr comment --help | grep -q -- '--attach' && echo attach-ok      # 以這行為準
gh api repos/<owner>/<repo> --jq .permissions.push                  # 需要 true
```

| 情況 | 走哪條 |
|---|---|
| `attach-ok` 且 push 為 `true` | **A. `gh --attach`**（預設，不開瀏覽器） |
| gh 太舊 | 請使用者更新 gh（Homebrew 是 `brew upgrade gh`），再走 A；不能更新才走 B |
| A 失敗，或 GitHub Enterprise Server | B. stock Chrome + CDP |
| Claude Code 雲端 session | A 與 B 都不能用，見下方「雲端 session」 |

不要改用外部圖床：private repo 的 staging UI、測試帳號截圖有公開曝光的風險。反過來，public repo 的附件本身就是公開的，上傳前先確認圖裡沒有不該公開的內容。

### A. `gh --attach`（預設）

在 Step 3 的 comment 檔裡，用相對路徑把圖放在對應項目旁邊，例如 `![C6 切換到週](./C6-week-toggle.png)`。路徑以 comment 檔所在目錄為準，所以 comment 檔和截圖放同一個目錄。每張圖都要各帶一個 `--attach`，gh 上傳後會把內文裡的路徑換成 `user-attachments` 網址；內文沒引用到的圖會附在最後面。

```bash
cd <截圖目錄>
gh pr comment <num> --repo <owner>/<repo> --body-file ./comment.md \
  --attach ./B1-home.png \
  --attach './C6-week-toggle.png#切換到週'
```

- `#` 後面是 alt text，含空白或 `#` 時整段加引號；不寫就用檔名
- 一次最多 50 個檔案，圖片每張上限 10 MB
- 支援 PNG、JPEG、GIF、WebP、SVG、MP4、MOV、WebM
- 用 `gh auth` 的帳號發文，所以同樣要先過 Step 2.5 的目檢，文字方向先給使用者確認
- 失敗後不要直接重跑：先照 Step 5 讀回，確認留言沒有建立，避免重複發文

官方說明：<https://docs.github.com/en/github-cli/github-cli/attaching-files-with-github-cli>

### 雲端 session

2026-12-27 在 Claude Code 雲端 session 用 gh 2.107.0 實測，兩條都被 session 的 GitHub 代理擋下，不要再試別的繞法：

- `gh pr comment --attach` 要先走 GraphQL，回 403
- 直接呼叫 REST 上傳端點 `uploads.github.com/user-attachments/assets`，回 415（代理只收 JSON）

改成把截圖交給使用者（`SendUserFile`），附上填好的 A 指令請使用者在本機執行，並在回報裡明講「圖還沒貼上 PR」。不要用本機路徑當證據結案。

### B. 備援：stock Chrome + CDP

A 不能用時才走這條。不能用 agent-browser 內建 Chromium：走 GitHub org 的 Google Workspace SSO 會被 Google 擋（「這個瀏覽器或應用程式可能有安全疑慮」），有沒有畫面都一樣。

**① 起 stock Chrome + 獨立 profile + CDP 埠**

先看是不是已經有一個在跑，有就直接接，**不要再 launch 第二個**：

```bash
curl -s --max-time 3 http://127.0.0.1:9222/json/version   # 有回 JSON 就跳到 ②
```

沒有才啟動：

```bash
open -g -na "Google Chrome" --args \
  --user-data-dir="$HOME/.agent-chrome-profile" \
  --remote-debugging-port=9222 --no-first-run \
  "https://github.com/login?return_to=<PR路徑>"
```

- `open -g` 要求 macOS 在背景開啟，不把視窗帶到前景；需要登入時請使用者自己切過去
- 使用者在這個視窗**人工登入一次**；profile 持久化，之後免重登
- ⚠️ **Chrome 136+ 禁止對「預設 profile」開 CDP** —— `--user-data-dir` 指到獨立目錄是必要的，不是可選
- 接既有的 Chrome 時：另開分頁做事、不要把視窗帶到前景、做完只關自己開的分頁，**不要結束 Chrome 行程**。結束前景 app 會讓 macOS 把前景交給別的 app，同一台機器上其他 session 的 headed 驗收會被打斷，使用者的鍵盤焦點也會被搶走

**② 接上去**

```bash
agent-browser connect 9222
```

`agent-browser` 操作的是目前的分頁。不想動到別人開著的分頁、或不能搶前景時，改用原生 CDP：對 `/json/version` 的 `webSocketDebuggerUrl` 送 `Target.createTarget {url, background: true}` 開背景分頁，之後只連那個分頁的 WebSocket。背景分頁裡不要用需要畫面更新的動作（click／fill 的可操作性檢查可能卡住），下面的步驟都用 eval 完成。

**③ 模擬人工附圖**

GitHub 的留言框有兩版，先判斷是哪一版，也順便確認已登入：

```js
JSON.stringify({
  classic: !!document.querySelector("#new_comment_field"),
  react: !!document.querySelector('textarea[placeholder="Leave a comment"]'),
  fileInputs: document.querySelectorAll('input[type="file"]').length,
  loggedIn: !!(document.querySelector('meta[name="user-login"]') || {}).content,
})
```

**③-A classic 表單**（`classic: true`）

| 目標 | selector |
|---|---|
| 新增 comment textarea | `#new_comment_field` |
| 對應的隱藏 file input | `#fc-new_comment_field` |
| 編輯既有 comment 的 file input | `#fc-issuecomment-<id>-body` |

```bash
agent-browser fill "#new_comment_field" "<Step 3 的文字>"
agent-browser upload "#fc-new_comment_field" <檔案1> <檔案2> ...
```

`upload` 到 file input 等同拖拉：GitHub 自動傳到 `user-attachments`，並把 `![...](...)` markdown **append 進 textarea**。

**③-B React 版留言框**（`react: true`、`fileInputs: 0`；2026-11 起 PR 頁是這一版）

頁面上沒有 file input，只有一顆「Paste, drop, or click to add files」按鈕。不必點它，自己造一個 input 再用合成的貼上事件把檔案交給留言框：

1. 加一個隱藏的 input：

   ```js
   (() => { const i = document.createElement("input"); i.type = "file"; i.multiple = true; i.id = "__up"; i.style.display = "none"; document.body.appendChild(i); return "ready"; })()
   ```

2. 把檔案塞進去：`agent-browser upload "#__up" <檔案1> <檔案2> ...`（原生 CDP 是 `DOM.setFileInputFiles`）。全部檔案放在同一次呼叫。
3. 對留言框送貼上事件：

   ```js
   (() => {
     const input = document.getElementById("__up");
     const ta = document.querySelector('textarea[placeholder="Leave a comment"]');
     const dt = new DataTransfer();
     for (const f of input.files) dt.items.add(f);
     ta.focus();
     ta.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
     return input.files.length;
   })()
   ```

   **paste 沒反應時改用拖放**：Chrome 159 的背景分頁實測，合成 paste、攔截 `HTMLInputElement.prototype.click`、`Page.setInterceptFileChooserDialog` 三種做法都沒有效果，也不會報錯；Playwright `connectOverCDP` 一連上就失敗（`Browser.setDownloadBehavior ... not supported`）。這時跳過步驟 1 到 3，改用原生 CDP 拖放，檔案路徑直接放進事件裡：

   ```js
   // 分頁載入後先等約 3 秒讓 React hydration 完成，否則三個事件都回 ok，textarea 卻一直是空的
   await send("Emulation.setFocusEmulationEnabled", {enabled: true});
   // 用 Runtime.evaluate 取得留言框中心座標：scrollIntoView({block: "center"}) 後讀 getBoundingClientRect()
   const data = {items: [], files: [/* 絕對路徑 */], dragOperationsMask: 1};
   for (const type of ["dragEnter", "dragOver", "drop"]) {
     await send("Input.dispatchDragEvent", {type, x, y, data});
   }
   ```

   之後一樣從步驟 4 繼續。Node 22 內建 `WebSocket`，可以直接寫 CDP client，不需要裝額外套件（2026-12-19 實測）。

4. 等上傳完（條件見下）。這一版寫進 textarea 的是 `<img width=".." height=".." alt="<檔名去副檔名>" src="https://github.com/user-attachments/assets/...">`，不是 `![]()`。
5. **文字在上傳完之後才放**：讀出 textarea 裡 alt 對 src 的對照，自己組好最終內文（Step 3 的文字加圖片；圖多時用 `<table>` 加 `<img width="190">` 排成一列四張，comment 才不會被長圖拉得很長），再寫回去。React 受控元件直接設 `ta.value` 不會生效，要用原生 setter 再觸發 `input`：

   ```js
   (() => {
     const ta = document.querySelector('textarea[placeholder="Leave a comment"]');
     Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, BODY);
     ta.dispatchEvent(new Event("input", { bubbles: true }));
     return ta.value.length;
   })()
   ```

6. 送出：頁面上文字剛好是 `Comment` 的 button 應該只有一顆（旁邊另有 `Close pull request`），確認只有一顆且不是 disabled 再 `.click()`。送出後 textarea 會清空。

> 實測紀錄（2026-11-19）：以原生 CDP 的背景分頁照上面步驟一次上傳 14 張成功。只想拿圖片網址、留言改用 `gh pr comment --body-file` 發的話，離開前要清空 textarea，否則 GitHub 會把那串圖片標記存成草稿。

**送出前必等上傳完**（classic 與 React 兩版都一樣）——eval 檢查 textarea value：

- `Uploading` 佔位字串數量歸零
- `user-attachments` 連結數 **=** 檔案數

兩者都成立才可送出。classic 表單的送出鈕同樣用 eval `btn.click()`（form 內找 textContent 為 `Comment` 的 button）。

⚠️ **附件會以使用者本人身分發文**（session 是他的）——文字方向要先給使用者確認過，圖要先過 Step 2.5 的目檢。

## Step 5 — 驗證落地（不可省）

```bash
gh pr view <num> --json comments --jq '.comments[-1].body' | grep -c "user-attachments"
```

數字要等於上傳的檔案數。**不要用「沒有報錯」當成功**——沒有壞消息不是好消息（`git status` 空輸出同理，可能是已 commit，也可能是被 ignore）。

同時把截圖清單與判定寫進知識庫 session 檔，標明證據路徑為**本機限定**。
讀回成功後，有 profile 時先比對 `git rev-parse <PR branch>` 與開拍時記下的 head：相同才寫驗收 receipt `E receipt acceptance --repo . --pr <num> --attachments <檔案數>`；不同代表截圖後該 branch 又有 commit，重驗變更後的畫面，或在 comment 明講截圖對應的 head 且不寫 receipt（receipt 綁的是註冊表中該 PR branch 寫入當下的本機 ref）。

## 不重造的既有資源

- 設計稿對齊（Figma vs local）：`/figma-verify`——與本 skill 分工：figma-verify 比「有沒有照設計做」，本 skill 證「PR 上的東西真的動起來」
- 事實查核：`/evidence-gate`（comment 定稿前過一次）
- live 狀態查驗：`/verify-live-state`
- 開／更新 PR 本身：`/pr`（其 Step 5.5 會判定是否需要跑本 skill）
