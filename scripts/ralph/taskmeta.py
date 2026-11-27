#!/usr/bin/env python3
"""Разбор карточек задач для раннера ralph.

Команды:
  verify <task_file> [--rev REV]      печатает единственный непустой блок ```bash verify (из ревизии REV, если задана)
  owned <task_file>                   печатает пути/глобы из раздела «Владеет» (по одному в строке)
  status <task_file>                  печатает статус из шапки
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


def owned_globs(path: str) -> list[str]:
    body = section(read_task(path), "Владеет")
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


def matches(path: str, globs: list[str]) -> bool:
    for g in globs:
        g = g.rstrip("/")
        if fnmatch.fnmatchcase(path, g) or path == g:
            return True
        if g.endswith("/**") and path.startswith(g[:-3] + "/"):
            return True
        if "{" in g:  # раскрытие {a,b}
            m = re.match(r"(.*)\{([^}]*)\}(.*)", g)
            if m and any(matches(path, [m.group(1) + alt + m.group(3)]) for alt in m.group(2).split(",")):
                return True
    return False


def changed_files(base: str) -> list[str]:
    out = set()
    for args in (["git", "diff", "--name-only", f"{base}...HEAD"], ["git", "diff", "--name-only", "HEAD"],
                 ["git", "ls-files", "--others", "--exclude-standard"]):
        res = subprocess.run(args, capture_output=True, text=True, check=True)
        out |= {line for line in res.stdout.splitlines() if line}
    return sorted(out)


def cmd_check_diff(path: str, base: str) -> None:
    globs = owned_globs(path)
    bad = [f for f in changed_files(base) if f != path and not f.startswith(".ralph/") and not matches(f, globs)]
    if bad:
        print("\n".join(bad))
        sys.exit(1)


def cmd_status(path: str) -> None:
    m = STATUS_RE.search(read_task(path))
    print(m.group(1) if m else "?")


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
        print("\n".join(owned_globs(args[0])))
    elif cmd == "status":
        cmd_status(args[0])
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
