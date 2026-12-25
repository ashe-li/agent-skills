---
name: notion-report
description: 把工作成果寫回 Notion 頁面 — 優先走 Notion 連接器（MCP，免 token、不開瀏覽器），其次官方 REST API，都沒有時退回 playwright-cli 沿用既有登入 session，依收件對象（PM／設計／營運／工程，未指定時以 AskUserQuestion 詢問、可多選）自動調整內容深度與用詞，寫入前一律 dry-run 過目、寫入後讀回驗證；連接器與 browser 路徑可附本機截圖。觸發：「把這次結果記到 Notion」「同步進度給 PM」「更新這張票的狀態」「寫個交付摘要給設計」，或 /notion-report <Notion URL>。
allowed-tools: Bash, Read, Write, Edit, Grep, Glob, AskUserQuestion, ToolSearch, mcp__claude_ai_Notion__notion-fetch, mcp__claude_ai_Notion__notion-get-comments
argument-hint: <Notion URL> [--to pm|design|ops|eng（可逗號分隔多選）] [--mode append|comment] [--via connector|api|browser] [--dry-run]
---

# /notion-report — 把成果寫回 Notion

`/notion-plan` 的反向：那個是**從** Notion 讀需求進來，這個是**往** Notion 寫結果出去。

## 三條寫入路徑

| 路徑 | 何時用 | 代價 | 前提 |
|---|---|---|---|
| **連接器**（優先） | 環境裡有 Notion MCP 連接器 | 不開瀏覽器、免 token；append、留言、附圖、表格都支援 | 連線帳號對該頁有編輯（或留言）權限 |
| **API** | 沒有連接器，但有 Notion integration token | 不開瀏覽器、不注入 snapshot、幾乎不吃 context | 需自建 internal integration，**且該頁面要加進 Connections** |
| **browser**（退路） | 沒有連接器，也沒有 token | 要開瀏覽器，較慢且吃一些 context | 沿用 `/notion-plan` 建立的 `~/.playwright-cli/notion-profile` 登入 session |

**自動選路**：有連接器就走連接器；沒有時 `NOTION_TOKEN` 有值走 API，沒有走 browser。
`--via connector|api|browser` 可強制指定。

> **換路只能發生在寫入之前。** 一旦送出過寫入，不管看起來成功還是失敗，都先做 Step 5 讀回。
> 確認沒寫進去時，只能用同一條路重送一次；仍不成功或狀態不明就停下回報，不換路，否則很容易寫成兩份。

> 公司型 workspace 常需管理員核准才能建 integration，所以 **browser 路徑不是次等品，
> 而是沒有連接器時很多人的唯一可行路徑**。三條路的 Step 1～3（定對象、組稿、dry-run）完全共用，
> 只有 Step 4 的寫入動作不同。

## 設定

### 走連接器：沿用既有連線，不需設定

在 Claude 的連接器設定裡連上 Notion 即可。寫入會以**連線的那個人本人**的名義留在編輯歷史與留言上。

### 走 API：需一次性建立 integration（可選）

Notion API 需要 internal integration token，**必須由使用者本人建立**，Claude 無法代勞。

> **權限門檻（2026-08-27 查官方文件確認）**：
> **只有 workspace owner 能建立 internal integration。** Notion 官方明文：
> 「Only Workspace owners will be able to access the `Connections` tab and create integrations.」
> 一般 member 連 Connections 分頁都進不去。
>
> 把頁面加進 Connections 則需要對該頁有 **Full access**——不是 Can edit 就夠。
> 官方說明：加連線時的頁面選擇器「only displays pages or databases to which a
> user has full access」。
>
> Enterprise 方案另可由 owner 限制成員能安裝哪些 connection，或設成
> 「Connection owners only」讓成員完全不能自行掛頁面。
>
> **結論：多數人沒有這個權限。** 沒有連接器、又不確定自己是不是 workspace owner 時，
> 不要花時間試——直接走 browser。

1. 到 <https://www.notion.so/my-integrations> → New integration → 選 workspace → 建立
2. 複製 Internal Integration Secret（`ntn_` 開頭）
3. 存檔並鎖權限：

```bash
mkdir -p ~/.config/notion && chmod 700 ~/.config/notion
# 貼上 token 後 Ctrl-D（不要用 echo，避免進入 shell history）
cat > ~/.config/notion/token && chmod 600 ~/.config/notion/token
```

4. **把目標頁面分享給 integration**（最常被漏掉的一步）：
   Notion 頁面右上 `···` → `Connections` → 加入該 integration。
   沒做這步 API 會回 `object_not_found`，看起來像 URL 錯，其實是權限沒開。

載入（每次執行前）：

```bash
export NOTION_TOKEN="$(tr -d '[:space:]' < ~/.config/notion/token)"
```

> **紅線：永不輸出 token 值。** 不 echo、不寫進報告、不放進指令參數
> （參數會進 shell history 與 process list）。一律走環境變數。

### 走 browser：沿用既有登入，通常不需設定

`/notion-plan` 已建立 persistent profile `~/.playwright-cli/notion-profile`。
只要那個 session 還有效就能直接寫，不需要 token、不需要管理員核准。

session 過期時（Step 0 會偵測到）重新登入一次：

```bash
playwright-cli -s=notion close
# 使用者要在視窗裡登入，所以這一則指令允許開視窗；開之前先告訴使用者
HEADED_OK="使用者登入 Notion" playwright-cli -s=notion open "https://www.notion.com/login" \
  --profile ~/.playwright-cli/notion-profile --headed
# 使用者手動完成登入後，profile 會保存，之後不必再登
```

## Step 0：前置檢查與選路

```bash
API=~/.claude/skills/notion-report/scripts/notion_api.py
BROWSER=~/.claude/skills/notion-report/scripts/notion_browser.py
export NOTION_TOKEN="$(tr -d '[:space:]' < ~/.config/notion/token 2>/dev/null)"
```

先看有沒有連接器（下一段）；沒有時 `NOTION_TOKEN` 非空 → 走 API，空 → 走 browser。
使用者用 `--via` 指定則以他為準：指定的路徑不能用時，停下說明原因並問他要不要換路，不自動改走。
以下各表的「改走」都只適用於自動選路。

### 連接器路徑前置檢查

工具名稱的前綴依安裝方式而異（claude.ai 連接器是 `mcp__claude_ai_Notion__`），以下只寫後半段。
工具可能是延遲載入，不在清單上時先用 ToolSearch 搜 `notion update page`，搜不到才算沒有連接器。

1. `notion-fetch` 讀目標頁，`id` 帶從 URL 抽出的 **32 碼 pageId**，不要帶原始 URL
   （`www.notion.com/...` 格式會被拒絕，2026-12-22 實測）。query 有 `p` 參數（側邊預覽）時以 `p` 為 pageId；
   只有 `v` 沒有 `p` 是資料庫檢視，不是可寫入的頁面，停下請使用者給頁面網址。
2. 核對 `title` 是預期的頁面，並記下目前內容最後幾行，Step 5 要對照。

| 症狀 | 處置 |
|---|---|
| 找不到工具、未授權、`object_not_found` | 改走 API 或 browser 路徑，不要卡住 |
| `title` 不符 | 停止，向使用者確認是否找錯頁面 |

讀得到不代表寫得進去：連接器沒有預先檢查編輯權限的方法，權限不足會在 Step 4 回錯誤。

### API 路徑前置檢查

```bash
python3 "$API" probe "<notion_url>"
```

預期輸出頁面標題、`archived: False`、既有 block 數。

| 症狀 | 意義 | 處置 |
|---|---|---|
| `NOTION_TOKEN 未設定` | 沒建 integration | **改走 browser 路徑**，不要卡住 |
| `unauthorized` | token 無效／已撤銷 | 請使用者重新產生，或改走 browser |
| `object_not_found` | **頁面沒分享給 integration**（不是 URL 錯） | 請使用者做設定第 4 步，或改走 browser |
| `archived: True` | 頁面在垃圾桶 | 停止，向使用者確認是否找錯頁面 |

### browser 路徑前置檢查

```bash
playwright-cli -s=notion close        # 清掉可能殘留的 session
playwright-cli -s=notion open "<notion_url>" --profile ~/.playwright-cli/notion-profile

# 等 Notion 的 CSR 內容真的畫出來，不要用固定 sleep
playwright-cli -s=notion eval '() => new Promise((res, rej) => { const t = Date.now(); const c = () => { if (document.querySelector(".notion-page-content") || document.querySelector("[data-content-editable-root=\"true\"]")) return res("loaded"); if (Date.now() - t > 20000) return rej("timeout"); setTimeout(c, 500); }; c(); })'

playwright-cli -s=notion eval "$(python3 "$BROWSER" probe-js)"
```

`probe-js` 回傳 JSON，逐欄判讀：

| 欄位 | 期望 | 不符時 |
|---|---|---|
| `ok` | `true` | 見下面各欄 |
| `loginRedirect` | `false` | `true` = session 過期，依上面「走 browser」重新登入 |
| `editables` | `> 0` | `0` = **對該頁沒有編輯權限**，停止並告知使用者 |
| `blocks` | 合理數字 | `0` 多半是還沒載完，重跑等待那一步 |
| `title` / `tailText` | 與預期頁面相符 | 不符 = 開錯頁，停止 |

`editables: 0` 要當成硬停止條件——那代表帳號只有 view 權限，
硬寫下去不會成功，卻可能在頁面上留下半截操作。

## Step 1：確定收件對象

**這一步不可省略。**同一份工作寫給不同人，該留下的內容完全不同。

使用者已用 `--to` 指定就直接採用。**沒指定時一律用 `AskUserQuestion` 問，不要自行推測**——
從對話脈絡猜對象很容易猜錯（同一個修復，你以為要給工程存查，其實是要給 PM 交代進度），
而寫進共用頁面的東西不好撤回。照下面這題問，不要每次自己重編選項：

```javascript
AskUserQuestion({ questions: [{
  question: "這份要寫給誰看？決定內容深度與用詞。",
  header: "收件對象",
  multiSelect: true,
  options: [
    { label: "PM / 專案經理",
      description: "結論、對時程的影響、風險、需要他裁決的事項、待辦歸屬。不寫技術根因與指令。" },
    { label: "設計師",
      description: "視覺／互動有什麼變化、before-after、哪些點需要設計決策、走查連結。不寫後端架構與監控數字。" },
    { label: "營運 / 客服",
      description: "使用者可感知的變化、對外怎麼說、要不要公告、客訴應對。不寫內部代號、PR 編號、技術術語。" },
    { label: "工程團隊",
      description: "根因、變更內容、驗證證據、回滾方式、後續技術債。細節照留。" },
  ],
}] })
```

`multiSelect: true` 是刻意的——一張票常常同時要交代給 PM 和設計。
**選了多個對象時，每個對象各自成一個獨立區段**（`### 給 PM`、`### 給設計`），
各自套用自己那一列的規則；**不要合併成一段共用文字**，那會讓每個人都讀到一半跟自己無關的內容，
「刻意不寫」的紀律也跟著失效。

同理，`--mode` 沒指定時預設 `append`，不需要問；
只有在使用者說「不要動到頁面內容」「留個言就好」時才切 `comment`。

| `--to` | 對象 | 他要的是 | 刻意不寫 |
|---|---|---|---|
| `pm` | 專案經理 / PM | 結論、對時程的影響、風險、**需要他裁決的事項**、待辦歸屬 | 技術根因、指令、堆疊細節 |
| `design` | 設計師 | 視覺／互動有什麼變化、before-after、**哪些點需要設計決策**、走查連結 | 後端架構、監控數字 |
| `ops` | 營運 / 客服 | 使用者可感知的變化、**對外怎麼說**、要不要公告、客訴應對話術、影響範圍與時間 | 內部代號、PR 編號、技術術語 |
| `eng` | 工程團隊 | 根因、變更內容、驗證方式與證據、**回滾方式**、後續技術債 | — （細節照留） |

寫作規則（全對象共用）：

- **繁體中文（台灣用語）**；技術術語保留英文原詞，不硬翻
- **結論先行**：第一段就講結果，不要把結論埋在敘事後面
- 對 `pm` / `ops` / `design`：技術細節過於複雜時，先給白話類比再展開
- **對外文件禁用「白話版」「人話版」這類標籤**
- 需要對方動作的事項獨立成段，標明**是誰、要做什麼**，不要混在敘述裡

## Step 2：組稿

寫成 Markdown 暫存檔（不要直接手刻 Notion block JSON，容易出錯）：

```bash
mkdir -p .verification/$(date +%F)/notion-report
DRAFT=.verification/$(date +%F)/notion-report/draft.md
```

支援的 Markdown 子集：`##`／`###` 標題、`-` 項目、`1.` 編號、`> callout`、
```` ``` ```` code block、`---` 分隔線、行內 `**粗體**`／`` `code` ``／`[文字](url)`。

> `> 文字` 在連接器路徑會成為一般引用區塊，不是 callout。

> **表格只有連接器路徑支援**（一般的 `| a | b |` 語法）。API 與 browser 路徑不支援，
> 要呈現對照資料請改用項目列表（`- 指標：before → after`）。

> **圖片**：Markdown 草稿裡不要寫 `![]()`。連接器與 browser 路徑可以把本機圖片上傳成 image block
> （Step 4 A、C 的「附圖」）；API 路徑目前不支援附圖。要附圖時，草稿最後放一段小標加編號清單
> 當圖說（`1. 深色：個人資料`…），圖片會依序接在它後面。別的服務上需要登入才看得到的
> 圖片網址（例如 GitHub 私有 repo 的附件）Notion 抓不到，不要拿來當外部圖片嵌入。

建議骨架（依對象調整深度）：

單一對象：

```markdown
## <YYYY-MM-DD> <一句話標題>（給 <對象>）

**結論**：<一句話講完結果>

### 影響
- <對他而言重要的變化>

### 需要你確認 / 待辦
- <對象>：<具體動作>

### 證據
- [<連結名>](<url>)

---
> 由 Claude Code 於 <時間> 寫入 · 來源：<PR / report 路徑>
```

多個對象（Step 1 複選）：**共用一個結論，之後各自分區**，不要把不同對象的內容混在同一段。

```markdown
## <YYYY-MM-DD> <一句話標題>

**結論**：<一句話講完結果，這句所有人都該看>

### 給 PM
- <時程影響 / 待裁決事項>

### 給設計
- <視覺互動變化 / 待設計決策點>

---
> 由 Claude Code 於 <時間> 寫入 · 來源：<PR / report 路徑>
```

**寫入前自我檢查**（每一項都要過）：

- [ ] 沒有任何 secret（API key / token / password / JWT / 內部 IP）
- [ ] 沒有他人的個資或信箱
- [ ] 對 `ops` 版本：沒有內部代號、PR 編號、服務名
- [ ] 所有數字都有出處，沒有記憶推測值
- [ ] 連結真的打得開

## Step 3：dry-run 過目（強制關卡）

**Notion 頁面通常是團隊共用的，寫入對同事即時可見且不易撤回**，
所以無論使用者授權與否，一律先預覽再送出。

```bash
cat "$DRAFT"                         # 給使用者看實際文字（每條路徑都要）
python3 "$API" render "$DRAFT"       # 僅 API 路徑：印出 block JSON 與數量，不送出
```

把草稿內容貼給使用者過目，並明確說出「這會 append 到 `<頁面標題>` 的末端」——
頁面標題用 Step 0 `notion-fetch` / `probe` / `probe-js` 拿到的那個，不要用 URL 代稱。
使用者說可以才進 Step 4。帶 `--dry-run` 時到此為止，不執行寫入。

## Step 4：寫入

### A. 連接器路徑

**頁面上只准有下面兩種寫入動作**（附圖用的 `notion-create-file-upload` 只建立上傳空間，圖片仍以 `insert_content` 放進頁面）。同一個 `notion-update-page` 工具也能取代或刪除內容，所以要寫死：
不用 `replace_content`、`update_content`、`update_properties`、`apply_template`，
不帶 `allow_deleting_content`，不呼叫刪除或搬移類工具。這些寫入工具刻意不放進 `allowed-tools`，
每次呼叫都要經過權限確認。

`mode=append`（預設）：`notion-update-page`

```json
{
  "page_id": "<pageId>",
  "command": "insert_content",
  "position": { "type": "end" },
  "content": "<草稿全文>",
  "allow_async": false
}
```

`allow_async: false` 是為了讓 Step 5 能立刻讀回。仍然回傳 `async_task` 時，用 `notion-get-async-task`
等到 `succeeded` 再讀回；`failed` 也要先讀回確認，不要直接重送。

`mode=comment`：`notion-create-comment`，帶 `page_id` 與 `markdown`。留言支援粗體、行內 code、連結，
標題、清單、表格會變成純文字，稿子請寫成段落。

草稿裡不要主動加 user mention，那會通知到人；使用者點名要通知誰時才加。

**附圖（選用，文字驗證過後才做）**

只用於 `mode=append`。圖片會改動頁面內容，`mode=comment` 時不附圖；使用者想附就先問他要不要改用 append。

1. 截圖先由主對話看過，再列給使用者確認要傳哪幾張：有沒有拍到該拍的畫面、有沒有不該外流的帳號資料。
   確認前不上傳。
2. 每張圖呼叫 `notion-create-file-upload`（帶 `filename`，單檔上限 20 MiB）拿到上傳網址與 `upload_headers`。
3. 用 `curl` 以 multipart 的 `file` 欄位上傳。`upload_headers` 裡是短效 token，用 Write 工具填進權限 600 的
   設定檔，再以 `curl -K` 帶入，用完刪掉。不要用 heredoc 或 echo 寫（token 會進指令內容），也不要寫進報告：

   ```bash
   # 在 scratchpad 或 mktemp -d 的目錄裡執行；cfg 內容為 url = "..." 與 header = "authorization: ..."
   (umask 077; : > cfg)      # 先建好權限 600 的空檔，再用 Read＋Write 填入
   curl -sS -K cfg -F "file=@shot.png;type=image/png"; rm -f cfg
   ```

4. 回傳 `"status":"uploaded"` 後，用一次 `insert_content`（同樣帶 `position: {"type": "end"}`、`allow_async: false`）插入，多張圖依順序各佔一個區塊、中間空一行：
   `<image source="file-upload://<id>">圖說</image>`。上傳後要盡快放進頁面，逾時未使用的上傳會失效。

### B. API 路徑

`mode=append`（預設）——在頁面末端追加區塊，既有內容完全不動：

```bash
python3 "$API" append "<notion_url>" "$DRAFT"
```

`mode=comment`——發成頁面 comment，侵入性最低但只支援純文字：

```bash
python3 "$API" comment "<notion_url>" "$DRAFT"
```

> comment 模式會把 Markdown 標記原樣送出（Notion comment 不解析 Markdown），
> 所以 comment 用的稿子請寫成不含 `##`／`-` 的純文字段落。

### C. browser 路徑

沿用 Step 0 已開好的 session（**不要重開，重開會回到頁面頂端**）：

```bash
playwright-cli -s=notion eval "$(python3 "$BROWSER" insert-js "$DRAFT")"
```

回傳 JSON 的判讀：

- `FAIL: ...` → 照訊息處理，多半是頁面沒載完或無編輯權限
- `dispatched: true` → 事件送出了。**這不代表寫入成功，也不代表失敗。**
- `blocksBefore` → 記下這個數字，Step 5 要拿它跟寫入後的 block 數比對
- `preventDefaultCalled` → **純事實記錄，不是成功訊號，不要拿它下判斷**

> **實測紀錄（2026-08-27 首次端到端執行）**：`preventDefaultCalled: false`
> 但內容其實**完全寫入成功**（block 數 8 → 50，型別轉換全正確）。
> Notion 的貼上處理器不走 `preventDefault`，所以 `dispatchEvent` 的回傳值
> 對這個編輯器沒有判別力。**唯一權威的成功判定是 Step 5 的讀回驗證。**
>
> 當時若把它當失敗訊號而重試，就會寫進去兩份——這正是紅線第 7 條
> 「寫入失敗預設不重試，先驗證實際狀態」存在的理由。

> **為什麼用 synthetic paste 而不是逐字打字**：Notion 的貼上處理器會把 text/plain
> 的 Markdown 直接解析成對應 block（標題、清單、code block 都認得）。逐字打字則要
> 依賴即時 Markdown 快捷鍵，遇到清單換行、離開 code block 要額外送 Escape／Backspace，
> 狀態機容易走歪。paste 是一次性、原子的，且我們自建 `DataTransfer`，
> **不碰系統剪貼簿也不需要 clipboard 權限**。

browser 路徑**不支援 `mode=comment`**（Notion 的 comment 介面需要多步互動，
不值得為它維護一條脆弱的 UI 流程）。使用者指定 comment 又只有 browser 可用（沒有連接器也沒有 token）時，
說明限制並問他要不要改用 append。

寫完讓 Notion 有時間送出：

```bash
playwright-cli -s=notion eval '() => new Promise(r => setTimeout(() => r("waited"), 2500))'
```

**附圖（選用，文字驗證過後才做）**

先照 Step 5 確認文字已寫入，再傳圖。圖片的內容會整個放進指令參數，所以**一張一次 eval**
暫存到頁面，最後**一次貼上**——分次貼的話每張都插在同一個區塊後面，順序會反過來：

```bash
i=0
for f in <圖1> <圖2> <圖3>; do
  playwright-cli -s=notion eval "$(python3 "$BROWSER" stash-image-js "$f" $i)"
  i=$((i+1))
done
# 第二個參數是防呆：最後一個可編輯區塊必須包含這段字（用草稿最後一行），否則不貼
playwright-cli -s=notion eval "$(python3 "$BROWSER" paste-images-js 3 "<草稿最後一行的一段字>")"
playwright-cli -s=notion eval '() => new Promise(r => setTimeout(() => r("waited"), 12000))'
```

- 單張上限 600 KB（`stash-image-js` 超過會直接拒絕）；整頁長截圖先縮圖或裁切。
- `stash-image-js` 回 `stashed: n`；`paste-images-js` 回 `FAIL: ...` 時頁面沒有被動到，照訊息修正後再貼。
- 回 `dispatched: true` 同樣**不是成功訊號**，用 Step 5 的 `scan-js` 看 `images`。
- 暫存放在頁面記憶體裡，重新載入就沒了；中途重載要從第一張重新 stash。
- 截圖先由主對話看過：有沒有拍到該拍的畫面、有沒有不該外流的帳號資料。

**寫入前先看頁面現況**：共用頁面隨時可能被人改過（標題、區塊都可能變）。距離上次讀頁面
已有一段時間、或這是同一頁的第二次寫入時，先重跑 `probe-js`，必要時用 `scan-js` 讀全頁，
不要照自己上次寫完的樣子假設。

## Step 5：讀回驗證（不可省略）

寫完不能只憑 API 回 200 或 paste 事件被接走就宣稱完成——沿用既有紀律：**write-then-verify**。

連接器路徑：工具說明寫著更新沒有警告就不必再讀，本 skill 仍以這一步為準。

`mode=comment`：呼叫 `notion-get-comments`（不要用 `notion-fetch`，它只附留言預覽，會誤判成沒寫進去）。
`shown-count` 小於 `total-count` 或有 `next-cursor` 時要讀完全部再數。剛寫的那則**剛好出現一次**、內文完整，才算過。

`mode=append`（附圖後再做一次）：呼叫 `notion-fetch`，四項全中才算過：

1. 草稿標題那一行在頁面上**剛好出現一次**
2. Step 0 記下的原有末段仍在，而且排在新內容前面
3. 標題、清單、表格、code block 讀回來仍是原本的結構，沒有變成一整段純文字
4. 有附圖時，`<image>` 的數量與順序和上傳的一致

API 路徑：

```bash
python3 "$API" readback "<notion_url>" 15
```

browser 路徑（挑草稿裡一段夠獨特的字串當 needle，例如標題那一行）：

```bash
playwright-cli -s=notion eval "$(python3 "$BROWSER" verify-js "<草稿標題那一行>")"
```

**這一步是 browser 路徑唯一的成功判定，Step 4 的回傳值都不算數。** 三項全中才算過：

> **長頁面改用 `scan-js`。** Notion 只畫畫面附近的區塊，`verify-js` 讀的是單次 `innerText`，
> 頁面一長 `totalChars` 會小得不合理（實測 60 個區塊的頁面只回 398 字），目標字串不在
> 畫面附近時還會回 `found: false`。`scan-js` 會分段捲動、以 block id 去重後累計：
>
> ```bash
> playwright-cli -s=notion eval "$(python3 "$BROWSER" scan-js "<草稿標題那一行>")"
> ```
>
> 看 `total`（區塊總數，對照寫入前）、`types`（型別分佈）、`occurrences`（應為 1）、
> `tail`（最後幾個區塊）。有附圖時再看 `images`：張數要等於上傳數，每一格是
> `寬x高`（對照來源檔確認順序），出現 `loading` 就等幾秒重掃。最後**重新載入頁面再掃一次**，
> 確認內容真的存進去了，而不是只在這個分頁裡。

1. `found: true`
2. **`occurrences: 1`**——大於 1 代表送出了兩次（常見於誤判失敗後重試），
   要告知使用者並請他手動刪掉重複的那份，不要自己再操作頁面去刪
3. block 數比 Step 4 的 `blocksBefore` 明顯增加

想再確認排版有正確解析（而不是整段變成一坨純文字），數一下 block 型別分佈：

```bash
playwright-cli -s=notion eval '() => { const c = document.querySelector(".notion-page-content") || document.querySelector("[data-content-editable-root=\"true\"]"); const counts = {}; [...c.querySelectorAll("[data-block-id]")].forEach(b => { const cl = [...b.classList].find(x => x.startsWith("notion-") && x.endsWith("-block")) || "other"; counts[cl] = (counts[cl] || 0) + 1; }); return JSON.stringify(counts); }'
```

看到 `notion-header-block` / `notion-bulleted_list-block` / `notion-divider-block`
等型別就代表 Markdown 有被解析；若幾乎全是 `notion-text-block`，代表被當純文字貼進去了。

確認最後幾個 block 就是剛寫入的內容、順序正確、沒有重複送出。
把 readback 輸出存進 `.verification/<date>/notion-report/readback.txt` 當證據。

回報給使用者時附上：頁面標題、寫入的 block 數、頁面 URL。

## 失敗處置

| 情況 | 處置 |
|---|---|
| （連接器）權限錯誤 | 帳號對該頁沒有編輯權限。停止並告知使用者，不要換路繞過：browser 路徑用的可能是同一個人的登入 |
| （連接器）逾時或回應不明 | 先照 Step 5 對應的模式讀回（append 用 `notion-fetch`，comment 用 `notion-get-comments`），確認沒寫進去才重送一次 |
| append 中途失敗（分批送出時） | **不要重跑整份**，先 `readback` 看已寫入多少，只補剩下的 |
| 寫錯內容 | API 無法整段復原，告知使用者需在 Notion 手動刪除該區塊，並附上要刪的標題 |
| 頁面很長導致 readback 看不到 | 正常，`readback` 只印最後 n 個；用 `probe` 對照 block 總數變化 |
| `validation_error` 提到 rich_text 長度 | 單段超過 2000 字，腳本會自動切段；若仍失敗代表單一 block 內容過長，拆成多段 |
| **（browser）Step 4 看起來像失敗** | **先做 Step 5 確認實際狀態再說**——實測過「訊號說失敗、其實寫入成功」。盲目重試是這條路徑最容易造成重複寫入的原因 |
| （browser）`editables: 0` | 帳號對該頁只有 view 權限。停止，不要嘗試繞道 |
| （browser）`loginRedirect: true` | profile session 過期，依「走 browser」段落重新登入一次 |
| （browser）內容進去了但排版跑掉 | Notion 貼上解析與 Markdown 有落差。**不要在頁面上手動修**，改草稿後請使用者刪掉舊的重寫一次 |
| （browser）中途瀏覽器被關掉 | Step 5 verify 確認寫入了多少；`occurrences` >1 表示重複，請使用者手動刪 |
| （browser）`playwright-cli` 指令卡住不回 | 把一長串指令拆成各自有逾時的短指令。卡住就 `playwright-cli -s=notion close` 再重開，**先 `scan-js` 讀回**，確認頁面現況後才決定要不要重做，不要直接重試寫入 |
| （browser）`images` 張數不對或有 `loading` | 等幾秒重掃；仍不對就停下回報張數與已上傳的那幾張，不要整批重貼（會重複） |
| （browser）`stash-image-js` 說超過上限 | 先縮圖或裁切到 600 KB 以內，不要改腳本的上限（那是指令參數長度的限制） |

## 紅線

1. **永不輸出 token 值**：API token 一律走 `NOTION_TOKEN` 環境變數，連接器附圖的短效上傳 token 只放暫存設定檔。
2. **永不寫入 secrets 或個資**到 Notion——那是團隊共用且會被索引的空間。
3. **不刪除、不覆寫既有內容。** 本 skill 只做 append 與 comment；
   要修改既有區塊請人工處理，不要用連接器、API 或瀏覽器代改別人寫的東西。
4. **共用頁面的寫入視為對外動作**，一律經 Step 3 過目才送出。
5. 目標頁面歸屬不明時先問使用者，不要憑 URL 自行判斷可不可以寫。
6. **browser 路徑只做 Step 0／4／5 所列的那幾個 eval，不要即興操作頁面。**
   那是使用者本人的登入 session，在上面做的每個動作都以他的名義留在編輯歷史裡。
7. **寫入失敗時預設不重試。** 先驗證實際狀態——重複寫入比沒寫入更難收拾。
