#!/usr/bin/env bash
# Цикл ralph для одной задачи. Запускается внутри подготовленного worktree задачи (ветка task/<ID>).
# Использование: ralph.sh <docs/tasks/WX-NN-*.md> --base <SHA> [--engine claude|codex] [--model M] [--max-iter N] [--iter-timeout SEC]
# Коды: 0 review, 2 blocked, 3 engine_error, 4 max_iter, 5 ошибка карточки/окружения.
# Итог пишется в .ralph/logs/<ID>/result.json (result, reason, sha).
set -euo pipefail

TASK_FILE=""; BASE=""; ENGINE="claude"; MODEL="sonnet"; MAX_ITER=12; ITER_TIMEOUT=1800; VERIFY_TIMEOUT=1800; VERIFY_ONLY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --base) BASE="$2"; shift 2 ;; --engine) ENGINE="$2"; shift 2 ;; --model) MODEL="$2"; shift 2 ;;
    --max-iter) MAX_ITER="$2"; shift 2 ;; --iter-timeout) ITER_TIMEOUT="$2"; shift 2 ;;
    --verify-only) VERIFY_ONLY=1; shift ;;  # оркестратор: без движка — проверить границы, verify и выставить review
    -h|--help) sed -n '2,5p' "$0"; exit 0 ;; *) TASK_FILE="$1"; shift ;;
  esac
done
[[ -f "$TASK_FILE" && -n "$BASE" ]] || { echo "Нужны файл задачи и --base" >&2; exit 5; }

ROOT="$(git rev-parse --show-toplevel)"; cd "$ROOT"
TM="$ROOT/scripts/ralph/taskmeta.py"; tm() { python3 -I "$TM" "$@"; }
TASK_ID="$(basename "$TASK_FILE" | cut -d- -f1,2)"
LOG_DIR="$ROOT/.ralph/logs/$TASK_ID"; mkdir -p "$LOG_DIR"
result() {  # $1 result, $2 reason, $3 код выхода
  python3 -I -c 'import json,sys; json.dump({"task":sys.argv[1],"result":sys.argv[2],"reason":sys.argv[3],"sha":sys.argv[4]},open(sys.argv[5],"w"),ensure_ascii=False)' \
    "$TASK_ID" "$1" "$2" "$(git rev-parse HEAD)" "$LOG_DIR/result.json"
  echo "[$TASK_ID] $1: $2"; exit "$3"
}
[[ "$(git branch --show-current)" == "task/$TASK_ID" ]] || result env_error "ожидалась ветка task/$TASK_ID" 5
BASE="$(git rev-parse --verify "$BASE^{commit}")" || result env_error "база не найдена" 5
VERIFY="$(tm verify "$TASK_FILE" --rev "$BASE")" || result card_error "нет единственного непустого verify в базе" 5
OWNED_RAW="$(tm owned "$TASK_FILE" --rev "$BASE")" || result card_error "нет блока owned в базе" 5
mapfile -t OWNED <<<"$OWNED_RAW"; [[ ${#OWNED[@]} -gt 0 && -n "${OWNED[0]}" ]] || result card_error "пустой owned" 5

render_prompt() {
  TASK_FILE="$TASK_FILE" TASK_ID="$TASK_ID" ITERATION="$1" MAX_ITER="$MAX_ITER" FEEDBACK="$2" python3 -I -c '
import os, sys
t = open(sys.argv[1], encoding="utf-8").read()
for k in ("TASK_FILE", "TASK_ID", "ITERATION", "MAX_ITER"):
    t = t.replace("{{" + k + "}}", os.environ[k])
print(t.replace("{{VERIFY_FEEDBACK}}", os.environ["FEEDBACK"]))' "$ROOT/scripts/ralph/PROMPT.md"
}

# Минимальное окружение исполнителя: PATH/HOME/локаль + только переменные авторизации движков.
CLEAN_ENV=(env -i "PATH=$PATH" "HOME=$HOME" "TERM=${TERM:-dumb}" "LANG=${LANG:-C.UTF-8}")
for v in ${RALPH_PASS_ENV:-CODEX_HOME XDG_CONFIG_HOME XDG_DATA_HOME ANTHROPIC_API_KEY OPENAI_API_KEY CLAUDE_CONFIG_DIR}; do
  [[ -n "${!v:-}" ]] && CLEAN_ENV+=("$v=${!v}")
done
run_engine() {  # $1 prompt, $2 raw log, $3 final message file → код выхода движка
  local rc=0; rm -f "$3"
  case "$ENGINE" in
    claude)
      local args=(-p "$1" --model "$MODEL" --output-format json --permission-mode acceptEdits --allowedTools Bash Read Edit Write Glob Grep)
      "${CLEAN_ENV[@]}" timeout "$ITER_TIMEOUT" claude "${args[@]}" >"$2" 2>&1 || rc=$?
      python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("result",""))' "$2" >"$3" 2>/dev/null || : >"$3" ;;
    codex)
      printf '%s' "$1" | "${CLEAN_ENV[@]}" timeout "$ITER_TIMEOUT" codex exec -m "$MODEL" -s workspace-write \
        --skip-git-repo-check -C "$ROOT" -o "$3" - >"$2" 2>&1 || rc=$? ;;
    script)  # для самотеста раннера: $RALPH_ENGINE_SCRIPT получает промпт на stdin, пишет финальный ответ в $3
      printf '%s' "$1" | timeout "$ITER_TIMEOUT" "$RALPH_ENGINE_SCRIPT" "$3" >"$2" 2>&1 || rc=$? ;;
    *) return 99 ;;
  esac
  return "$rc"
}

commit_owned() {  # проверка границ ДО коммита (индекс + дерево + неотслеживаемые); если всё в «Владеет» — коммит всего
  local v; if ! v="$(tm check-diff "$TASK_FILE" "$BASE")"; then printf '%s' "$v"; return 1; fi
  git add -A
  git diff --cached --quiet || git commit -qm "$1 [$TASK_ID]"
}

if [[ $VERIFY_ONLY -eq 1 ]]; then
  v="$(commit_owned "wip: незакоммиченное перед проверкой оркестратора")" || result max_iter "нарушение владения: $v" 4
  vlog="$LOG_DIR/verify-orchestrator-only.log"
  if timeout "$VERIFY_TIMEOUT" bash -e -o pipefail -c "$VERIFY" >"$vlog" 2>&1 && [[ -z "$(git status --porcelain)" ]]; then
    tm set-status "$TASK_FILE" review; commit_owned "chore(tasks): готово к ревью (проверка оркестратора)" >/dev/null; result review "verify прошёл (verify-only)" 0
  fi
  result max_iter "verify упал (verify-only), см. $vlog" 4
fi
tm set-status "$TASK_FILE" in_progress
FEEDBACK=""; engine_failures=0; last_reason="нет готовности"
for ((i = 1; i <= MAX_ITER; i++)); do
  raw="$LOG_DIR/iter-$i.log"; final="$LOG_DIR/iter-$i.final.txt"
  echo "[$TASK_ID] итерация $i/$MAX_ITER ($ENGINE:$MODEL)"
  rc=0; run_engine "$(render_prompt "$i" "$FEEDBACK")" "$raw" "$final" || rc=$?
  if grep -qE 'usage_limit_reached|rate_limit_error' "$raw"; then  # лимит аккаунта — не сбой задачи: ждём и повторяем итерацию
    limit_waits=$(( ${limit_waits:-0} + 1 ))
    [[ $limit_waits -le ${RALPH_LIMIT_MAX_WAITS:-40} ]] || result engine_error "лимит не сбросился" 3
    echo "[$TASK_ID] лимит использования, жду ${RALPH_LIMIT_WAIT:-600} с (попытка $limit_waits)"; sleep "${RALPH_LIMIT_WAIT:-600}"
    i=$((i - 1)); continue
  fi
  FEEDBACK=""
  if ! violations="$(commit_owned "wip: итерация $i")"; then
    last_reason="нарушение владения"
    FEEDBACK="ВНИМАНИЕ: изменены файлы вне «Владеет». Верни их к базе (git checkout $BASE -- <файл>) или удали новые, ничего не коммить вне списка:
$violations"; continue
  fi
  if [[ $rc -ne 0 ]]; then
    engine_failures=$((engine_failures + 1)); last_reason="движок завершился с кодом $rc"
    [[ $engine_failures -ge 3 ]] && result engine_error "$last_reason (3 раза подряд)" 3
    continue
  fi
  engine_failures=0
  case "$(tm promise "$final")" in
    TASK_DONE)
      [[ -z "$(git status --porcelain)" ]] || { last_reason="грязное дерево"; FEEDBACK="ВНИМАНИЕ: в дереве остались изменения вне «Владеет» или неотслеживаемые файлы. Убери их."; continue; }
      head_before="$(git rev-parse HEAD)"; vlog="$LOG_DIR/verify-$i.log"
      if timeout "$VERIFY_TIMEOUT" bash -e -o pipefail -c "$VERIFY" >"$vlog" 2>&1 \
         && [[ "$(git rev-parse HEAD)" == "$head_before" && -z "$(git status --porcelain)" ]]; then
        tm set-status "$TASK_FILE" review; commit_owned "chore(tasks): готово к ревью" >/dev/null
        result review "verify прошёл" 0
      fi
      last_reason="verify упал или изменил дерево"
      FEEDBACK="ВНИМАНИЕ: ты объявил TASK_DONE, но verify из утверждённой карточки упал (или изменил файлы). Хвост лога:
\`\`\`
$(tail -n 60 "$vlog")
\`\`\`
Исправь и только потом снова объявляй готовность." ;;
    BLOCKED) tm set-status "$TASK_FILE" blocked; commit_owned "chore(tasks): blocked" >/dev/null || true; result blocked "см. «Блокеры»" 2 ;;
    *) : ;;
  esac
done
result max_iter "$last_reason" 4
