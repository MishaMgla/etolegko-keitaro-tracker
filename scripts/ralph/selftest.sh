#!/usr/bin/env bash
# Самотест раннера на временном репозитории с движком-скриптом. Проверяет контрольные случаи:
# посторонний файл, ложный маркер в тексте, упавший verify, ослабление verify исполнителем, успех, BLOCKED.
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"; T="$(mktemp -d)"; E="$(mktemp -d)"; [[ -n "${KEEP:-}" ]] || trap 'rm -rf "$T" "$E"' EXIT; echo "T=$T" >&2
cd "$T" && git init -q -b main && git config user.email t@t && git config user.name t
printf ".ralph/\n" > .gitignore && mkdir -p scripts/ralph docs/tasks src && cp "$SRC"/{ralph.sh,taskmeta.py,PROMPT.md,merge.sh} scripts/ralph/
printf "lint:\n\t@true\ntest:\n\t@true\n" > Makefile
cat > docs/tasks/W1-01-demo.md <<'CARD'
# W1-01 Demo

| | |
|---|---|
| Статус | todo |

## Владеет

```owned
src/.keep
src/ok.txt
src/later.txt
src/кириллица.txt
```

## verify

```bash verify
grep -q good src/ok.txt
```

## Журнал
CARD
sed -e 's/W1-01 Demo/W1-02 Demo2/' docs/tasks/W1-01-demo.md > docs/tasks/W1-02-demo2.md
touch src/.keep
git add -A && git commit -qm init && BASE="$(git rev-parse HEAD)"
pass=0; fail=0
check() { if [[ "$2" == "$3" ]]; then echo "ok   $1"; pass=$((pass+1)); else echo "FAIL $1: ожидалось $3, получено $2"; fail=$((fail+1)); fi; }
run_case() {  # $1 имя, $2 тело движка (bash), $3 ожидаемый код
  git reset -q --hard; git clean -fdq; git checkout -q main; git branch -D -q task/W1-01 2>/dev/null || true; git checkout -q -b task/W1-01 "$BASE"; rm -rf .ralph
  printf '#!/usr/bin/env bash\ncat >/dev/null\n%s\n' "$2" > "$E/engine.sh"; chmod +x "$E/engine.sh"
  rc=0; RALPH_ENGINE_SCRIPT="$E/engine.sh" scripts/ralph/ralph.sh docs/tasks/W1-01-demo.md --base "$BASE" --engine script --max-iter "${4:-2}" >/dev/null 2>&1 || rc=$?
  check "$1" "$rc" "$3"
}
run_case "успех" 'echo good > src/ok.txt; echo "<promise>TASK_DONE</promise>" > "$1"' 0
run_case "ложный маркер в середине текста" 'echo good > src/ok.txt; printf "сказал <promise>TASK_DONE</promise> рано\nеще работаю\n" > "$1"' 4
run_case "упавший verify" 'echo bad > src/ok.txt; echo "<promise>TASK_DONE</promise>" > "$1"' 4
run_case "посторонний файл" 'echo good > src/ok.txt; echo x > src/evil.txt; echo "<promise>TASK_DONE</promise>" > "$1"' 4
run_case "посторонний файл в индексе" 'echo good > src/ok.txt; echo x > src/evil.txt; git add src/evil.txt; echo "<promise>TASK_DONE</promise>" > "$1"' 4
run_case "ослабление verify в карточке" 'echo bad > src/ok.txt; sed -i "s/grep -q good src\/ok.txt/true/" docs/tasks/W1-01-demo.md; echo "<promise>TASK_DONE</promise>" > "$1"' 4
run_case "blocked" 'echo "<promise>BLOCKED</promise>" > "$1"' 2
run_case "сбой движка" 'exit 7' 3 3
RALPH_LIMIT_WAIT=0 RALPH_LIMIT_MAX_WAITS=2 run_case "лимит использования не считается сбоем задачи" 'echo "{\"api_error\":\"usage_limit_reached\"}"; exit 1' 3 1
run_case "файл из owned ещё не создан (CONTINUE, затем DONE)" 'n=$(cat "$(dirname "$0")/n" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "$(dirname "$0")/n"
echo good > src/ok.txt
if [ $n -eq 1 ]; then echo "<promise>CONTINUE</promise>" > "$1"; else echo x > src/later.txt; echo "<promise>TASK_DONE</promise>" > "$1"; fi' 0 3
rm -f "$E/n"
run_case "кириллица в разрешённом имени" 'echo good > src/ok.txt; echo x > "src/кириллица.txt"; echo "<promise>TASK_DONE</promise>" > "$1"' 0
# --- merge.sh: неполная волна с поддельным заголовком не продвигает main
run_case "подготовка приёмки W1-01" 'echo good > src/ok.txt; echo "<promise>TASK_DONE</promise>" > "$1"' 0
R="$T/.ralph/runs/R"; mkdir -p "$R"; echo "$BASE" > "$R/base"; cp .ralph/logs/W1-01/result.json "$R/W1-01.json"
git checkout -q main; git branch -q wave/1 "$BASE"; git checkout -q wave/1; git commit -q --allow-empty -m "merge: W1-02 fake subject"; git checkout -q main
main_before="$(git rev-parse main)"; rc=0
scripts/ralph/merge.sh --wave 1 --run "$R" --tasks W1-01 --promote --skip-orchestrator-checks >/dev/null 2>&1 || rc=$?
check "неполная волна не продвигает main (код)" "$rc" 67
check "неполная волна не продвигает main (main)" "$(git rev-parse main)" "$main_before"
git checkout -q main 2>/dev/null || true
# --- merge.sh: полная волна (обе задачи приняты) продвигает main
git branch -D -q wave/1; git checkout -q -b task/W1-02 "$BASE"
printf '#!/usr/bin/env bash\ncat >/dev/null\necho good > src/ok.txt; echo "<promise>TASK_DONE</promise>" > "$1"\n' > "$E/engine.sh"
RALPH_ENGINE_SCRIPT="$E/engine.sh" scripts/ralph/ralph.sh docs/tasks/W1-02-demo2.md --base "$BASE" --engine script --max-iter 2 >/dev/null 2>&1
cp .ralph/logs/W1-02/result.json "$R/W1-02.json"; git checkout -q main
rc=0; scripts/ralph/merge.sh --wave 1 --run "$R" --tasks W1-01,W1-02 --promote --skip-orchestrator-checks >/dev/null 2>&1 || rc=$?
check "полная волна продвигает main (код)" "$rc" 0
check "полная волна продвигает main (main = wave/1)" "$(git rev-parse main)" "$(git rev-parse wave/1)"
echo "итог: $pass ok, $fail fail"; [[ $fail -eq 0 ]]
