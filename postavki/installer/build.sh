#!/bin/sh
# Сборка установщиков (Linux или Windows с NSIS 3): ./build.sh
#   dist/MobilineUchet-Server-Setup.exe — сервер; dist/MobilineUchet-Client-Setup.exe — рабочее место.
# Библиотеки Python для Windows (3.10–3.13) скачиваются один раз в build/wheels.
set -e
export LC_ALL=C.UTF-8   # без UTF-8-локали makensis падает на русских именах файлов
cd "$(dirname "$0")"
VERSION="${VERSION:-$(date +%Y.%-m.%-d)}"
mkdir -p build/wheels dist
if ! ls build/wheels/anthropic-*.whl >/dev/null 2>&1; then
  for v in 3.10 3.11 3.12 3.13; do
    python3 -m pip download -q anthropic openpyxl pillow --platform win_amd64 --python-version "$v" --only-binary=:all: -d build/wheels
  done
fi
makensis -V2 -DVERSION="$VERSION" server.nsi
makensis -V2 -DVERSION="$VERSION" client.nsi
ls -la dist
