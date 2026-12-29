#!/bin/sh
# Сборка установщиков (Linux или Windows с NSIS 3): ./build.sh
#   dist/MobilineUchet-Server-Setup.exe — сервер; dist/MobilineUchet-Client-Setup.exe — рабочее место.
# Нужны: NSIS 3, Python 3 (pip), Node.js (npm).
# Библиотеки Python для Windows (3.10–3.14) скачиваются один раз в build/wheels.
set -e
export LC_ALL=C.UTF-8   # без UTF-8-локали makensis падает на русских именах файлов
cd "$(dirname "$0")"
VERSION="${VERSION:-$(date +%Y.%-m.%-d)}"
mkdir -p build/wheels dist
if ! ls build/wheels/cffi-*cp314*.whl >/dev/null 2>&1; then
  for v in 3.10 3.11 3.12 3.13 3.14; do
    python3 -m pip download -q anthropic openpyxl pillow cryptography pypdf pypdfium2 --platform win_amd64 --python-version "$v" --only-binary=:all: -d build/wheels
  done
fi
ls build/wheels/pypdf-*.whl >/dev/null 2>&1 || python3 -m pip download -q pypdf --no-deps -d build/wheels
ls build/wheels/pypdfium2-*win_amd64.whl >/dev/null 2>&1 || python3 -m pip download -q pypdfium2 --no-deps --platform win_amd64 --only-binary=:all: -d build/wheels
ls build/wheels/xlrd-*.whl >/dev/null 2>&1 || python3 -m pip download -q xlrd --no-deps -d build/wheels
# Защищённая копия программы (сжатие и запутывание скриптов) — build/app
[ -d build/node/node_modules/terser ] || (mkdir -p build/node && cd build/node && echo '{}' > package.json && npm install --silent --no-audit --no-fund terser@5.36.0)
node protect.js
makensis -V2 -DVERSION="$VERSION" server.nsi
makensis -V2 -DVERSION="$VERSION" client.nsi
# Архив программы без установщика: распаковать и запустить УСТАНОВИТЬ_СЕРВЕР.bat
python3 - <<'PY'
import zipfile, os
files = {f"build/app/{n}": n for n in os.listdir("build/app")}
files.update({"../start_server.bat": "start_server.bat", "../УСТАНОВИТЬ_СЕРВЕР.bat": "УСТАНОВИТЬ_СЕРВЕР.bat",
              "../УДАЛИТЬ_СЕРВЕР.bat": "УДАЛИТЬ_СЕРВЕР.bat", "configure_server.ps1": "tools/configure_server.ps1",
              "client/launch.ps1": "tools/launch.ps1", "client/launch.vbs": "tools/launch.vbs", "uchet.ico": "uchet.ico"})
files.update({f"build/wheels/{n}": "wheels/" + n for n in os.listdir("build/wheels")})
with zipfile.ZipFile("dist/Uchet_programma.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for src, name in files.items():
        z.write(src, "Uchet_programma/" + name)
PY
ls -la dist
