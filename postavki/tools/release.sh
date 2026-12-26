#!/bin/sh
# Выпуск версии: ./tools/release.sh 2027.01.10
# Тесты → номер версии в программе → установщики → архивы в postavki_out. Коммит делается отдельно.
set -eu
V="${1:?укажите версию, например 2027.01.10}"
cd "$(dirname "$0")/.."
echo "$V" | grep -Eq '^[0-9]{4}\.[0-9]{2}\.[0-9]{2}$' || { echo "Версия должна быть вида ГГГГ.ММ.ДД"; exit 1; }
OLD=$(sed -n "s/.*const APP_VER='\([0-9.]*\)'.*/\1/p" Vzaimoraschety.html | head -1)
[ -n "$OLD" ] || { echo "Не найден APP_VER"; exit 1; }
[ "$(printf '%s\n%s\n' "$OLD" "$V" | sort -V | tail -1)" = "$V" ] || { echo "Версия $V меньше текущей $OLD"; exit 1; }
python3 tools/check_syntax.py
python3 -m unittest discover -s tests
sed -i "s/const APP_VER='$OLD'/const APP_VER='$V'/" Vzaimoraschety.html
(cd installer && VERSION="$V" ./build.sh)
OUT="$(cd .. && pwd)/postavki_out"; mkdir -p "$OUT"
for n in Server Client; do (cd installer/dist && zip -qj "$OUT/MobilineUchet-$n-Setup.zip" "MobilineUchet-$n-Setup.exe"); done
cp installer/dist/Uchet_programma.zip "$OUT/"
echo "Готово: $OLD → $V, файлы в $OUT"
