#!/usr/bin/env bash
# Запуск задач одной волны в изолированных worktree от одной фиксированной базы (SHA).
# Использование: wave.sh (--wave N | --tasks W1-01,W1-06) [--base REF] [--engine claude|codex] [--model M] [--parallel P] [--max-iter N] [--force]
# Волны 0 и 6 — только по одной задаче. Новый worktree готовится `make setup` (сеть, на стороне оркестратора).
set -euo pipefail
WAVE=""; TASKS=""; BASE="main"; ENGINE="claude"; MODEL="sonnet"; PARALLEL=3; MAX_ITER=12; FORCE=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --wave) WAVE="$2"; shift 2 ;; --tasks) TASKS="$2"; shift 2 ;; --base) BASE="$2"; shift 2 ;;
    --engine) ENGINE="$2"; shift 2 ;; --model) MODEL="$2"; shift 2 ;; --parallel) PARALLEL="$2"; shift 2 ;;
    --max-iter) MAX_ITER="$2"; shift 2 ;; --force) FORCE=1; shift ;;
    -h|--help) sed -n '2,4p' "$0"; exit 0 ;; *) echo "Неизвестный аргумент: $1" >&2; exit 64 ;;
  esac
done
[[ "$PARALLEL" =~ ^[1-9][0-9]*$ ]] || { echo "--parallel должен быть > 0" >&2; exit 64; }
for c in git python3 timeout xargs make "$ENGINE"; do command -v "$c" >/dev/null || { echo "Нет команды $c" >&2; exit 64; }; done
ROOT="$(git rev-parse --show-toplevel)"; cd "$ROOT"; shopt -s nullglob
TM="$ROOT/scripts/ralph/taskmeta.py"
BASE="$(git rev-parse --verify "$BASE^{commit}")"
WT_BASE="$(dirname "$ROOT")/$(basename "$ROOT")-wt"; RUN_DIR="$ROOT/.ralph/runs/$(date +%Y%m%d-%H%M%S)"; mkdir -p "$WT_BASE" "$RUN_DIR"
echo "$BASE" >"$RUN_DIR/base"

ids=()
if [[ -n "$WAVE" ]]; then
  [[ "$WAVE" == 0 || "$WAVE" == 6 ]] && { echo "Волну $WAVE запускайте по одной задаче (--tasks)" >&2; exit 64; }
  while IFS= read -r f; do ids+=("$(basename "$f" | cut -d- -f1,2)"); done < <(git ls-tree --name-only "$BASE" docs/tasks/ | grep -E "/W$WAVE-[0-9]+-")
else
  IFS=',' read -ra ids <<<"$TASKS"
fi
[[ ${#ids[@]} -gt 0 ]] || { echo "Задачи не найдены" >&2; exit 64; }
waves="$(printf '%s\n' "${ids[@]}" | cut -c2 | sort -u)"
[[ "$(wc -l <<<"$waves")" -eq 1 ]] || { echo "Задачи разных волн в одном запуске" >&2; exit 64; }
this_wave="$waves"
[[ ${#ids[@]} -gt 1 && "$this_wave" =~ ^[06]$ ]] && { echo "Волны 0 и 6 — по одной задаче" >&2; exit 64; }

card_of() { git ls-tree --name-only "$BASE" docs/tasks/ | grep -E "/$1-" | head -1; }
for id in "${ids[@]}"; do [[ -n "$(card_of "$id")" ]] || { echo "Нет карточки $id в базе" >&2; exit 64; }; done
if [[ $FORCE -eq 0 ]]; then  # все задачи предыдущих волн приняты в базе
  while IFS= read -r f; do
    w="$(basename "$f" | cut -c2)"; (( w < this_wave )) || continue
    st="$(python3 -I "$TM" status "$f" --rev "$BASE")"
    [[ "$st" == done ]] || { echo "Предусловие: $f в базе — '$st', нужен done (или --force)" >&2; exit 65; }
  done < <(git ls-tree --name-only "$BASE" docs/tasks/ | grep -E '/W[0-9]-[0-9]+-')
fi

run_one() {
  local id="$1" f wt rc=0 st r
  f="$(git -C "$ROOT" ls-tree --name-only "$BASE" docs/tasks/ | grep -E "/$id-" | head -1)"
  wt="$WT_BASE/$id"
  if ! st="$(python3 -I "$TM" status "$f" --rev "$BASE")"; then r=card_error; rc=5
  elif [[ "$st" != todo && "$st" != in_progress ]]; then r="skipped_$st"
  else
    if [[ -d "$wt" ]]; then
      if [[ "$(git -C "$wt" branch --show-current)" != "task/$id" ]] || ! git -C "$wt" merge-base --is-ancestor "$BASE" HEAD \
         || [[ -n "$(git -C "$wt" status --porcelain)" ]]; then r=worktree_error; rc=5; fi
    else
      git -C "$ROOT" worktree add -q -b "task/$id" "$wt" "$BASE" || { r=worktree_error; rc=5; }
    fi
    # Подготовка окружения: только если в базе уже есть цель setup (у W0-01 её ещё нет); маркер — чтобы повтор не пропустил упавший setup.
    if [[ -z "${r:-}" && ! -f "$wt/.ralph/setup.ok" ]] && (cd "$wt" && make -n setup >/dev/null 2>&1); then
      if (cd "$wt" && make setup >"$RUN_DIR/$id.setup.log" 2>&1); then mkdir -p "$wt/.ralph" && : >"$wt/.ralph/setup.ok"; else r=setup_error; rc=5; fi
    fi
    rm -f "$wt/.ralph/logs/$id/result.json"   # не подхватить итог прошлого запуска
    if [[ -z "${r:-}" ]]; then
      (cd "$wt" && scripts/ralph/ralph.sh "$f" --base "$BASE" --engine "$ENGINE" --model "$MODEL" --max-iter "$MAX_ITER") >"$RUN_DIR/$id.out" 2>&1 || rc=$?
      cp "$wt/.ralph/logs/$id/result.json" "$RUN_DIR/$id.json" 2>/dev/null || true
      case $rc in 0) r=review ;; 2) r=blocked ;; 3) r=engine_error ;; 4) r=max_iter ;; *) r="error_$rc" ;; esac
    fi
  fi
  [[ -f "$RUN_DIR/$id.json" ]] || echo "{\"task\":\"$id\",\"result\":\"$r\"}" >"$RUN_DIR/$id.json"
  echo "[$id] $r"; return "$rc"
}
export -f run_one; export ROOT TM BASE WT_BASE RUN_DIR ENGINE MODEL MAX_ITER
set +e; printf '%s\n' "${ids[@]}" | xargs -P "$PARALLEL" -I{} bash -c 'run_one "$1"' _ {}; xrc=$?; set -e
echo "Итоги: $RUN_DIR"; exit $(( xrc == 0 ? 0 : 1 ))
