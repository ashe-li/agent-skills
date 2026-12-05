---
name: blast-radius
description: 改共用元件、shared API／hook／util 之前，或看到不信任的小 diff 時，找出改動在 diff 之外會弄壞什麼，並用實跑程式證明「它安全所依賴的那一個事實」。觸發語：「改共用元件」「這個改動會影響哪裡」「blast radius」「what could this break」「改 shared API／hook／util 前」。
allowed-tools: Bash, Read, Grep, Glob, Write, Agent
---

# blast-radius — 改動會在別處弄壞什麼

在上線前找出改動在別處的破壞。列出 caller 不是重點，grep 一秒就有；重點是 grep 看不到的破壞。

分工：這是 `verify-change` 之前的步驟（先知道該驗什麼），產出的證據與分級可直接餵給 `evidence-gate` 當宣稱的證據。

## 不要相信自己的書面分析

聽起來合理的 blast-radius 文章沒有價值，真假都讀起來可信。所以不要交長篇分析：找出整個結論所依賴的一兩個事實，用實跑程式證明。

### 證據分級

對每個「安全所依賴的事實」，在合理成本內盡量往下走，並說明停在哪一級：

1. 我說的。單獨使用沒有價值。
2. 我指出那一行。真實的 `file:line`，或函式庫自己的原始碼。
3. 我走過失敗路徑並證明到不了。逐步推演壞情況不成立。
4. 我實跑過。一支 script 或測試呼叫真實程式，判斷錯了會大聲失敗。
5. 我在 running app 重現。

第 4 級通常只要一支小 script，引入 app 實際使用的同一版函式庫，呼叫你擔心的那個函式。

## Step 1: 讀改動

diff、新增／修改／刪除的 symbol、行為差異，包含 diff 沒明講的部分。拉 PR 與其 commits。

## Step 2: 找出那一個事實

多數看似危險的改動，安全只因為一個事實（例如「這個呼叫只丟掉已失效的 cache entry，不做別的」）。找到並證明，大部分風險就一次排除；時間花在這裡，不要列一長串「可能」。

## Step 3: 看 grep 停下的地方

讀所呼叫函式庫的原始碼，確認 pinned version 與本地 patch；釐清執行時序（microtask、unmount 與 teardown、React 與 Solid 差異）；追 symbol 搜尋抓不到的路徑：API 回傳的 JSON、DB 欄位、wire format、讀同一份位元組的另一種語言、feature flag、三層以外的下游。

## Step 4: 誠實評估每個風險

給出真實的發生機率與代價。確認的風險與「查過已排除」的分開列。引用真實 `file:line`；搜尋找不到也是答案；不得編造 caller 或 API。

## Step 5: 證明那一個事實

寫一支實跑真實程式的 script 或測試，執行並貼出結果。存 `.verification/YYYY-MM-DD/`。最小骨架（以 Node 專案為例，換成 app 實際用的語言與同一版函式庫）：

```bash
mkdir -p .verification/$(date +%F)/blast-radius
cat > .verification/$(date +%F)/blast-radius/prove.mjs <<'JS'
// 呼叫你擔心的那個函式；事實不成立時以非 0 結束
import { target } from "../../../src/path/to/module.js";
const result = target(/* 會觸發壞情況的輸入 */);
if (!/* 安全所依賴的事實 */ true) { console.error("FACT VIOLATED", result); process.exit(1); }
console.log("FACT HOLDS", result);
JS
node .verification/$(date +%F)/blast-radius/prove.mjs; echo "exit=$?"
```

## Step 6: 大型或廣泛的改動

用 Agent tool 派多個 model（`model` 參數 sonnet／opus）各自獨立回答同一問題再合併；不同 model 抓到不同的真實 bug。

## 交付格式

- **它做了什麼**：改了什麼，包含不明顯的部分。
- **安全所依賴的那一個事實**：陳述它，標明證據停在第幾級並附證明；證明不了就寫「未證明」。
- **風險**：每項寫怎麼壞、`file:line`、機率與嚴重度、如何檢查；重要的附證明輸出。
- **已排除**：查過什麼、為何沒問題。
- **合併前**：能抓到真 bug 的最便宜測試或重現，包含你寫的 script。

引用真實程式碼；對外貼出前去除私有資訊。結論先出（最多 5 行），使用者說「展開」才給細節。

來源：移植自 https://github.com/cursor/plugins pstack/skills/blast-radius（a19705b，2026-12-05），已改寫。
