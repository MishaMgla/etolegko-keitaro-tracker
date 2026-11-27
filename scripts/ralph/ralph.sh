#!/usr/bin/env bash
# Цикл ralph для одной задачи. Запускается внутри worktree задачи (ветка task/<ID>).
# Использование: ralph.sh <docs/tasks/WX-NN-*.md> --base <SHA> [--engine claude|codex] [--model M] [--max-iter N] [--iter-timeout SEC]
# Коды выхода: 0 review, 2 blocked, 3 engine_error, 4 max_iter, 5 ошибка карточки/окружения.
set -euo pipefail

TASK_FILE=""; BASE=""; ENGINE="claude"; MODEL="sonnet"; MAX_ITER=12; ITER_TIMEOUT=1800
while [[ $# -gt 0 ]]; do
  case "$1" in
    --base) BASE="$2"; shift 2 ;;
    --engine) ENGINE="$2"; shift 2 ;;
    --model) MODEL="$2"; shift 2 ;;
    --max-iter) MAX_ITER="$2"; shift 2 ;;
    --iter-timeout) ITER_TIMEOUT="$2"; shift 2 ;;
    -h|--help) sed -n '2,4p' "$0"; exit 0 ;;
    *) TASK_FILE="$1"; shift ;;
  esac
done
[[ -f "$TASK_FILE" && -n "$BASE" ]] || { echo "Нужны файл задачи и --base" >&2; exit 5; }

ROOT="$(git rev-parse --show-toplevel)"; cd "$ROOT"
META=(python3 -I "$ROOT/scripts/ralph/taskmeta.py")
TASK_ID="$(basename "$TASK_FILE" | cut -d- -f1,2)"
BRANCH="$(git branch --show-current)"
[[ "$BRANCH" == "task/$TASK_ID" ]] || { echo "Ожидалась ветка task/$TASK_ID, сейчас $BRANCH" >&2; exit 5; }
VERIFY="$("${META[@]}" verify "$TASK_FILE" --rev "$BASE")" || exit 5   # verify берётся из утверждённой ревизии, не из правок исполнителя
mapfile -t OWNED < <("${META[@]}" owned "$TASK_FILE") || exit 5
LOG_DIR="$ROOT/.ralph/logs/$TASK_ID"; mkdir -p "$LOG_DIR"

render_prompt() {
  TASK_FILE="$TASK_FILE" TASK_ID="$TASK_ID" ITERATION="$1" MAX_ITER="$MAX_ITER" FEEDBACK="$2" python3 -I -c '
import os, sys
t = open(sys.argv[1], encoding="utf-8").read()
for k in ("TASK_FILE", "TASK_ID", "ITERATION", "MAX_ITER"):
    t = t.replace("{{" + k + "}}", os.environ[k])
print(t.replace("{{VERIFY_FEEDBACK}}", os.environ["FEEDBACK"]))' "$ROOT/scripts/ralph/PROMPT.md"
}

# Исполнитель получает минимальное окружение: без секретов и лишних переменных.
CLEAN_ENV=(env -i "PATH=$PATH" "HOME=$HOME" "TERM=${TERM:-dumb}" "LANG=${LANG:-C.UTF-8}")
run_engine() {  # $1 prompt, $2 raw log, $3 final message file → код выхода движка
  local rc=0
  case "$ENGINE" in
    claude)
      local claude_args=(-p "$1" --model "$MODEL" --output-format json --permission-mode acceptEdits
                         --allowedTools Bash Read Edit Write Glob Grep)
      "${CLEAN_ENV[@]}" timeout "$ITER_TIMEOUT" claude "${claude_args[@]}" >"$2" 2>&1 || rc=$?
      python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("result",""))' "$2" >"$3" 2>/dev/null || : >"$3" ;;
    codex)
      printf '%s' "$1" | "${CLEAN_ENV[@]}" timeout "$ITER_TIMEOUT" codex exec -m "$MODEL" -s workspace-write \
        --skip-git-repo-check -C "$ROOT" -o "$3" - >"$2" 2>&1 || rc=$? ;;
    *) echo "Неизвестный движок $ENGINE" >&2; return 99 ;;
  esac
  return "$rc"
}

commit_owned() {  # коммитит только разрешённые пути и саму карточку
  local specs=("$TASK_FILE")
  for g in "${OWNED[@]}"; do specs+=(":(glob)$g"); done
  git add -A -- "${specs[@]}" 2>/dev/null || true
  git diff --cached --quiet || git commit -qm "$1 [$TASK_ID]"
}

"${META[@]}" set-status "$TASK_FILE" in_progress
FEEDBACK=""; engine_failures=0
for ((i = 1; i <= MAX_ITER; i++)); do
  raw="$LOG_DIR/iter-$i.log"; final="$LOG_DIR/iter-$i.final.txt"
  echo "[$TASK_ID] итерация $i/$MAX_ITER ($ENGINE:$MODEL)"
  rc=0; run_engine "$(render_prompt "$i" "$FEEDBACK")" "$raw" "$final" || rc=$?
  commit_owned "wip: итерация $i"
  FEEDBACK=""
  if [[ $rc -ne 0 ]]; then
    engine_failures=$((engine_failures + 1)); echo "[$TASK_ID] движок завершился с кодом $rc ($engine_failures подряд)"
    [[ $engine_failures -ge 3 ]] && { echo "[$TASK_ID] engine_error"; exit 3; }
    continue
  fi
  engine_failures=0
  promise="$("${META[@]}" promise "$final")"

  if violations="$("${META[@]}" check-diff "$TASK_FILE" "$BASE")"; then :; else
    FEEDBACK="ВНИМАНИЕ: изменены файлы вне раздела «Владеет». Верни их к состоянию базы (git checkout $BASE -- <файл> или удали новые):
$violations"
    echo "[$TASK_ID] нарушение владения файлами"; continue
  fi

  case "$promise" in
    TASK_DONE)
      if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
        FEEDBACK="ВНИМАНИЕ: есть незакоммиченные изменения в отслеживаемых файлах. Закоммить или откати их."; continue
      fi
      vlog="$LOG_DIR/verify-$i.log"
      if bash -e -o pipefail -c "$VERIFY" >"$vlog" 2>&1; then
        "${META[@]}" set-status "$TASK_FILE" review; commit_owned "chore(tasks): готово к ревью"
        echo "[$TASK_ID] verify прошёл → review"; exit 0
      fi
      FEEDBACK="ВНИМАНИЕ: ты объявил TASK_DONE, но раннер запустил verify из утверждённой карточки, и он упал. Хвост лога:
\`\`\`
$(tail -n 60 "$vlog")
\`\`\`
Исправь и только потом снова объявляй готовность."
      echo "[$TASK_ID] verify упал" ;;
    BLOCKED)
      "${META[@]}" set-status "$TASK_FILE" blocked; commit_owned "chore(tasks): blocked"
      echo "[$TASK_ID] blocked — см. «Блокеры»"; exit 2 ;;
    CONTINUE|NONE) : ;;
  esac
done
echo "[$TASK_ID] max_iter"; exit 4
