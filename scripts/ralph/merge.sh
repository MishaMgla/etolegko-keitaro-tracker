#!/usr/bin/env bash
# Оркестратор: приёмка конкретных SHA задач волны в интеграционную ветку wave/N, барьер, продвижение main.
# Использование: merge.sh --wave N --run .ralph/runs/<RUN> [--tasks W1-01,W1-06] [--promote] [--skip-orchestrator-checks]
# Волны 0 и 6 — последовательные: --tasks ровно одна задача, --promote продвигает main после неё одной.
# Остальные волны: --promote только если в wave/N слиты merge-коммиты с принятым SHA для КАЖДОЙ задачи волны.
set -euo pipefail
WAVE=""; RUN=""; TASKS=""; PROMOTE=0; ORCH=1
while [[ $# -gt 0 ]]; do
  case "$1" in --wave) WAVE="$2"; shift 2 ;; --run) RUN="$2"; shift 2 ;; --tasks) TASKS="$2"; shift 2 ;;
    --promote) PROMOTE=1; shift ;; --skip-orchestrator-checks) ORCH=0; shift ;; *) echo "Неизвестный аргумент: $1" >&2; exit 64 ;; esac
done
[[ -n "$WAVE" && -f "$RUN/base" ]] || { echo "Нужны --wave и --run с файлом base" >&2; exit 64; }
ROOT="$(git rev-parse --show-toplevel)"; cd "$ROOT"; TM="scripts/ralph/taskmeta.py"
[[ -z "$(git status --porcelain)" ]] || { echo "Рабочее дерево не чистое" >&2; exit 64; }
BASE="$(cat "$RUN/base")"; WB="wave/$WAVE"
card_of() { git ls-tree --name-only "$BASE" docs/tasks/ | grep -E "/$1-" | head -1; }
accepted_sha() {  # SHA из result.json с result=review, иначе пусто
  python3 -I -c 'import json,sys
try:
    d=json.load(open(sys.argv[1])); print(d["sha"] if d.get("result")=="review" else "")
except Exception: print("")' "$RUN/$1.json"
}
mapfile -t all_ids < <(git ls-tree --name-only "$BASE" docs/tasks/ | grep -E "/W$WAVE-[0-9]+-" | xargs -n1 basename | cut -d- -f1,2)
if [[ -n "$TASKS" ]]; then IFS=',' read -ra ids <<<"$TASKS"; else ids=("${all_ids[@]}"); fi
if [[ "$WAVE" =~ ^[06]$ ]]; then [[ ${#ids[@]} -eq 1 ]] || { echo "Волны 0 и 6: ровно одна задача" >&2; exit 64; }; required=("${ids[@]}"); else required=("${all_ids[@]}"); fi

git show-ref -q "refs/heads/$WB" || git branch "$WB" "$BASE"
git checkout -q "$WB"
for id in "${ids[@]}"; do
  card="$(card_of "$id")"; sha="$(accepted_sha "$id")"
  [[ -n "$card" && -n "$sha" ]] || { echo "$id: нет карточки или принятого результата review" >&2; exit 66; }
  [[ "$(git rev-parse "task/$id")" == "$sha" ]] || { echo "$id: tip ветки не равен принятому SHA $sha" >&2; exit 66; }
  if ! bad="$(python3 -I "$TM" check-range "$card" "$BASE" "$sha")"; then echo "$id: изменения вне «Владеет»:"; echo "$bad"; exit 66; fi
  if git merge-base --is-ancestor "$sha" HEAD; then echo "== $id уже слит"; continue; fi
  echo "== merge $id ($sha)"; git merge --no-ff -q "$sha" -m "merge: $id [$id]"
done

if make -n setup >/dev/null 2>&1; then echo "== подготовка окружения (make setup)"; make setup >/dev/null; fi
echo "== барьер: verify всех слитых задач на объединённом снимке"
for id in "${ids[@]}"; do
  cmds="$(python3 -I "$TM" verify "$(card_of "$id")" --rev "$BASE")" || { echo "$id: нет verify" >&2; exit 66; }
  bash -e -o pipefail -c "$cmds"
done
make lint
make test
if [[ -x scripts/gen_types.sh ]]; then make types; git diff --exit-code frontend/src/api/schema.d.ts; fi
if [[ $ORCH -eq 1 ]]; then
  for id in "${ids[@]}"; do
    cmds="$(python3 -I "$TM" verify-orchestrator "$(card_of "$id")" --rev "$BASE")"
    [[ -z "$cmds" ]] || { echo "== проверки оркестратора $id"; bash -e -o pipefail -c "$cmds"; }
  done
fi

if [[ $PROMOTE -eq 1 ]]; then
  for id in "${required[@]}"; do  # засчитывается только merge-коммит, чей второй родитель — принятый SHA
    sha="$(accepted_sha "$id")"
    [[ -n "$sha" ]] && git rev-list --merges --parents "$BASE..$WB" | awk '{print $3}' | grep -qx "$sha" \
      || { echo "Волна неполная: $id не слит с принятым SHA" >&2; exit 67; }
  done
  git checkout -q main && git merge --ff-only -q "$WB" && echo "main ← $WB"
fi
