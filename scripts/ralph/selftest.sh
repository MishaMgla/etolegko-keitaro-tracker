#!/usr/bin/env bash
# Самотест раннера на временном репозитории с движком-скриптом. Проверяет контрольные случаи:
# посторонний файл, ложный маркер в тексте, упавший verify, ослабление verify исполнителем, успех, BLOCKED.
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"; T="$(mktemp -d)"; E="$(mktemp -d)"; trap 'rm -rf "$T" "$E"' EXIT
cd "$T" && git init -q -b main && git config user.email t@t && git config user.name t
printf ".ralph/\n" > .gitignore && mkdir -p scripts/ralph docs/tasks src && cp "$SRC"/{ralph.sh,taskmeta.py,PROMPT.md} scripts/ralph/
cat > docs/tasks/W1-01-demo.md <<'CARD'
# W1-01 Demo

| | |
|---|---|
| Статус | todo |

## Владеет

```owned
src/ok.txt
```

## verify

```bash verify
grep -q good src/ok.txt
```

## Журнал
CARD
git add -A && git commit -qm init && BASE="$(git rev-parse HEAD)"
pass=0; fail=0
check() { if [[ "$2" == "$3" ]]; then echo "ok   $1"; pass=$((pass+1)); else echo "FAIL $1: ожидалось $3, получено $2"; fail=$((fail+1)); fi; }
run_case() {  # $1 имя, $2 тело движка (bash), $3 ожидаемый код
  git checkout -q main; git branch -D -q task/W1-01 2>/dev/null || true; git checkout -q -b task/W1-01 "$BASE"; rm -rf .ralph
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
echo "итог: $pass ok, $fail fail"; [[ $fail -eq 0 ]]
