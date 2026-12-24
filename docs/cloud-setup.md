# 在雲端工作階段使用 agent-skills

雲端工作階段（cloud session）從 repo 的全新 clone 開始，讀不到你電腦上的 `~/.claude/skills/`（[官方說明](https://code.claude.com/docs/en/cloud-environments)）。用環境的 Setup script 安裝一次，所有 repo 就共用同一份，不必在每個 repo 各放一份副本。

## 設定

1. 開啟雲端環境設定，選 **Setup script**。請用自己的環境，不要改團隊共用的環境。
2. 貼上：

   ```bash
   #!/bin/bash
   git clone -q --depth 1 https://github.com/ashe-li/agent-skills "$HOME/Documents/agent-skills" || true
   bash "$HOME/Documents/agent-skills/scripts/cloud-setup.sh" || true
   ```

3. 存檔，開一個新的工作階段。

Setup script 用 root 執行，會跑 `main` 上的內容。想固定版本，把 clone 加上 `--branch <tag>`，並在第二行前面加上 `AGENT_SKILLS_REF=<tag>`。

已經開著的工作階段不會套用新設定。需要立刻使用時，在 session 裡執行同樣兩行。

## 它做了什麼

| 項目 | 結果 |
|---|---|
| 完整 checkout | `~/Documents/agent-skills`，引擎 `scripts/` 與 `agents/` 都在 |
| 每支技能 | symlink 到 `~/.claude/skills/<name>` |
| 資安規則 | symlink 到 `~/.claude/claude-security-guidance.md` 與 `~/.claude/security-patterns.json` |

已經有同名檔案時保留原樣並印出 `SKIP`。任何失敗都只印 `WARN`，不會讓 session 起不來。

## 確認有效

在新的工作階段輸入 `/verify-change`，應該會載入這份技能，並印出「未設定知識來源」後，從 repo 的 CI 推出檢查清單。也可以執行：

```bash
ls -l ~/.claude/skills/verify-change
```

## 限制

- **知識庫不在雲端**：本機知識庫的 repo profile 讀不到，`/verify-change` 走「沒有 profile 時」的流程，沒有 `PASS` receipt。
- **不裝 hook 與外掛**：`docs/hooks-setup.md` 的 hook、security-guidance 外掛都不會啟用；資安規則檔只供技能引用。
- **更新時機**：環境快照約兩天過期後才會重跑 Setup script。要馬上更新，在 session 裡再跑一次 `scripts/cloud-setup.sh`。
- **同事不會自動取得**：這是個人環境的設定。要讓整個團隊在某個 repo 都有同一套檢查，才把技能放進該 repo 的 `.claude/skills/`。
- **`REVIEW.md` 不能集中放在這裡**：`/code-review` 只讀被審查的 repo 根目錄那一份（[官方說明](https://code.claude.com/docs/en/code-review-customize)）。
