#!/usr/bin/env bash
# Цикл ralph для одной задачи. Запускается внутри worktree задачи.
# Использование: scripts/ralph/ralph.sh docs/tasks/W1-06-shares.md [--engine claude|codex] [--model M] [--max-iter N]
set -euo pipefail

TASK_FILE=""; ENGINE="claude"; MODEL="sonnet"; MAX_ITER=12
while [[ $# -gt 0 ]]; do
  case "$1" in
    --engine) ENGINE="$2"; shift 2 ;;
    --model) MODEL="$2"; shift 2 ;;
    --max-iter) MAX_ITER="$2"; shift 2 ;;
    -h|--help) sed -n '2,4p' "$0"; exit 0 ;;
    *) TASK_FILE="$1"; shift ;;
  esac
done
[[ -f "$TASK_FILE" ]] || { echo "Нет файла задачи: $TASK_FILE" >&2; exit 64; }

ROOT="$(git rev-parse --show-toplevel)"
TASK_ID="$(basename "$TASK_FILE" | cut -d- -f1,2)"
LOG_DIR="$ROOT/.ralph/logs/$TASK_ID"; mkdir -p "$LOG_DIR"
PROMPT_TEMPLATE="$ROOT/scripts/ralph/PROMPT.md"

set_status() { sed -i -E "s/^\| Статус \| [a-z_]+ \|$/| Статус | $1 |/" "$TASK_FILE"; }
extract_verify() { awk '/^```bash verify$/{f=1;next} /^```$/{if(f){exit}} f' "$TASK_FILE"; }
render_prompt() {
  TASK_FILE="$TASK_FILE" TASK_ID="$TASK_ID" ITERATION="$1" MAX_ITER="$MAX_ITER" FEEDBACK="$2" \
  python3 -I -c '
import os, sys
t = open(sys.argv[1], encoding="utf-8").read()
for k in ("TASK_FILE", "TASK_ID", "ITERATION", "MAX_ITER"):
    t = t.replace("{{" + k + "}}", os.environ[k])
t = t.replace("{{VERIFY_FEEDBACK}}", os.environ["FEEDBACK"])
print(t)' "$PROMPT_TEMPLATE"
}
run_engine() {
  local prompt="$1" log="$2"
  case "$ENGINE" in
    claude)
      # Права: правки файлов разрешены; набор команд можно сузить через RALPH_CLAUDE_FLAGS.
      claude -p "$prompt" --model "$MODEL" ${RALPH_CLAUDE_FLAGS:---permission-mode acceptEdits --allowedTools "Bash Read Edit Write Glob Grep"} >"$log" 2>&1 || true ;;
    codex)
      printf '%s' "$prompt" | codex exec -m "$MODEL" -s workspace-write --skip-git-repo-check -C "$ROOT" \
        -c sandbox_workspace_write.network_access=true - >"$log" 2>&1 || true ;;
    *) echo "Неизвестный движок: $ENGINE" >&2; exit 64 ;;
  esac
}

set_status in_progress
FEEDBACK=""
for ((i = 1; i <= MAX_ITER; i++)); do
  log="$LOG_DIR/iter-$i.log"
  echo "[$TASK_ID] итерация $i/$MAX_ITER ($ENGINE:$MODEL)"
  run_engine "$(render_prompt "$i" "$FEEDBACK")" "$log"
  promise="$(grep -o '<promise>[A-Z_]*</promise>' "$log" | tail -1 || true)"
  FEEDBACK=""
  case "$promise" in
    "<promise>TASK_DONE</promise>")
      vlog="$LOG_DIR/verify-$i.log"
      if (cd "$ROOT" && bash -euo pipefail -c "$(extract_verify)") >"$vlog" 2>&1; then
        set_status review
        git -C "$ROOT" add -A && git -C "$ROOT" commit -qm "chore(tasks): $TASK_ID ready for review [$TASK_ID]" || true
        echo "[$TASK_ID] verify прошёл → review"; exit 0
      fi
      FEEDBACK="ВНИМАНИЕ: в прошлой итерации ты объявил TASK_DONE, но раннер запустил блок verify и он упал. Хвост лога:
\`\`\`
$(tail -n 60 "$vlog")
\`\`\`
Исправь и только потом снова объявляй готовность."
      echo "[$TASK_ID] verify упал, продолжаю" ;;
    "<promise>BLOCKED</promise>")
      set_status blocked
      git -C "$ROOT" add -A && git -C "$ROOT" commit -qm "chore(tasks): $TASK_ID blocked [$TASK_ID]" || true
      echo "[$TASK_ID] BLOCKED — см. раздел «Блокеры»"; exit 2 ;;
  esac
done
echo "[$TASK_ID] лимит итераций исчерпан"; exit 1
