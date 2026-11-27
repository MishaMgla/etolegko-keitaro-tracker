#!/usr/bin/env bash
# Сводка: статус принятия (main) и результат последнего запуска исполнителя.
set -euo pipefail
ROOT="$(git rev-parse --show-toplevel)"; cd "$ROOT"; shopt -s nullglob
last_run="$(ls -1d .ralph/runs/* 2>/dev/null | tail -1 || true)"
printf '%-8s %-12s %s\n' "ID" "MAIN" "ПОСЛЕДНИЙ ЗАПУСК"
for f in docs/tasks/W*-*.md; do
  id="$(basename "$f" | cut -d- -f1,2)"
  st="$(python3 -I scripts/ralph/taskmeta.py status "$f")"
  run="-"; [[ -n "$last_run" && -f "$last_run/$id.json" ]] && run="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["result"])' "$last_run/$id.json")"
  printf '%-8s %-12s %s\n' "$id" "$st" "$run"
done
