#!/usr/bin/env bash
# Запуск задач волны в изолированных worktree от одной базовой ревизии.
# Использование: wave.sh (--wave N | --tasks W1-01,W1-06) [--base SHA] [--engine claude|codex] [--model M] [--parallel P] [--max-iter N] [--force]
# Волны 0 и 6 запускаются только по одной задаче (--tasks с одним ID).
set -euo pipefail

WAVE=""; TASKS=""; BASE=""; ENGINE="claude"; MODEL="sonnet"; PARALLEL=3; MAX_ITER=12; FORCE=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --wave) WAVE="$2"; shift 2 ;; --tasks) TASKS="$2"; shift 2 ;; --base) BASE="$2"; shift 2 ;;
    --engine) ENGINE="$2"; shift 2 ;; --model) MODEL="$2"; shift 2 ;; --parallel) PARALLEL="$2"; shift 2 ;;
    --max-iter) MAX_ITER="$2"; shift 2 ;; --force) FORCE=1; shift ;;
    -h|--help) sed -n '2,4p' "$0"; exit 0 ;; *) echo "Неизвестный аргумент: $1" >&2; exit 64 ;;
  esac
done
[[ "$PARALLEL" =~ ^[1-9][0-9]*$ ]] || { echo "--parallel должен быть > 0" >&2; exit 64; }
for c in git python3 timeout xargs "$ENGINE"; do command -v "$c" >/dev/null || { echo "Нет команды $c" >&2; exit 64; }; done

ROOT="$(git rev-parse --show-toplevel)"; cd "$ROOT"; shopt -s nullglob
META=(python3 -I scripts/ralph/taskmeta.py)
BASE="${BASE:-$(git rev-parse main)}"
WT_BASE="$(dirname "$ROOT")/$(basename "$ROOT")-wt"; RUN_ID="$(date +%Y%m%d-%H%M%S)"; RUN_DIR=".ralph/runs/$RUN_ID"
mkdir -p "$WT_BASE" "$RUN_DIR"

files=()
if [[ -n "$WAVE" ]]; then
  [[ "$WAVE" == 0 || "$WAVE" == 6 ]] && { echo "Волну $WAVE запускайте по одной задаче: --tasks" >&2; exit 64; }
  files=(docs/tasks/W"$WAVE"-*.md)
else
  IFS=',' read -ra ids <<<"$TASKS"
  for id in "${ids[@]}"; do m=(docs/tasks/"$id"-*.md); [[ ${#m[@]} -eq 1 ]] || { echo "Нет карточки $id" >&2; exit 64; }; files+=("${m[0]}"); done
  [[ ${#files[@]} -gt 1 && "$TASKS" =~ W[06]- ]] && { echo "Задачи волн 0 и 6 — по одной" >&2; exit 64; }
fi
[[ ${#files[@]} -gt 0 ]] || { echo "Задачи не найдены" >&2; exit 64; }

# Предусловие: все задачи более ранних волн приняты (статус done в базовой ревизии).
this_wave="$(basename "${files[0]}" | sed -E 's/^W([0-9]+)-.*/\1/')"
if [[ $FORCE -eq 0 ]]; then
  for f in docs/tasks/W*-*.md; do
    w="$(basename "$f" | sed -E 's/^W([0-9]+)-.*/\1/')"
    if (( w < this_wave )); then
      st="$(git show "$BASE:$f" 2>/dev/null | grep -oE '^\| Статус \| [a-z_]+ \|$' | awk '{print $4}')"
      [[ "$st" == done ]] || { echo "Предусловие: $f в базе имеет статус '${st:-нет}', нужен done (или --force)" >&2; exit 65; }
    fi
  done
fi

prepare_wt() {  # $1 id → путь worktree; создаёт от BASE или проверяет существующий
  local id="$1" wt="$WT_BASE/$1"
  if [[ -d "$wt" ]]; then
    [[ "$(git -C "$wt" branch --show-current)" == "task/$id" ]] || { echo "$wt не на ветке task/$id" >&2; return 1; }
    git -C "$wt" merge-base --is-ancestor "$BASE" HEAD || { echo "$wt не содержит базу $BASE" >&2; return 1; }
  else
    git worktree add -q -b "task/$id" "$wt" "$BASE"
  fi
  echo "$wt"
}

run_one() {
  local f="$1" id wt rc=0
  id="$(basename "$f" | cut -d- -f1,2)"
  st="$("${META[@]}" status "$f")"
  [[ "$st" == todo || "$st" == in_progress ]] || { echo "{\"task\":\"$id\",\"result\":\"skipped\",\"status\":\"$st\"}" >"$RUN_DIR/$id.json"; return 0; }
  wt="$(prepare_wt "$id")" || { echo "{\"task\":\"$id\",\"result\":\"worktree_error\"}" >"$RUN_DIR/$id.json"; return 1; }
  (cd "$wt" && scripts/ralph/ralph.sh "$f" --base "$BASE" --engine "$ENGINE" --model "$MODEL" --max-iter "$MAX_ITER") \
    >"$RUN_DIR/$id.out" 2>&1 || rc=$?
  case $rc in 0) r=review ;; 2) r=blocked ;; 3) r=engine_error ;; 4) r=max_iter ;; *) r="error_$rc" ;; esac
  echo "{\"task\":\"$id\",\"result\":\"$r\",\"rc\":$rc,\"worktree\":\"$wt\"}" >"$RUN_DIR/$id.json"
  echo "[$id] $r"; return "$rc"
}
export -f run_one prepare_wt; export ROOT WT_BASE BASE ENGINE MODEL MAX_ITER RUN_DIR; export META_CMD="python3 -I $ROOT/scripts/ralph/taskmeta.py"

set +e
printf '%s\n' "${files[@]}" | xargs -P "$PARALLEL" -I{} bash -c 'META=($META_CMD); run_one "$1"' _ {}
xrc=$?
set -e
echo "Итоги запуска: $RUN_DIR/*.json"
exit $(( xrc == 0 ? 0 : 1 ))
