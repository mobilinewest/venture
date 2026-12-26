#!/usr/bin/env python3
"""После правки проверяет синтаксис изменённых файлов программы учёта. Код 2 — Claude увидит ошибку."""
import json
import os
import pathlib
import subprocess
import sys

root = pathlib.Path(os.environ.get("CLAUDE_PROJECT_DIR") or pathlib.Path(__file__).resolve().parents[2]).resolve()
try:
    event = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
path = (event.get("tool_input") or {}).get("file_path")
if path:
    files = [pathlib.Path(path).resolve()]
else:   # правка через Bash: берём всё, что изменено в postavki
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "-m", "-o", "--exclude-standard", "--", "postavki"],
                         capture_output=True, text=True).stdout
    files = [root / f for f in out.split("\0") if f]
files = [str(f) for f in files if f.suffix in (".py", ".js", ".html") and root / "postavki" in f.parents]
if files:
    r = subprocess.run([sys.executable, str(root / "postavki/tools/check_syntax.py"), *files], capture_output=True, text=True)
    if r.returncode:
        print("Ошибка синтаксиса после правки:\n" + r.stderr, file=sys.stderr)
        sys.exit(2)
