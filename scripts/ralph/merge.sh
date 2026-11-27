#!/usr/bin/env bash
# Оркестратор: слияние принятых веток задач в интеграционную ветку волны и (по флагу) в main.
# Использование: merge.sh --wave N --tasks W1-01,W1-06 [--base SHA] [--promote]
# После каждого слияния — make lint test; при падении слияние останавливается.
set -euo pipefail
WAVE=""; TASKS=""; BASE=""; PROMOTE=0
while [[ $# -gt 0 ]]; do
  case "$1" in --wave) WAVE="$2"; shift 2 ;; --tasks) TASKS="$2"; shift 2 ;; --base) BASE="$2"; shift 2 ;;
    --promote) PROMOTE=1; shift ;; *) echo "Неизвестный аргумент: $1" >&2; exit 64 ;; esac
done
[[ -n "$WAVE" && -n "$TASKS" ]] || { echo "Нужны --wave и --tasks" >&2; exit 64; }
ROOT="$(git rev-parse --show-toplevel)"; cd "$ROOT"
[[ -z "$(git status --porcelain)" ]] || { echo "Рабочее дерево не чистое" >&2; exit 64; }
BASE="${BASE:-$(git rev-parse main)}"; WB="wave/$WAVE"
git show-ref -q "refs/heads/$WB" || git branch "$WB" "$BASE"
git checkout -q "$WB"
IFS=',' read -ra ids <<<"$TASKS"
for id in "${ids[@]}"; do
  echo "== merge task/$id → $WB"
  git merge --no-ff -q "task/$id" -m "merge: $id [$id]"
  make lint test
done
echo "Барьер волны: полный прогон"; make lint test
if [[ $PROMOTE -eq 1 ]]; then git checkout -q main && git merge --ff-only "$WB" && echo "main ← $WB"; fi
