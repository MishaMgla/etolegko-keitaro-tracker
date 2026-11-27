#!/usr/bin/env bash
# Оркестратор: приёмка конкретных SHA задач волны в интеграционную ветку wave/N, барьер, продвижение main.
# Использование: merge.sh --wave N --run .ralph/runs/<RUN> [--tasks W1-01,W1-06] [--promote] [--orchestrator-checks]
# Принимается только ветка, чей tip == SHA из result.json с result=review, а дифф лежит во «Владеет».
set -euo pipefail
WAVE=""; RUN=""; TASKS=""; PROMOTE=0; ORCH=0
while [[ $# -gt 0 ]]; do
  case "$1" in --wave) WAVE="$2"; shift 2 ;; --run) RUN="$2"; shift 2 ;; --tasks) TASKS="$2"; shift 2 ;;
    --promote) PROMOTE=1; shift ;; --orchestrator-checks) ORCH=1; shift ;; *) echo "Неизвестный аргумент: $1" >&2; exit 64 ;; esac
done
[[ -n "$WAVE" && -d "$RUN" ]] || { echo "Нужны --wave и --run" >&2; exit 64; }
ROOT="$(git rev-parse --show-toplevel)"; cd "$ROOT"; TM="scripts/ralph/taskmeta.py"
[[ -z "$(git status --porcelain)" ]] || { echo "Рабочее дерево не чистое" >&2; exit 64; }
BASE="$(cat "$RUN/base")"; WB="wave/$WAVE"
all_ids=$(git ls-tree --name-only "$BASE" docs/tasks/ | grep -E "/W$WAVE-[0-9]+-" | xargs -n1 basename | cut -d- -f1,2)
if [[ -n "$TASKS" ]]; then IFS=',' read -ra ids <<<"$TASKS"; else mapfile -t ids <<<"$all_ids"; fi
git show-ref -q "refs/heads/$WB" || git branch "$WB" "$BASE"
git checkout -q "$WB"
for id in "${ids[@]}"; do
  j="$RUN/$id.json"; card="$(git ls-tree --name-only "$BASE" docs/tasks/ | grep -E "/$id-")"
  read -r res sha < <(python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("result"), d.get("sha",""))' "$j")
  [[ "$res" == review ]] || { echo "$id: результат $res — не принимается" >&2; exit 66; }
  [[ "$(git rev-parse "task/$id")" == "$sha" ]] || { echo "$id: tip ветки не равен принятому SHA $sha" >&2; exit 66; }
  if bad="$(python3 -I "$TM" check-range "$card" "$BASE" "$sha")"; then :; else echo "$id: изменения вне «Владеет»:"; echo "$bad"; exit 66; fi
  echo "== merge $id ($sha)"; git merge --no-ff -q "$sha" -m "merge: $id [$id]"
  bash -e -o pipefail -c "$(python3 -I "$TM" verify "$card" --rev "$BASE")"   # verify задачи на объединённом снимке
done
echo "== барьер волны"; make lint test
make types && git diff --exit-code frontend/src/api/schema.d.ts
if [[ $ORCH -eq 1 ]]; then
  for id in "${ids[@]}"; do card="$(git ls-tree --name-only "$BASE" docs/tasks/ | grep -E "/$id-")"
    cmds="$(python3 -I "$TM" verify-orchestrator "$card" --rev "$BASE")"; [[ -z "$cmds" ]] || { echo "== orchestrator checks $id"; bash -e -o pipefail -c "$cmds"; }
  done
fi
if [[ $PROMOTE -eq 1 ]]; then
  merged=$(git log --format=%s "$BASE..$WB" | grep -oE '^merge: W[0-9]-[0-9]+' | cut -d' ' -f2 | sort -u)
  missing=$(comm -23 <(sort -u <<<"$all_ids") <(echo "$merged"))
  [[ -z "$missing" ]] || { echo "Волна неполная, не слиты: $missing" >&2; exit 67; }
  git checkout -q main && git merge --ff-only -q "$WB" && echo "main ← $WB"
fi
