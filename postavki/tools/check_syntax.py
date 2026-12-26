#!/usr/bin/env python3
"""Быстрая проверка синтаксиса: python3 check_syntax.py [файлы…]. Без аргументов — вся программа."""
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
GENERATED = {"katalog.js", "normy.js"}


def node_check(code):
    node = shutil.which("node")
    if not node:
        return ""
    r = subprocess.run([node, "--check", "-"], input=code, capture_output=True, text=True, encoding="utf-8")
    return "" if r.returncode == 0 else r.stderr.strip()[:1500]


def check(path):
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".py":
        try:
            compile(text, str(path), "exec")
        except SyntaxError as e:
            return f"{path.name}:{e.lineno}: {e.msg}"
    elif path.suffix == ".js":
        return node_check(text)
    elif path.suffix == ".html":
        for i, m in enumerate(re.finditer(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", text, re.S), 1):
            err = node_check("\n" * text[: m.start(1)].count("\n") + m.group(1))   # номера строк как в файле
            if err:
                return f"{path.name}, скрипт {i}: {err}"
    return ""


def main(args):
    files = [pathlib.Path(a) for a in args] or [p for pat in ("*.py", "*.html", "*.js", "tools/*.py", "tests/*.py", "tests/*.js") for p in ROOT.glob(pat)]
    errors = [e for p in files if p.exists() and p.name not in GENERATED for e in [check(p)] if e]
    for e in errors:
        print(e, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
