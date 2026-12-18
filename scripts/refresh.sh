#!/usr/bin/env bash
# Segarkan snapshot SIGA secara bulanan.
#
# Dipakai oleh cron / Task Scheduler pada awal bulan, dan oleh tombol refresh
# di dev server (`POST /api/snapshot`):
#
#   # Linux/macOS — tanggal 1 pukul 03:15
#   15 3 1 * *  cd /path/ke/Siga2Api && ./scripts/refresh.sh >> _re/logs/cron.log 2>&1
#
#   # Windows (PowerShell, Task Scheduler):
#   powershell -NoProfile -Command "cd C:\path\Siga2Api; bash scripts/refresh.sh"
#
# Mode:
#   ./scripts/refresh.sh          # penuh: bulan berjalan + (bila awal bulan) bulan
#                                 # lalu + seluruh laporan tahunan tahun berjalan
#   ./scripts/refresh.sh --fast   # cepat: HANYA bulan berjalan, tanpa laporan tahunan
#
# Kenapa bulan lalu tidak selalu diambil: data SIGA bisa disusulkan beberapa hari
# setelah bulan berganti. Setelah itu peluang berubahnya kecil, jadi pengambilan
# ulang bulan lalu dibatasi ke SIGA_FORCE_PREV_DAYS hari pertama (default 7).
#
# Token tidak diperlukan (endpoint laporan saat ini terbuka). Kalau nanti
# autentikasi ditegakkan, cukup ekspor TOKEN sebelum menjalankan skrip ini.
#
# Argumen lain diteruskan ke build_snapshot.py, mis. `--max 5 --only dallap`.
set -euo pipefail

cd "$(dirname "$0")/.."

# Utamakan venv Scrapling bila ada (scrape_siga.py = build_snapshot.py dengan
# transport Scrapling/curl_cffi + login opsional via SIGA_USER/SIGA_PASS).
# Jatuh ke `python` sistem + build_snapshot.py (urllib) bila venv tak tersedia.
if [ -z "${PYTHON:-}" ]; then
  for cand in .venv-sigascrape/bin/python .venv-sigascrape/Scripts/python.exe; do
    if [ -x "$cand" ] && "$cand" -c "import scrapling" 2>/dev/null; then PYTHON="$cand"; break; fi
  done
fi
PYTHON="${PYTHON:-python}"
# Mesin panen: `scrape_siga.py` bila interpreter punya Scrapling, selain itu
# `build_snapshot.py`. SIGA_HARVESTER selalu menang bila diset eksplisit.
if [ -n "${SIGA_HARVESTER:-}" ]; then
  HARVESTER="$SIGA_HARVESTER"
elif "$PYTHON" -c "import scrapling" 2>/dev/null; then
  HARVESTER="scrape_siga.py"
else
  HARVESTER="build_snapshot.py"
fi
mkdir -p _re/logs

FAST=0
ARGS=()
for a in "$@"; do
  if [ "$a" = "--fast" ]; then FAST=1; else ARGS+=("$a"); fi
done
extra=("${ARGS[@]+"${ARGS[@]}"}")

year="$(date +%Y)"
month="$(date +%m | sed 's/^0*//')"
day="$(date +%d | sed 's/^0*//')"
prev="$((month - 1))"
prev_year="$year"
if [ "$prev" -lt 1 ]; then
  prev=12
  prev_year="$((year - 1))"
fi

stamp="$(date +%Y%m%d-%H%M)"
log="_re/logs/refresh-${stamp}.log"
force_prev_days="${SIGA_FORCE_PREV_DAYS:-7}"

harvest() {
  "$PYTHON" "scripts/$HARVESTER" "$@" "${extra[@]}" 2>&1 | tee -a "$log"
}

if [ "$FAST" -eq 1 ]; then
  echo "[$stamp] mode cepat: bulan $year-$month saja" | tee -a "$log"
  harvest --years "$year" --months "$month" --skip-annual --force
  echo "[$stamp] selesai" | tee -a "$log"
  exit 0
fi

echo "[$stamp] mulai: bulan $prev_year-$prev s.d. $year-$month (bulan lalu diulang bila hari <= $force_prev_days)" | tee -a "$log"

# Januari membentang dua tahun (Desember tahun lalu + Januari tahun ini), jadi
# dipanggil terpisah — `--years` hanya menerima satu daftar tahun untuk `--months`.
if [ "$month" -eq 1 ]; then
  if [ "$day" -le "$force_prev_days" ]; then
    harvest --years "$prev_year" --months 12 --skip-annual --force
  else
    echo "  bulan lalu ($prev_year-12) dilewati: hari ke-$day > $force_prev_days" | tee -a "$log"
  fi
  harvest --years "$year" --months 1 --skip-annual --force
elif [ "$day" -le "$force_prev_days" ]; then
  harvest --years "$year" --months "$prev,$month" --skip-annual --force
else
  echo "  bulan lalu ($year-$prev) dilewati: hari ke-$day > $force_prev_days" | tee -a "$log"
  harvest --years "$year" --months "$month" --skip-annual --force
fi

# Laporan tahunan tahun berjalan: isinya bertambah tiap bulan.
harvest --years "$year" --skip-monthly --force

echo "[$stamp] selesai" | tee -a "$log"
