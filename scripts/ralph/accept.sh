#!/usr/bin/env bash
# Оркестратор: после merge.sh --promote отметить задачи done в main, запушить, убрать worktree и ветки задач.
# Использование: accept.sh W0-01[,W0-02...]
set -euo pipefail
ROOT="$(git rev-parse --show-toplevel)"; cd "$ROOT"; TM="scripts/ralph/taskmeta.py"
[[ "$(git branch --show-current)" == main ]] || git checkout -q main
IFS=',' read -ra ids <<<"$1"
for id in "${ids[@]}"; do
  f="$(ls docs/tasks/"$id"-*.md)"; python3 -I "$TM" set-status "$f" done; git add "$f"
done
git commit -qm "chore(tasks): accepted ${ids[*]}" && git push -q origin main
WT_BASE="$(dirname "$ROOT")/$(basename "$ROOT")-wt"
for id in "${ids[@]}"; do
  git worktree remove --force "$WT_BASE/$id" 2>/dev/null || true
  git branch -D -q "task/$id" 2>/dev/null || true
done
for b in $(git branch --format='%(refname:short)' | grep '^wave/'); do git merge-base --is-ancestor "$b" main && git branch -D -q "$b"; done
echo "accepted: ${ids[*]}"
