#!/usr/bin/env bash
# Запуск задач волны в отдельных worktree.
# Использование: scripts/ralph/wave.sh (--wave N | --tasks W1-01,W1-06) [--engine claude|codex] [--model M] [--parallel P] [--max-iter N]
set -euo pipefail

WAVE=""; TASKS=""; ENGINE="claude"; MODEL="sonnet"; PARALLEL=3; MAX_ITER=12
while [[ $# -gt 0 ]]; do
  case "$1" in
    --wave) WAVE="$2"; shift 2 ;;
    --tasks) TASKS="$2"; shift 2 ;;
    --engine) ENGINE="$2"; shift 2 ;;
    --model) MODEL="$2"; shift 2 ;;
    --parallel) PARALLEL="$2"; shift 2 ;;
    --max-iter) MAX_ITER="$2"; shift 2 ;;
    -h|--help) sed -n '2,3p' "$0"; exit 0 ;;
    *) echo "Неизвестный аргумент: $1" >&2; exit 64 ;;
  esac
done

ROOT="$(git rev-parse --show-toplevel)"; cd "$ROOT"
WT_BASE="$(dirname "$ROOT")/$(basename "$ROOT")-wt"; mkdir -p "$WT_BASE" .ralph

files=()
if [[ -n "$WAVE" ]]; then
  while IFS= read -r f; do files+=("$f"); done < <(ls docs/tasks/W"$WAVE"-*.md 2>/dev/null)
elif [[ -n "$TASKS" ]]; then
  IFS=',' read -ra ids <<<"$TASKS"
  for id in "${ids[@]}"; do files+=("$(ls docs/tasks/"$id"-*.md)"); done
fi
[[ ${#files[@]} -gt 0 ]] || { echo "Задачи не найдены" >&2; exit 64; }

run_one() {
  local f="$1" id wt
  id="$(basename "$f" | cut -d- -f1,2)"; wt="$WT_BASE/$id"
  if ! grep -qE '^\| Статус \| (todo|in_progress) \|$' "$f"; then echo "[$id] пропущена (статус не todo/in_progress)"; return 0; fi
  [[ -d "$wt" ]] || git worktree add -q -b "task/$id" "$wt" main
  ( cd "$wt" && scripts/ralph/ralph.sh "$f" --engine "$ENGINE" --model "$MODEL" --max-iter "$MAX_ITER" ) \
    >"$ROOT/.ralph/$id.out" 2>&1
  local rc=$?
  echo "$id rc=$rc" >>"$ROOT/.ralph/results.txt"; echo "[$id] завершена, код $rc"
}
export -f run_one; export ROOT WT_BASE ENGINE MODEL MAX_ITER
printf '%s\n' "${files[@]}" | xargs -P "$PARALLEL" -I{} bash -c 'run_one "$@" || true' _ {}
echo "Готово. Итоги: .ralph/results.txt, статусы: scripts/ralph/status.sh"
