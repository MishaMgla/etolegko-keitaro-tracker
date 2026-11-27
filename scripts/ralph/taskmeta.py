#!/usr/bin/env python3
"""Разбор карточек задач для раннера ralph.

Команды:
  verify <task_file> [--rev REV]      печатает единственный непустой блок ```bash verify (из ревизии REV, если задана)
  owned <task_file> [--rev REV]       печатает глобы из блока ```owned (из ревизии REV, если задана)
  status <task_file> [--rev REV]      печатает статус из шапки
  check-range <task_file> <base> <tip>  проверяет, что base...tip лежит во «Владеет» (для слияния)
  verify-orchestrator <task_file> [--rev REV]  печатает блоки ```bash verify-orchestrator
  set-status <task_file> <status>     меняет статус в шапке
  check-diff <task_file> <base>       проверяет, что изменения ветки (коммиты + рабочее дерево) лежат в «Владеет»
  promise <final_message_file>        печатает TASK_DONE / BLOCKED / CONTINUE по последней непустой строке или NONE
"""

from __future__ import annotations

import fnmatch
import re
import subprocess
import sys
from pathlib import Path

STATUSES = {"todo", "in_progress", "review", "done", "blocked"}
STATUS_RE = re.compile(r"^\| Статус \| ([a-z_]+) \|$", re.M)
VERIFY_RE = re.compile(r"^```bash verify\n(.*?)^```$", re.M | re.S)
PROMISE_RE = re.compile(r"^<promise>(TASK_DONE|BLOCKED|CONTINUE)</promise>$")


def die(msg: str, code: int = 2) -> None:
    print(msg, file=sys.stderr)
    sys.exit(code)


def read_task(path: str, rev: str | None = None) -> str:
    if rev:
        res = subprocess.run(["git", "show", f"{rev}:{path}"], capture_output=True, text=True)
        if res.returncode != 0:
            die(f"Нет карточки {path} в ревизии {rev}")
        return res.stdout
    return Path(path).read_text(encoding="utf-8")


def cmd_verify(path: str, rev: str | None) -> None:
    blocks = VERIFY_RE.findall(read_task(path, rev))
    if len(blocks) != 1:
        die(f"В карточке должен быть ровно один блок ```bash verify, найдено: {len(blocks)}", 5)
    body = "\n".join(line for line in blocks[0].splitlines() if line.strip() and not line.strip().startswith("#"))
    if not body:
        die("Блок verify пуст", 5)
    print(body)


def section(text: str, title: str) -> str:
    m = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1) if m else ""


OWNED_RE = re.compile(r"^```owned\n(.*?)^```$", re.M | re.S)


def owned_globs(path: str, rev: str | None = None) -> list[str]:
    body = section(read_task(path, rev), "Владеет")
    block = OWNED_RE.findall(body)
    if block:  # машиночитаемый блок — единственный источник истины
        globs = [ln.strip() for ln in block[0].splitlines() if ln.strip()]
        if not globs:
            die("Блок ```owned пуст", 5)
        return globs
    globs: list[str] = []
    for line in body.splitlines():
        if not line.lstrip().startswith("- "):
            continue
        if line.lstrip().startswith("- Не трогать") or "только читать" in line:
            continue
        globs += re.findall(r"`([^`]+)`", line)
    if not globs:
        die("В разделе «Владеет» нет ни одного пути", 5)
    return globs


def _expand_braces(g: str) -> list[str]:
    m = re.search(r"\{([^{}]*)\}", g)
    if not m:
        return [g]
    return [x for alt in m.group(1).split(",") for x in _expand_braces(g[: m.start()] + alt + g[m.end():])]


def _glob_to_regex(g: str) -> re.Pattern[str]:
    out, i = [], 0
    while i < len(g):
        if g.startswith("**/", i):
            out.append("(?:.*/)?"); i += 3
        elif g.startswith("**", i):
            out.append(".*"); i += 2
        elif g[i] == "*":
            out.append("[^/]*"); i += 1
        elif g[i] == "?":
            out.append("[^/]"); i += 1
        else:
            out.append(re.escape(g[i])); i += 1
    return re.compile("^" + "".join(out) + "$")


def matches(path: str, globs: list[str]) -> bool:
    """Семантика как у git :(glob): * и ? не пересекают '/', ** — пересекает; {a,b}; '!глоб' исключает."""
    include = [x for g in globs if not g.startswith("!") for x in _expand_braces(g)]
    exclude = [x for g in globs if g.startswith("!") for x in _expand_braces(g[1:])]
    if any(_glob_to_regex(g).match(path) for g in exclude):
        return False
    return any(_glob_to_regex(g).match(path) for g in include)


def changed_files(base: str) -> list[str]:
    """Все изменения ветки: коммиты от базы, индекс, рабочее дерево, неотслеживаемые; переименования — оба пути."""
    out: set[str] = set()
    for args in (["git", "diff", "-z", "--no-renames", "--name-only", f"{base}...HEAD"],
                 ["git", "diff", "-z", "--no-renames", "--name-only", "--cached"],
                 ["git", "diff", "-z", "--no-renames", "--name-only"],
                 ["git", "ls-files", "-z", "--others", "--exclude-standard"]):
        res = subprocess.run(args, capture_output=True, check=True)  # -z: имена без экранирования (кириллица)
        out |= {p for p in res.stdout.decode("utf-8").split("\0") if p}
    return sorted(out)


def cmd_check_diff(path: str, base: str) -> None:
    globs = owned_globs(path, base)  # владение — из утверждённой ревизии, не из правок исполнителя
    bad = [f for f in changed_files(base) if f != path and not f.startswith(".ralph/") and not matches(f, globs)]
    if bad:
        print("\n".join(bad))
        sys.exit(1)


def cmd_check_range(path: str, base: str, tip: str) -> None:
    """Для слияния: изменения base...tip лежат во «Владеет» карточки из base (плюс сама карточка)."""
    globs = owned_globs(path, base)
    res = subprocess.run(["git", "diff", "-z", "--no-renames", "--name-only", f"{base}...{tip}"],
                         capture_output=True, check=True)
    bad = [f for f in res.stdout.decode("utf-8").split("\0") if f and f != path and not matches(f, globs)]
    if bad:
        print("\n".join(bad))
        sys.exit(1)


VERIFY_ORCH_RE = re.compile(r"^```bash verify-orchestrator\n(.*?)^```$", re.M | re.S)


def cmd_verify_orchestrator(path: str, rev: str | None) -> None:
    blocks = VERIFY_ORCH_RE.findall(read_task(path, rev))
    print("\n".join(b.strip() for b in blocks))


def cmd_status(path: str, rev: str | None = None) -> None:
    m = STATUS_RE.search(read_task(path, rev))
    if not m or m.group(1) not in STATUSES:
        die(f"Нет допустимого статуса в карточке (есть: {m.group(1) if m else 'ничего'})", 5)
    print(m.group(1))


def cmd_set_status(path: str, status: str) -> None:
    if status not in STATUSES:
        die(f"Неизвестный статус {status}")
    p = Path(path)
    text, n = STATUS_RE.subn(f"| Статус | {status} |", p.read_text(encoding="utf-8"), count=1)
    if n != 1:
        die("Строка статуса не найдена")
    p.write_text(text, encoding="utf-8")


def cmd_promise(final_file: str) -> None:
    try:
        lines = [ln.strip() for ln in Path(final_file).read_text(encoding="utf-8").splitlines() if ln.strip()]
    except FileNotFoundError:
        print("NONE")
        return
    m = PROMISE_RE.match(lines[-1]) if lines else None
    print(m.group(1) if m else "NONE")


def main(argv: list[str]) -> None:
    if len(argv) < 2:
        die(__doc__ or "")
    cmd, args = argv[1], argv[2:]
    if cmd == "verify":
        rev = args[args.index("--rev") + 1] if "--rev" in args else None
        cmd_verify(args[0], rev)
    elif cmd == "owned":
        rev = args[args.index("--rev") + 1] if "--rev" in args else None
        print("\n".join(owned_globs(args[0], rev)))
    elif cmd == "status":
        cmd_status(args[0], args[args.index("--rev") + 1] if "--rev" in args else None)
    elif cmd == "check-range":
        cmd_check_range(args[0], args[1], args[2])
    elif cmd == "verify-orchestrator":
        cmd_verify_orchestrator(args[0], args[args.index("--rev") + 1] if "--rev" in args else None)
    elif cmd == "set-status":
        cmd_set_status(args[0], args[1])
    elif cmd == "check-diff":
        cmd_check_diff(args[0], args[1])
    elif cmd == "promise":
        cmd_promise(args[0])
    else:
        die(f"Неизвестная команда {cmd}")


if __name__ == "__main__":
    main(sys.argv)
