#!/usr/bin/env bash
# 讓雲端工作階段（cloud session）用同一份 agent-skills，不必把技能複製進各個 repo。
#
# 用法：貼進雲端環境的 Setup script（見 docs/cloud-setup.md），或在 session 裡直接執行。
# 做三件事：
#   1. clone（已存在就更新）整個 repo，引擎 scripts/、agents/、docs/ 都在
#   2. 把每支技能 symlink 進 ~/.claude/skills/
#   3. 把資安規則 symlink 進 ~/.claude/
#
# 已經有同名、但不是連到這份 checkout 的檔案或目錄時，保留原樣並印出 SKIP。
# 任何一步失敗都印 WARN 並以 0 結束：Setup script 非 0 結束會讓 session 起不來。
#
# 可用環境變數：
#   AGENT_SKILLS_HOME  checkout 位置，預設 ~/Documents/agent-skills（與技能內的預設路徑一致）
#   AGENT_SKILLS_REPO  來源，預設 https://github.com/ashe-li/agent-skills
#   AGENT_SKILLS_REF   分支或 tag，預設 main
#   CLAUDE_DIR         Claude Code 設定目錄，預設 ~/.claude
set -u

HOME_DIR="${AGENT_SKILLS_HOME:-$HOME/Documents/agent-skills}"
REPO="${AGENT_SKILLS_REPO:-https://github.com/ashe-li/agent-skills}"
REF="${AGENT_SKILLS_REF:-main}"
CLAUDE_DIR="${CLAUDE_DIR:-$HOME/.claude}"

warn() { echo "WARN: $*" >&2; }

if [ -d "$HOME_DIR/.git" ]; then
  # 有未 commit 的改動或不在 REF 上時不動它，避免蓋掉正在開發的 checkout
  if [ -n "$(git -C "$HOME_DIR" status --porcelain 2>/dev/null)" ] ||
    [ "$(git -C "$HOME_DIR" rev-parse --abbrev-ref HEAD 2>/dev/null)" != "$REF" ]; then
    echo "SKIP update: $HOME_DIR 有本機改動或不在 $REF"
  else
    git -C "$HOME_DIR" pull -q --ff-only origin "$REF" || warn "更新失敗，沿用現有版本"
  fi
elif [ -e "$HOME_DIR" ]; then
  warn "$HOME_DIR 已存在但不是 git checkout，不處理"
  exit 0
else
  mkdir -p "$(dirname "$HOME_DIR")"
  git clone -q --depth 1 --branch "$REF" "$REPO" "$HOME_DIR" || {
    warn "clone $REPO 失敗，這個 session 沒有 agent-skills"
    exit 0
  }
fi

# link <來源> <目的地>：只建立或更新指向本 checkout 的 symlink
link() {
  if [ -e "$2" ] || [ -L "$2" ]; then
    if [ "$(readlink "$2" 2>/dev/null)" = "$1" ]; then return 0; fi
    echo "SKIP: $2 已存在，保留原樣"
    return 0
  fi
  if ln -s "$1" "$2"; then linked=$((linked + 1)); else warn "無法連結 $2"; fi
}

linked=0
mkdir -p "$CLAUDE_DIR/skills" || { warn "無法建立 $CLAUDE_DIR/skills"; exit 0; }
for skill_md in "$HOME_DIR"/*/SKILL.md; do
  [ -f "$skill_md" ] || continue
  dir="$(dirname "$skill_md")"
  link "$dir" "$CLAUDE_DIR/skills/$(basename "$dir")"
done
for name in claude-security-guidance.md security-patterns.json; do
  src="$HOME_DIR/rules/security-guidance/$name"
  if [ -f "$src" ]; then link "$src" "$CLAUDE_DIR/$name"; fi
done

echo "agent-skills $(git -C "$HOME_DIR" rev-parse --short HEAD 2>/dev/null)：新增 $linked 個連結，checkout 在 $HOME_DIR"
exit 0
