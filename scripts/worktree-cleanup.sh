#!/usr/bin/env bash
# worktree-cleanup.sh — 跨 repo git worktree 盤點與清理（預設 dry-run）
#
# 把反覆手刻的 worktree 清理指令鏈固化下來。每個判斷條件都對應一次實際踩過的坑，
# 來源標在該段註解（KB ~/Documents/knowledge-base/wiki/learned/<檔名>.md）。
#
# 盤點範圍：對每個主 repo 跑 `git worktree list --porcelain`，主 repo 由「ROOT 下的 .git 目錄」
# 與「ROOT 下 .git 檔反查 --git-common-dir」聯集而得。worktree 在 ROOT 外（/private/tmp）、
# 第三層巢狀（<repo>-wt/<name>）、detached HEAD 都會列出；目錄已不存在的列為 orphan，只提示
# `git worktree prune`，不列入可移除。舊版靠 `find -maxdepth 2` + 有 branch 才判斷，2026-10-28
# 對帳漏了 19 個且沒有任何提示。
# 來源：worktree-cleanup-script-silently-skips-detached-head-tmp-and-nested-worktrees.md
#
# 用法：
#   worktree-cleanup.sh                                  # 唯讀盤點（預設）
#   worktree-cleanup.sh --du                             # 加算磁碟用量（慢，node_modules 很大）
#   worktree-cleanup.sh --fetch                          # 先 fetch origin 再判斷（--apply 必要）
#   worktree-cleanup.sh --fetch --apply                  # 實際移除判定為 remove 的 worktree
#   worktree-cleanup.sh --fetch --apply --kill-blockers  # 連佔用行程一起 kill
#   worktree-cleanup.sh --root <dir>                     # 覆寫找主 repo 的根目錄（預設 ~/Documents）
#   worktree-cleanup.sh --repo <dir>                     # 只處理 <dir> 所屬的 repo（可以是它的任一
#                                                        # worktree，也可以在 ROOT 外），判斷與保護不變
#   worktree-cleanup.sh --fetch --apply --only <path> [--only <path> ...]
#                                                        # 只動使用者核准過的路徑（完整字串比對，可重複）
#
# --only 的用途：--apply 會重新判定，dry-run 之後才 merge 的 PR 會被多刪（2026-12-01 多刪了
# PR 8592）。帶 --only 時，判定為 remove 但不在清單內的路徑一律略過並列出；清單內但這次不再
# 判定為 remove 的路徑只警告、不動。不帶 --only 行為不變（全部判定為 remove 的都刪）。
# 來源：worktree-cleanup-apply-rejudges-so-diff-against-approved-dryrun-set.md
#
# --evidence-dir 的用途：`git worktree remove` 會連被 gitignore 的檔案一起刪，而 status --porcelain
# 看不到它們。.verification/ 放的是驗收證據，2026-12-27 盤點時有 10 個「可移除」的 worktree
# 裡有主 repo 沒有的證據檔。所以有這類檔案的 worktree 預設標 skip-evidence、不移除；帶
#   worktree-cleanup.sh --fetch --apply --evidence-dir <絕對路徑>
# 時，先把 .verification/ 複製到 <絕對路徑>/<worktree 目錄名>/，逐檔比對一致後才移除，
# 複製或比對失敗就保留該 worktree。dry-run 帶這個旗標只影響判定，不會複製。只備份最上層的
# .verification/；其他位置（例如 apps/web/.verification/）有證據、或證據裡有 symlink 時一律保留，
# 要手動處理。例外：node_modules、.git、.next、.venv 裡面不查，那裡的 .verification 會被一起刪掉。
#
# 檢查失敗或看不到就保留（fail closed）。以下情況即使 PR 已 merge 也不移除，並在該列下方印原因；
# 沒有旗標可以略過，要刪就先處理原因或手動移除：
#   skip-fetch    該 repo fetch 失敗，origin ref 是舊的，不能判斷有沒有未推送（其他 repo 照常處理）
#   skip-lsof     lsof 執行失敗或輸出不完整，不知道有沒有行程佔用（--kill-blockers 也不放行）
#   skip-nested   裡面有另一個 worktree 或獨立 repo（含 bare repo），移除外層會連內層一起刪掉
#   skip-hidden   有檔案標了 assume-unchanged／skip-worktree，修改不會出現在 git status
#   skip-ignored  有看起來是使用者資料的忽略檔（例如 .env.local）
# 忽略檔的分辨規則只有兩條，其餘一律當成使用者資料：名稱在 is_rebuildable 名單內（node_modules、
# .next、dist、__pycache__ 這類可重建的），或是主 checkout 同一路徑有內容相同的檔案。
# 可重建目錄裡再找 USER_DATA_NAMES 列的名稱（.env*、*.pem 等），找到就保留；目錄名符合時（例如
# prod.local/），裡面有檔案就算。取捨：
#   - dist、build、coverage 整個找；TOOL_DIRS 列的工具目錄（node_modules、.next、.venv 等，包括
#     dist/node_modules 這種巢狀的）只看直接放在最上層的檔案，因為依賴套件自帶 .pem 樣本，
#     Next.js standalone 也會複製 .env，全查會讓一般 worktree 都清不掉。
#   - 只認名稱。dist/筆記.md 這種名字看不出來的，仍會跟著目錄一起刪掉。
#   - node_modules、.next、.venv 裡的 repo 也不查（例如 node_modules/<套件>/.git）。
# 行程佔用只在開頭掃一次；其餘檢查在移除前重做一次，順序是：巢狀 repo、證據比對、未提交變更、忽略檔、HEAD，再由 git 刪除。
# 每一項檢查完到 git 刪除之間寫入的東西擋不住：忽略檔只隔一次 HEAD 查詢，證據還隔著忽略檔的掃描。
#
# 硬規則（違反過會出事，不要改）：
#   1. 只移除 worktree 目錄，永遠不刪 branch。2026-08-04 全機 sweep 誤清了一個含未推送
#      commit 的 worktree，救回來全靠 branch ref 還在（`git worktree remove` 不刪 branch）。
#      `git branch -D` 等於把唯一的救命索砍斷。這條同時涵蓋 long-lived branch
#      （develop / dev-vN / release-*）本來就不該刪的情況。
#      來源：worktree-cleanup-verify-merged-by-revlist-not-pr-query.md
#            worktree-cleanup-skip-long-lived-branch-delete.md
#   2.「PR MERGED + 工作區乾淨」不足以判定可刪。**已 commit 但未 push** 的變更在這兩關都
#      長得像乾淨（status --porcelain 是空的），必須加驗 rev-list。來源：同 1。
#   3. rev-list > 0 不等於有遺失。squash / rebase merge 的 repo 上每個正常 merge 的 PR 都會
#      >0（SHA 被改寫）。決定性判準是 `gh pr view <n> --json headRefOid` 是否等於 worktree
#      HEAD：相同＝被 merge 的正是這條 branch 的 tip，無遺失。來源：同 1。
#   4. 整排回同一個 fallback 值（全部 unknown）＝管線壞了，不是資料真相。偵測到就中止，
#      不把壞掉的清單交給人確認。來源：uniform-result-value-means-broken-pipeline-not-data.md
#   5. 刪除前逐一列出具體路徑，不用萬用字元（使用者 rules：刪除用具體路徑、禁萬用字元）。
#
# 退出碼：0 正常 / 1 參數錯 / 2 前置條件不足（gh 未安裝等）/ 3 偵測到管線故障
# 相容性：macOS 內建 bash 3.2 —— 不可用 associative array、mapfile、BSD sed 不支援的語法。

set -euo pipefail

ROOT="${HOME}/Documents"
ONLY_REPO=""     # --repo：空值＝ROOT 底下全部 repo
APPLY=0; DO_FETCH=0; DO_DU=0; KILL_BLOCKERS=0
EVIDENCE_DIR=""   # --evidence-dir：空值＝有證據檔的 worktree 一律不移除
ONLY_LIST=""   # --only 累積的路徑，換行分隔（路徑可含空白，所以不用空白分隔）

# 算 rev-list 要列舉所有可能的 base：base 不是 master/main 的 repo 存在（trends-app 用 dev-v2）。
# 漏列會把已 merge 的誤判成未 merge（保守方向，可接受），但只列一條就會整個判不準。
# 來源：worktree-cleanup-base-branch-detection-fallback.md
BASE_CANDIDATES="master main hotfix develop develop-v2 develop-v3 develop-v4 dev-v2 dev"

# 外部帶進來的 GIT_DIR 這類變數會蓋過 `git -C`，整支腳本就會去處理另一個 repo（例如從 git hook 裡呼叫）。
# shellcheck disable=SC2046  # 要拆成多個變數名
unset $(git rev-parse --local-env-vars 2>/dev/null) || true

while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1 ;;
    --fetch) DO_FETCH=1 ;;
    --du) DO_DU=1 ;;
    --kill-blockers) KILL_BLOCKERS=1 ;;
    --root)
      [ -n "${2:-}" ] || { echo "--root 需要一個目錄路徑" >&2; exit 1; }
      ROOT="$2"; shift ;;
    --repo)
      # 與 discover_repos 用同一種寫法正規化，後面才能直接比對字串。
      ONLY_REPO=$(git -C "${2:-/dev/null}" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) \
        || { echo "--repo 需要一個 git repo 裡的目錄" >&2; exit 1; }
      ONLY_REPO="${ONLY_REPO%/.git}"; shift ;;
    --only)
      [ -n "${2:-}" ] || { echo "--only 需要一個 worktree 路徑" >&2; exit 1; }
      ONLY_LIST="${ONLY_LIST}${2}"$'\n'; shift ;;
    --evidence-dir)
      case "${2:-}" in
        */../*|*/..) echo "--evidence-dir 不接受含 .. 的路徑" >&2; exit 1 ;;
        /*) EVIDENCE_DIR="${2%/}"; shift ;;
        *) echo "--evidence-dir 需要一個絕對路徑" >&2; exit 1 ;;
      esac ;;
    -h|--help) sed -n '2,/^set -euo/p' "$0" | sed 's/^#\{1,\} \{0,1\}//'; exit 0 ;;
    *) echo "未知參數：$1" >&2; exit 1 ;;
  esac
  shift
done

command -v git >/dev/null || { echo "需要 git" >&2; exit 2; }
command -v gh  >/dev/null || { echo "需要 gh CLI" >&2; exit 2; }

# --apply 沒 fetch 就是拿 stale ref 判斷「已合併 / 無未推送」，等於在錯的資料上做不可逆動作。
if [ "$APPLY" -eq 1 ] && [ "$DO_FETCH" -eq 0 ]; then
  echo "拒絕執行：--apply 必須搭配 --fetch，否則是用 stale 的 origin ref 做不可逆判斷。" >&2
  exit 1
fi

TMP=$(mktemp -d "${TMPDIR:-/tmp}/wtcleanup.XXXXXX")
trap 'rm -rf "$TMP"' EXIT

# ── 一次掃出所有行程的 cwd，供後面比對誰佔住 worktree ────────────────────────────
# 為什麼不逐個 worktree 跑 `lsof +D <path>`：目錄幾乎空的時候它回報為空，看起來沒人佔用。
# 為什麼不用 `pkill -f`：dev server 的 port 是 env var、cmdline 裡沒有 worktree 路徑，pattern
# 要嘛 under-match（殺不到）要嘛 over-match（殺到別 session 的 server）。cwd 才是完整判別依據。
# 來源：worktree-remove-blocked-by-longlived-dev-server-cwd.md
#       background-dev-server-kill-by-port-not-pkill.md
# lsof 沒查到東西時 exit code 也可能非 0，但這裡列的是全部行程，至少會有本腳本自己（$$）。
# 所以 exit code 0 且看得到自己才算掃描成功，其餘都是失敗，不能當成「沒有佔用」。
LSOF_OK=0
scan_processes() {
  local rc=0
  lsof -d cwd -Fpn > "$TMP/lsof.txt" 2>/dev/null || rc=$?
  awk '
    /^p/ { pid = substr($0, 2); next }
    /^n/ { if (pid != "") { print pid "\t" substr($0, 2); pid = "" } }
  ' "$TMP/lsof.txt" > "$TMP/cwd.tsv"
  if [ "$rc" -eq 0 ] && cut -f1 "$TMP/cwd.tsv" | grep -xF -- "$$" >/dev/null; then
    LSOF_OK=1
  else
    echo "警告：lsof 執行失敗或輸出不完整（exit ${rc}），無法偵測佔用行程，這次一律不移除" >&2
  fi
}

# 印出 cwd 落在 $1 底下的行程：PID / 存活時間 / 指令。
# 判準：etime 以「天」計的 dev server 一律可疑 —— 沒人會讓 dev server 開 6 天。
blockers_for() {
  local wt="$1" pid cwd
  while IFS=$'\t' read -r pid cwd; do
    case "$cwd" in
      "$wt"|"$wt"/*) ps -o pid=,etime=,command= -p "$pid" 2>/dev/null | sed 's/^ *//' || true ;;
    esac
  done < "$TMP/cwd.tsv"
}

# ── 證據檔：.verification/ 裡被 gitignore 的檔案 ─────────────────────────────────
# 用 find 找出每個 .verification（任何深度，跳過 node_modules 這類可重建的大目錄），再由 git 判斷
# 裡面哪些檔案被 ignore。不用 `ls-files --directory`：上層目錄本身被 ignore 時會收合成一行，
# 裡面的 .verification 就看不到。
# 查詢失敗多回一行 "?"，當成有證據處理（只往保守方向偏）。
evidence_files() {
  local wt="$1"
  find "$wt" \( -name node_modules -o -name .git -o -name .next -o -name .venv \) -prune \
    -o -name .verification -prune \
    -exec git --literal-pathspecs -C "$wt" -c core.quotePath=false \
      ls-files --others --ignored --exclude-standard -- {} + 2>/dev/null || echo "?"
}

# --evidence-dir 只會備份最上層的 .verification/ 目錄。清單裡有其他位置、.verification 本身是檔案
# 或 symlink（內容可能在 worktree 別處，會一起消失）、或 "?"，就不能自動移除。
evidence_unsupported() {
  [ -n "$1" ] && printf '%s\n' "$1" | awk '!/^"?\.verification\// { bad = 1 } END { exit !bad }'
}

# 路徑（可以還不存在）是否落在任何一個 linked worktree 裡：在裡面回 0，確定不在才回 3。
# 其他代碼（python 崩潰回 1、找不到回 127）都不能當成安全。要比對全部 worktree 而不是只比
# 自己這個：備份放進另一個稍後才移除的 worktree，一樣會消失。逐層往上用 inode 比對
# （samefile），不比字串：`/./`、大小寫不同、symlink 都騙不過。
inside_any_worktree() {
  python3 - "$1" "$TMP/worktrees.tsv" <<'PYEOF'
import os, sys
with open(sys.argv[2], encoding="utf-8", errors="surrogateescape") as f:
    roots = [line.split("\t", 1)[0] for line in f if line.strip()]
roots = [r for r in roots if os.path.exists(r)]
p = os.path.realpath(sys.argv[1])
while True:
    if os.path.exists(p) and any(os.path.samefile(p, r) for r in roots):
        sys.exit(0)
    if os.path.dirname(p) == p:
        sys.exit(3)
    p = os.path.dirname(p)
PYEOF
}

# 複製 .verification/ 並逐檔比對；回傳非 0 代表不可移除。目的地已存在時不覆寫，內容相同才算成功。
backup_evidence() {
  local wt="$1" dest links
  dest="$EVIDENCE_DIR/$(basename "$wt")"
  if evidence_unsupported "$(evidence_files "$wt")"; then
    echo "  有最上層 .verification/ 目錄以外的證據，不支援自動備份：$wt" >&2; return 1
  fi
  # 有 symlink 就不自動處理：cp 只複製連結，指回 worktree 的（含相對路徑、經外部目錄轉一手的）
  # 移除後才會斷，移除前的 diff 看不出來。
  links=$(find "$wt/.verification" -type l 2>/dev/null) || return 1
  [ -z "$links" ] || { echo "  證據裡有 symlink，不支援自動備份：$wt" >&2; return 1; }
  # 目的地本身是 symlink 可能指回來源，diff 會通過但等於沒備份。
  [ -L "$dest" ] && { echo "  證據目的地是 symlink：$dest" >&2; return 1; }
  if [ ! -e "$dest" ]; then
    mkdir -p "$EVIDENCE_DIR" && cp -Rp "$wt/.verification" "$dest" || return 1
  fi
  diff -rq "$wt/.verification" "$dest" >/dev/null 2>&1 || return 1
  # 目的地是原本就有的目錄時，裡面可能是指回 worktree 的連結，diff 一樣會通過。
  links=$(find "$dest" -type l 2>/dev/null) || return 1
  [ -z "$links" ] || { echo "  備份裡有 symlink，不能當成已備份：$dest" >&2; return 1; }
  echo "  證據已備份：$dest"
}

# ── 移除前的最後把關：任何一項不通過就保留 ────────────────────────────────────────
# 可重建目錄裡，檔名或目錄名符合這些就當成使用者資料（不分大小寫）；TEMPLATE_NAMES 是範本，不算。
USER_DATA_NAMES=('.env*' '*.local' '*.local.*' '*.pem' '*.key' '*.keystore' '*.jks' '*.p12' '*.pfx')
TEMPLATE_NAMES=('*.example' '*.sample' '*.template')

# 工具專用的目錄。在路徑哪一層都算；裡面全是工具產生的東西。
TOOL_DIRS=(node_modules .next .turbo .venv .husky/_ __pycache__ .pytest_cache .mypy_cache .ruff_cache)

is_tool_dir() {
  local n
  for n in "${TOOL_DIRS[@]}"; do
    case "/$1" in */"$n") return 0 ;; esac
  done
  return 1
}

# $1 或它的任何一層上層是不是工具目錄。
in_tool_dir() {
  local d="$1"
  while :; do
    is_tool_dir "$d" && return 0
    case "$d" in */*) d="${d%/*}" ;; *) return 1 ;; esac
  done
}

# 忽略檔裡哪些可以重建。只放工具產生的東西；拿不準就不要加，漏列只會多保留。
# $1 是 git status 回報的路徑，整個目錄被忽略時結尾帶 /。
is_rebuildable() {
  in_tool_dir "${1%/}" && return 0   # husky、venv 用自帶的 .gitignore，會逐檔列出，所以要看上層
  case "/$1" in    # 一般名稱：整個目錄都被忽略才算，版控中的 build/ 裡放的 .env.local 不算
    */dist/|*/build/|*/coverage/) return 0 ;;
    */.DS_Store|*.tsbuildinfo|*.pyc|*/next-env.d.ts|*/.eslintcache) return 0 ;;
  esac
  return 1
}

# 從可重建的項目 $2 裡找出疑似使用者資料的檔案，以 NUL 分隔印出相對路徑。find 失敗回非 0。
# 工具目錄（含 dist/node_modules 這種巢狀的）只看直接放在最上層的檔案，更深的是依賴自帶的。
suspects_in() {
  local wt="$1" f="${2%/}" n
  local names=() deep=()
  for n in "${USER_DATA_NAMES[@]}"; do names+=(-o -iname "$n"); done
  names=(\( "${names[@]:1}" \))
  for n in "${TEMPLATE_NAMES[@]}"; do names+=(! -iname "$n"); done
  [ -L "$wt/$f" ] && return 0
  if is_tool_dir "$f"; then
    (cd "$wt" && find "./$f" -maxdepth 1 -type f "${names[@]}" -print0 2>/dev/null); return
  elif in_tool_dir "$f"; then   # 逐檔列出的情況
    is_tool_dir "${f%/*}" && [ ! -d "$wt/$f" ] || return 0
    (cd "$wt" && find "./$f" -type f "${names[@]}" -print0 2>/dev/null); return
  fi
  for n in "${TOOL_DIRS[@]}"; do deep+=(-o -path "*/$n/*"); done
  deep=(-type d \( "${deep[@]:1}" \) -prune)
  # 先列檔名符合的檔案，再列目錄名符合的目錄（例如 prod.local/）裡的全部檔案；空目錄不會列出。
  # 分兩次跑：同一個 find 又 -print0 又 -exec 時，兩邊的輸出可能交錯。
  (cd "$wt" && find "./$f" "${deep[@]}" -o -type d "${names[@]}" -prune \
       -o -type f "${names[@]}" -print0 2>/dev/null \
    && find "./$f" "${deep[@]}" -o -type d "${names[@]}" -prune \
       -exec sh -c 'find "$@" -type f -print0' _ {} + 2>/dev/null)
}

# 主 checkout 同一路徑有沒有內容相同的真副本。路徑上任何一層是 symlink 都不算：它可能指回
# 待刪的 worktree，兩份其實是同一份或會一起消失。
has_main_copy() {
  local wt="$1" parent="$2" f="$3" root dir want
  [ -f "$wt/$f" ] && [ -f "$parent/$f" ] && [ ! -L "$parent/$f" ] || return 1
  root=$(cd "$parent" 2>/dev/null && pwd -P) || return 1
  want="$root"; case "$f" in */*) want="$root/${f%/*}" ;; esac
  dir=$(cd "$want" 2>/dev/null && pwd -P) || return 1
  [ "$dir" = "$want" ] && cmp -s "$wt/$f" "$parent/$f"
}

# 列出移除後會遺失的忽略檔。.verification/ 由上面的證據流程處理；查詢失敗回一行 "?"。
# 用 -z：否則含空白的檔名會被加引號，比對不到。
ignored_user_files() {
  local wt="$1" parent="$2" entry f
  git -C "$wt" status --porcelain -z --untracked-files=all --ignored=matching \
    > "$TMP/ignored.bin" 2>/dev/null || { echo "?"; return 0; }
  while IFS= read -r -d '' entry; do
    case "$entry" in '!! '*) f="${entry#'!! '}" ;; *) continue ;; esac
    case "/$f/" in */.verification/*) continue ;; esac
    if is_rebuildable "$f"; then
      suspects_in "$wt" "$f" > "$TMP/suspects.bin" || printf '?（%s 查詢失敗）\n' "$f"
      while IFS= read -r -d '' entry; do
        has_main_copy "$wt" "$parent" "${entry#./}" || printf '%s\n' "$entry"
      done < "$TMP/suspects.bin"
      continue
    fi
    [ -L "$wt/$f" ] && continue   # 移除只少一個連結；指向 worktree 內的內容會另外列出
    has_main_copy "$wt" "$parent" "$f" && continue
    printf './%s\n' "$f"   # 前綴讓只有換行的檔名也不會變成空字串
  done < "$TMP/ignored.bin"
}

# 標了 assume-unchanged（ls-files -v 顯示小寫）或 skip-worktree（S／s）而且檔案存在的項目。
# 不存在的不算：sparse checkout 會替沒簽出的檔案標 skip-worktree，沒有東西會遺失。
hidden_files() {
  local wt="$1" entry
  git -C "$wt" ls-files -v -z > "$TMP/hidden.bin" 2>/dev/null || { echo "?"; return 0; }
  # 先篩再進迴圈：大 repo 有上萬個檔，逐筆跑 bash 迴圈太慢。
  tr '\n\0' '\001\n' < "$TMP/hidden.bin" | LC_ALL=C grep '^[a-zS] ' | while IFS= read -r entry; do
    # 檔名含換行時已被換成 \001，路徑比對不到，直接當成存在。
    case "$entry" in *$'\001'*) printf '%s\n' "${entry#? }"; continue ;; esac
    if [ -e "$wt/${entry#? }" ] || [ -L "$wt/${entry#? }" ]; then printf '%s\n' "${entry#? }"; fi
  done || true
}

# 裡面的其他 worktree 或獨立 repo。現場用 find 找，盤點後才建立的也看得到。node_modules、.next、
# .venv 不進去找，那裡只靠盤點清單（只有已登記的 worktree，套件自帶的 .git 不算）。
# bare repo 沒有 .git，用 HEAD 檔加上同層的 objects/、refs/ 認。find 失敗回 "?"。
nested_worktrees() {
  local wt="$1" p
  { (cd "$wt" && find . -path ./.git -prune \
       -o \( -name node_modules -o -name .next -o -name .venv \) -prune \
       -o -name .git -print0 -prune -o -name HEAD -print0 2>/dev/null) || printf '?\0'; } \
    | while IFS= read -r -d '' p; do
        case "$p" in
          */HEAD) p="${p%/HEAD}"
                  [ -d "$wt/$p/objects" ] && [ -d "$wt/$p/refs" ] || continue ;;
          */.git) p="${p%/.git}" ;;
          *) echo "?"; continue ;;
        esac
        printf '%s\n' "$wt/${p#./}"
      done
  while IFS=$'\t' read -r p _; do
    case "$p" in "$wt"/*) [ -d "$p" ] && printf '%s\n' "$p" ;; esac
  done < "$TMP/worktrees.tsv"
  return 0
}

# 以下兩個把結果寫進 guard（空字串＝可以移除）、guard_why、guard_items。盤點與移除前各跑一次。
check_guards() {
  check_repo_state "$1" "$2"
  [ -n "$guard" ] || check_ignored "$1" "$2"
}

check_repo_state() {
  local wt="$1" parent="$2"
  guard=""; guard_why=""; guard_items=""
  if grep -qxF -- "$parent" "$TMP/fetch_failed.txt"; then
    guard="skip-fetch"; guard_why="這個 repo fetch 失敗，origin ref 是舊的，不能據此判斷"; return 0
  fi
  if [ "$LSOF_OK" -ne 1 ]; then
    guard="skip-lsof"; guard_why="lsof 執行失敗，不知道有沒有行程佔用"; return 0
  fi
  guard_items=$(nested_worktrees "$wt" | sort -u)
  if [ -n "$guard_items" ]; then
    guard="skip-nested"; guard_why="裡面有其他 worktree 或 repo，移除會一起刪掉（? 代表查詢失敗）"; return 0
  fi
  guard_items=$(hidden_files "$wt")
  if [ -n "$guard_items" ]; then
    guard="skip-hidden"
    guard_why="有檔案標了 assume-unchanged／skip-worktree，git status 看不到修改（? 代表查詢失敗）"
  fi
  return 0
}

check_ignored() {
  guard=""; guard_why=""
  guard_items=$(ignored_user_files "$1" "$2")
  if [ -n "$guard_items" ]; then
    guard="skip-ignored"
    guard_why="有被 gitignore 且無法確認可重建的檔案，移除會一起刪掉（? 代表查詢失敗）"
  fi
  return 0
}

# 沒有證據就直接通過；有就必須備份成功。已備份過時不覆寫，只比對，所以可以重複呼叫當驗證用。
secure_evidence() {
  [ -z "$(evidence_files "$1")" ] || { [ -n "$EVIDENCE_DIR" ] && backup_evidence "$1"; }
}

# 緊接移除前的重查，結果同樣寫進 guard。證據比對可能很久，所以忽略檔排在它之後，HEAD 最後。
# 未追蹤檔與修改另有 git worktree remove 自己再擋一次。
recheck_before_remove() {
  local wt="$1" parent="$2" sha="$3" now
  check_repo_state "$wt" "$parent"
  [ -z "$guard" ] || return 0
  if ! secure_evidence "$wt" >/dev/null; then
    guard="skip-evidence"; guard_why="證據在備份之後又有變動，備份不完整"; return 0
  fi
  if ! now=$(git -C "$wt" status --porcelain --untracked-files=all 2>/dev/null) || [ -n "$now" ]; then
    guard="skip-dirty"; guard_why="盤點後工作區有未提交的變更（或查詢失敗）"; return 0
  fi
  check_ignored "$wt" "$parent"
  [ -z "$guard" ] || return 0
  now=$(git -C "$wt" rev-parse HEAD 2>/dev/null) || now=""
  if [ -z "$sha" ] || [ "$now" != "$sha" ]; then
    guard="skip-head"; guard_why="HEAD 和盤點時不同，可能有新的 commit"
  fi
  return 0
}

# 印出原因與最多 5 筆項目；$1 是縮排。
print_guard() {
  echo "$1不可刪的理由 —— ${guard_why}"
  [ -z "$guard_items" ] || printf '%s\n' "$guard_items" | awk -v pad="$1" 'NR <= 5 { print pad "  " $0 }
    END { if (NR > 5) print pad "  …共 " NR " 筆" }'
}

# ── 每個 repo 只跑一次 gh pr list，之後全部本地 join ──────────────────────────────
# 逐 branch 跑 `gh pr list --head` 慢，而且在 `... | while` 子 shell 裡 PATH 容易壞掉，
# 失敗會靜默回空字串，與「真的沒有 PR」長得一模一樣。
# 來源：bulk-worktree-audit-single-pr-dump-local-match.md
dump_prs() {
  local parent="$1" slug dumpfile rc url nwo
  slug=$(printf '%s' "$parent" | tr '/' '_')
  dumpfile="$TMP/pr_$slug.tsv"
  [ -f "$dumpfile" ] && { printf '%s' "$dumpfile"; return 0; }

  url=$(git -C "$parent" remote get-url origin 2>/dev/null) || url=""
  # 用 python3 解析 remote URL：BSD sed 不支援 `+?` 惰性量詞，用 sed 寫這段會整排噴
  # "repetition-operator operand invalid" 然後靜默回空。來源：同硬規則 4。
  nwo=""
  if [ -n "$url" ]; then
    nwo=$(printf '%s' "$url" | python3 -c \
      'import re,sys;m=re.search(r"github\.com[:/](.+?)(?:\.git)?$",sys.stdin.read().strip());print(m.group(1) if m else "")')
  fi
  if [ -z "$nwo" ]; then
    # 本機 only 的 repo（如 knowledge-base）沒有 PR 可查，不算查詢失敗。
    : > "$dumpfile"; echo "NO_REMOTE" > "$dumpfile.status"
    printf '%s' "$dumpfile"; return 0
  fi

  set +e
  gh pr list --repo "$nwo" --state all --limit 2000 \
     --json number,state,headRefName,headRefOid \
     --jq '.[] | [.headRefName, .number, .state, .headRefOid] | @tsv' > "$dumpfile" 2>"$dumpfile.err"
  rc=$?
  set -e
  # rc != 0（查詢失敗）與 rc == 0 但輸出為空（真的沒 PR）必須分開，否則故障會偽裝成資料。
  if [ $rc -ne 0 ]; then
    echo "QUERY_FAILED" > "$dumpfile.status"; : > "$dumpfile"
  else
    echo "OK" > "$dumpfile.status"
  fi
  printf '%s' "$dumpfile"
}

# ── 發現 worktree：主 repo 側 porcelain ∪ worktree 側反查 ────────────────────────────
# 舊版 `find "$ROOT" -maxdepth 2 -name .git -type f` 看不到 /private/tmp 底下的、也看不到
# `<repo>-wt/<name>` 這種第三層的。改成先湊主 repo，再讓每個主 repo 自己報出全部 worktree。
# 主 repo 集合必須兩側聯集：只從 ROOT 下的 .git 目錄出發，主 repo 在 ROOT 外的 worktree 會漏
# （claude-reports 案例）。來源：worktree-scan-from-main-repo-side-misses-repos-outside-scan-root.md
#       worktree-cleanup-script-silently-skips-detached-head-tmp-and-nested-worktrees.md
SCAN_DEPTH=3
DETACHED="(detached)"   # TSV 佔位：bash 的 tab IFS 會把空欄位吃掉，空 branch 不能直接寫空字串

# 印出主 repo 路徑（每行一個，未去重）。--path-format=absolute 讓兩側都正規化成同一種寫法。
discover_repos() {
  local d
  # find 碰到讀不到的目錄會回 1；pipefail + set -e 下整支腳本會零輸出結束，所以吞掉它的 rc。
  { find "$ROOT" -maxdepth "$SCAN_DEPTH" \( -name .git -type d -prune -o -name .git -type f \) \
         -print 2>/dev/null || true; } | while IFS= read -r d; do
    git -C "$(dirname "$d")" rev-parse --path-format=absolute --git-common-dir 2>/dev/null \
      | sed 's|/\.git$||' || true
  done
}

# 對每個主 repo 跑 porcelain，輸出 TSV：路徑 / 主 repo / branch / 狀態（ok|locked|prunable）。
# 第一筆記錄一定是主 worktree（或 bare），一律排除；同一路徑只留一筆。
list_worktrees() {
  local repo
  sort -u | while IFS= read -r repo; do
    [ -n "$repo" ] || continue
    git -C "$repo" worktree list --porcelain 2>/dev/null | awk -v repo="$repo" -v det="$DETACHED" '
      function flush() { if (n > 1 && path != "") print path "\t" repo "\t" br "\t" st }
      BEGIN { n = 0 }
      /^worktree / { flush(); n++; path = substr($0, 10); br = det; st = "ok"; next }
      /^branch /   { br = substr($0, 8); sub(/^refs\/heads\//, "", br); next }
      /^locked/    { if (st == "ok") st = "locked"; next }
      /^prunable/  { st = "prunable"; next }
      END { flush() }' || true
  done | awk -F'\t' '!seen[$1]++'
}

# ── 逐 worktree 檢查（結果寫進全域變數，bash 3.2 沒有好用的多值回傳） ─────────────────
inspect_common() {
  local st
  head_sha=$(git -C "$wt" rev-parse HEAD 2>/dev/null) || head_sha=""
  last_commit=$(git -C "$wt" log -1 --format=%cs 2>/dev/null) || last_commit="?"
  # status 本身失敗不能當成乾淨：空輸出與查詢失敗必須分開（同硬規則 4 的精神）。
  # 明帶 --untracked-files：使用者設 status.showUntrackedFiles=no 時，未追蹤檔不會列出來。
  st=$(git -C "$wt" status --porcelain --untracked-files=all 2>/dev/null) || st="status-failed"
  dirty=""; [ -n "$st" ] && dirty="dirty"
  blockers=$(blockers_for "$wt")
  blocked=""; [ -n "$blockers" ] && blocked="blocked"
  evidence=$(evidence_files "$wt")
  evidence_flag=""
  [ -n "$evidence" ] && evidence_flag="evidence=$(printf '%s\n' "$evidence" | wc -l | tr -d ' ')"
  size="-"
  [ "$DO_DU" -eq 1 ] && size=$(du -sh "$wt" 2>/dev/null | cut -f1 || echo "?")
  squash_fp=""; remote_refs=""; bases=""; pr_num="-"; pr_oid=""
  return 0
}

# 檢查 1：PR 狀態（本地 join）
lookup_pr() {
  local dumpfile dstatus line
  dumpfile=$(dump_prs "$parent")
  dstatus=$(cat "$dumpfile.status" 2>/dev/null || echo UNKNOWN)
  state="no-pr"
  if [ "$dstatus" = "OK" ]; then
    line=$(awk -F'\t' -v b="$branch" '$1==b {print; exit}' "$dumpfile" || true)
    if [ -n "$line" ]; then
      pr_num=$(printf '%s' "$line" | cut -f2)
      state=$(printf '%s' "$line" | cut -f3)
      pr_oid=$(printf '%s' "$line" | cut -f4)
    fi
  elif [ "$dstatus" = "NO_REMOTE" ]; then
    state="local"
  else
    state="unknown"; unknown=$((unknown + 1))
  fi
  return 0
}

# 檢查 2（權威）：有沒有 commit 不在任何一條 base 上
compute_unpushed() {
  local b
  for b in $BASE_CANDIDATES; do
    git -C "$wt" rev-parse --verify --quiet "origin/$b" >/dev/null 2>&1 && bases="$bases origin/$b"
  done
  unpushed="?"
  if [ -n "$bases" ] && [ -n "$head_sha" ]; then
    set +e
    unpushed=$(git -C "$wt" rev-list --count "$head_sha" --not $bases 2>/dev/null)
    [ $? -ne 0 ] && unpushed="?"
    set -e
    [ -z "$unpushed" ] && unpushed="?"
  fi
  # squash / rebase 假陽性排除：PR 的 headRefOid == worktree HEAD 代表被 merge 的正是這條
  # branch 的 tip，rev-list >0 純粹是 SHA 改寫。不比這個會讓每個正常 merge 都判成不可刪。
  if [ "$unpushed" != "0" ] && [ "$unpushed" != "?" ] && [ -n "$pr_oid" ] && [ "$pr_oid" = "$head_sha" ]; then
    squash_fp="squash-fp"; unpushed="0*"
  fi
  return 0
}

# 有 branch：三關全過才算可移除（判斷與舊版逐字相同）
inspect_branch() {
  n_branch=$((n_branch + 1))
  lookup_pr
  compute_unpushed
  action="keep"
  case "$state" in MERGED|CLOSED) action="remove" ;; esac
  [ "$action" = "remove" ] && [ -n "$dirty" ] && action="skip-dirty"
  [ "$action" = "remove" ] && [ "$unpushed" != "0" ] && [ "$unpushed" != "0*" ] && action="skip-unpushed"
  [ "$action" = "remove" ] && [ -n "$blocked" ] && [ "$KILL_BLOCKERS" -eq 0 ] && action="skip-blocked"
  return 0
}

# detached HEAD：沒有 branch 就沒有 PR 可查，PR 關卡改成「HEAD 是否已在某條 remote branch 上」。
# 舊版在這裡直接 continue，驗證／baseline 用的 detached worktree 永遠不會出現在輸出。
# branch -r --contains = 0 一律保留：可能是本機 merge 試驗（web-app-rca-merge）。
# 查詢失敗（pipefail）也落到 0 → 保留，故障只會往保守方向偏。
inspect_detached() {
  local n_remote
  n_detached=$((n_detached + 1))
  state="detached"; unpushed="-"
  n_remote=$(git -C "$wt" branch -r --contains "$head_sha" 2>/dev/null | wc -l | tr -d ' ') || n_remote=0
  [ -n "$head_sha" ] || n_remote=0
  remote_refs="remote=${n_remote}"
  action="remove"
  [ -n "$dirty" ] && action="skip-dirty"
  [ "$action" = "remove" ] && [ "$n_remote" -eq 0 ] && action="keep"
  [ "$action" = "remove" ] && [ -n "$blocked" ] && [ "$KILL_BLOCKERS" -eq 0 ] && action="skip-blocked"
  return 0
}

report_row() {
  local flags
  flags=$(printf '%s %s %s %s %s pr=%s last=%s size=%s' \
          "$dirty" "$blocked" "$evidence_flag" "$squash_fp" "$remote_refs" "$pr_num" "$last_commit" "$size" | tr -s ' ')
  printf '%-13s %-9s %-56s %-34s %-6s %s\n' "$action" "$state" "$wt" "$branch" "$unpushed" "$flags"
  if [ "$action" = "skip-unpushed" ] && [ "$unpushed" != "?" ]; then
    echo "    不可刪的理由 —— 以下 commit 不在任何 base 上（最多列 5 筆）："
    git -C "$wt" log --oneline -n 5 "$head_sha" --not $bases 2>/dev/null | sed 's/^/      /' || true
  fi
  if [ "$state" = "detached" ] && [ "$remote_refs" = "remote=0" ] && [ -z "$dirty" ]; then
    echo "    保留理由 —— detached HEAD 不在任何 remote branch 上（branch -r --contains = 0）"
  fi
  if [ "$action" = "skip-evidence" ]; then
    echo "    不可刪的理由 —— .verification/ 有被 gitignore 的檔案，移除會一起刪掉（最多列 5 筆）；"
    if evidence_unsupported "$evidence"; then
      echo "    其中有最上層 .verification/ 目錄以外的證據（或查詢失敗），--evidence-dir 不支援，要手動備份："
    else
      echo "    加 --evidence-dir <絕對路徑> 會先備份並比對再移除："
    fi
    printf '%s\n' "$evidence" | awk 'NR <= 5 { print "      " $0 }'
  fi
  [ -z "$guard" ] || print_guard "    "
  if [ -n "$blocked" ]; then
    echo "    佔用行程（etime 以天計＝某次 session 沒收乾淨的遺留）："
    printf '%s\n' "$blockers" | sed 's/^/      /'
  fi
  return 0
}

# 目錄已不存在、只剩 metadata：不是可刪對象（沒有東西可刪），只提示 prune。
report_orphan() {
  n_orphan=$((n_orphan + 1))
  printf '%-13s %-9s %-56s %-34s %-6s %s\n' "orphan" "-" "$wt" "$branch" "-" "目錄已不存在（metadata 殘留）"
  printf '%s\n' "$parent" >> "$TMP/orphan_repos.txt"
}

report_orphans() {
  [ "$n_orphan" -gt 0 ] || return 0
  echo "orphan ${n_orphan} 個不列入可移除。要清 metadata 請逐一手動執行（本腳本不代跑）："
  sort -u "$TMP/orphan_repos.txt" | while IFS= read -r r; do echo "  git -C \"$r\" worktree prune"; done
}

# ── 盤點 ──────────────────────────────────────────────────────────────────────────
scan_processes

# worktrees.tsv 一律是全部 repo：巢狀檢查與 --evidence-dir 的位置檢查要看得到別的 repo 的 worktree。
# targets.tsv 才是這次要處理的，--repo 只縮小它。
{ discover_repos; [ -z "$ONLY_REPO" ] || printf '%s\n' "$ONLY_REPO"; } | list_worktrees > "$TMP/worktrees.tsv"
while IFS=$'\t' read -r wt parent branch wstate; do
  [ -n "$ONLY_REPO" ] && [ "$parent" != "$ONLY_REPO" ] && continue
  printf '%s\t%s\t%s\t%s\n' "$wt" "$parent" "$branch" "$wstate"
done < "$TMP/worktrees.tsv" > "$TMP/targets.tsv"
: > "$TMP/orphan_repos.txt"

# 開跑前就檢查，不合格整個中止：等到逐一移除時才查，前面移除掉的 worktree 已經比對不到。
if [ -n "$EVIDENCE_DIR" ]; then
  rc=0; inside_any_worktree "$EVIDENCE_DIR" || rc=$?
  if [ "$rc" -ne 3 ]; then
    echo "拒絕執行：--evidence-dir 在某個 worktree 內（或無法判斷），移除時備份會一起消失：$EVIDENCE_DIR" >&2
    exit 1
  fi
fi

# fetch 失敗的 repo 記下來，check_guards 會保留它的全部 worktree；其他 repo 不受影響。
: > "$TMP/fetch_failed.txt"
# 只 fetch 真的有 linked worktree 的 repo；ROOT 下沒 worktree 的 repo 不必動。
if [ "$DO_FETCH" -eq 1 ]; then
  cut -f2 "$TMP/targets.tsv" | sort -u | while IFS= read -r parent; do
    echo "fetch: $parent"
    git -C "$parent" fetch --quiet --prune origin </dev/null || {
      echo "  ! fetch 失敗，這個 repo 的 worktree 一律保留：$parent" >&2
      printf '%s\n' "$parent" >> "$TMP/fetch_failed.txt"
    }
  done
fi

printf '\n%-13s %-9s %-56s %-34s %-6s %s\n' 動作 PR狀態 路徑 分支 未推送 標記
printf '%s\n' "$(printf -- '-%.0s' $(seq 1 150))"

removable_list="$TMP/removable.txt"; : > "$removable_list"
total=0; unknown=0; n_remove=0; n_keep=0; n_branch=0; n_detached=0; n_orphan=0

# 用 fd 3 讀清單：迴圈內的 git / gh 若意外讀 stdin，不會把剩下的清單吃掉。
while IFS=$'\t' read -r wt parent branch wstate <&3; do
  total=$((total + 1))
  if [ "$wstate" = "prunable" ] || [ ! -d "$wt" ]; then report_orphan; continue; fi
  inspect_common
  if [ "$branch" = "$DETACHED" ]; then inspect_detached; else inspect_branch; fi
  # locked 的 worktree `git worktree remove` 本來就會拒絕，先降級避免 apply 階段一排失敗。
  [ "$action" = "remove" ] && [ "$wstate" = "locked" ] && action="skip-locked"
  if [ "$action" = "remove" ] && [ -n "$evidence" ]; then
    if [ -z "$EVIDENCE_DIR" ] || evidence_unsupported "$evidence"; then action="skip-evidence"; fi
  fi
  guard=""
  if [ "$action" = "remove" ]; then
    check_guards "$wt" "$parent"
    [ -z "$guard" ] || action="$guard"
  fi
  report_row
  if [ "$action" = "remove" ]; then
    n_remove=$((n_remove + 1))
    printf '%s\t%s\t%s\t%s\n' "$wt" "$parent" "$branch" "$head_sha" >> "$removable_list"
  else
    n_keep=$((n_keep + 1))
  fi
done 3< "$TMP/targets.tsv"

echo
[ "$total" -eq 0 ] && { echo "${ONLY_REPO:-$ROOT 底下的 repo} 找不到任何 linked worktree"; exit 0; }

# 硬規則 4：整排 fallback 值＝管線壞了。把壞掉的清單交給人確認，人無從得知它是壞的。
# 分母只算有 branch、真的查了 PR 的；把 detached / orphan 算進去會稀釋比例，讓故障躲過偵測。
if [ "$unknown" -gt 0 ] && [ "$unknown" -ge $((n_branch * 2 / 3)) ]; then
  echo "中止：${n_branch} 個有 branch 的 worktree 有 ${unknown} 個 PR 狀態查不到。整排 fallback 值代表 gh 查詢壞掉" >&2
  echo "      （認證過期 / PATH / repo 解析失敗），不是真的沒有 PR。先修查詢再跑一次。" >&2
  exit 3
fi

# 變數一律用 ${} 包起來：bash 3.2 是 byte-oriented，`$var、` 會把「、」的位元組吃進變數名。
echo "盤點：共 ${total} 個（含 detached ${n_detached}、orphan ${n_orphan}），判定可移除 ${n_remove}、保留 ${n_keep}"
report_orphans

if [ "$APPLY" -eq 0 ]; then
  echo
  echo "以上為 dry-run。要實際移除請加 --fetch --apply（會逐一列出具體路徑，不用萬用字元）。"
  exit 0
fi

# --only：把 apply 時重新判定出的清單收斂回使用者核准過的集合。完整字串比對，不用萬用字元。
if [ -n "$ONLY_LIST" ]; then
  printf '%s' "$ONLY_LIST" > "$TMP/only.txt"
  : > "$TMP/removable_only.txt"
  while IFS=$'\t' read -r wt parent branch head_sha; do
    if grep -qxF -- "$wt" "$TMP/only.txt"; then
      printf '%s\t%s\t%s\t%s\n' "$wt" "$parent" "$branch" "$head_sha" >> "$TMP/removable_only.txt"
    else
      echo "略過（重新判定為 remove，但不在 --only 核准清單內）：$wt  [$branch]"
    fi
  done < "$removable_list"
  cut -f1 "$removable_list" > "$TMP/removable_paths.txt"   # 先落檔：grep -q 提早結束會讓 pipefail 誤判
  while IFS= read -r a; do
    [ -n "$a" ] || continue
    grep -qxF -- "$a" "$TMP/removable_paths.txt" || echo "警告：--only 指定的路徑這次不是 remove，未處理：$a" >&2
  done < "$TMP/only.txt"
  cp "$TMP/removable_only.txt" "$removable_list"
  n_remove=$(wc -l < "$removable_list" | tr -d ' ')
fi

[ "$n_remove" -eq 0 ] && { echo "沒有可移除的項目。"; exit 0; }

echo
echo "即將移除下列 worktree 目錄（branch 一律保留 —— 見檔頭硬規則 1）："
cut -f1 "$removable_list" | sed 's/^/  - /'
echo

removed=0; failed=0
while IFS=$'\t' read -r wt parent branch head_sha; do
  # 先 kill 行程再刪目錄。反過來做的話，行程的 cwd 已是 unlinked inode，它照樣 mkdir .next
  # 把目錄重建出來，會浪費一輪「刪掉了嗎？怎麼又在？」。
  if [ "$KILL_BLOCKERS" -eq 1 ]; then
    blockers=$(blockers_for "$wt")
    if [ -n "$blockers" ]; then
      echo "  kill 佔用行程於 ${wt}："
      printf '%s\n' "$blockers" | sed 's/^/    /'
      for p in $(printf '%s\n' "$blockers" | awk '{print $1}'); do kill "$p" 2>/dev/null || true; done
      sleep 2
    fi
  fi
  # 冪等：目錄已不存在就只補 prune metadata，重跑不會造成額外損害。
  if [ ! -d "$wt" ]; then
    git -C "$parent" worktree prune || true
    echo "  [已不存在] $wt"
    continue
  fi
  if ! secure_evidence "$wt"; then
    echo "  [失敗] $wt —— .verification/ 的證據沒有備份成功，保留不移除" >&2
    failed=$((failed + 1)); continue
  fi
  # 盤點與備份都要時間，期間可能又寫進東西，所以全部重查，而且排在備份之後、緊接移除之前。
  recheck_before_remove "$wt" "$parent" "$head_sha"
  if [ -n "$guard" ]; then
    { echo "  [失敗] $wt —— 盤點後狀態改變，保留不移除"; print_guard "    "; } >&2
    failed=$((failed + 1)); continue
  fi
  # git 自己的髒目錄檢查也受 status.showUntrackedFiles 影響，明帶設定才擋得住。
  if git -C "$parent" -c status.showUntrackedFiles=all worktree remove "$wt" 2>/dev/null; then
    echo "  [OK] $wt"
    removed=$((removed + 1))
  else
    echo "  [失敗] $wt —— 若是 'Directory not empty'，通常有行程仍以它為 cwd（加 --kill-blockers）" >&2
    failed=$((failed + 1))
  fi
done < "$removable_list"

echo
echo "已移除：$removed   失敗：$failed   （branch 全數保留）"
echo "提醒：磁碟空間要等佔用已刪除 inode 的行程結束才會真的釋放，df 的差額不是估算誤差。"
