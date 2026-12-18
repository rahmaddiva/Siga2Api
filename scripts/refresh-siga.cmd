@echo off
REM ============================================================================
REM Wrapper Windows untuk menjalankan scripts/refresh.sh memakai harvester
REM Scrapling (scripts/scrape_siga.py). Ditujukan untuk Task Scheduler harian.
REM
REM Anonim secara default: endpoint laporan SIGA saat ini TIDAK menegakkan auth,
REM jadi cron tidak perlu menyimpan kredensial. Kalau suatu saat auth ditegakkan,
REM set SIGA_USER & SIGA_PASS di environment Tugas (setx / properti Tugas),
REM JANGAN hardcode di file ini.
REM
REM Jadwal contoh (Task Scheduler, tiap hari 03:15):
REM   schtasks /Create /TN "SIGA refresh harian" /SC DAILY /ST 03:15 ^
REM     /TR "\"C:\Users\hendr\orca\projects\Siga2Api\scripts\refresh-siga.cmd\""
REM
REM Argumen diteruskan ke refresh.sh, mis.: refresh-siga.cmd --fast
REM ============================================================================
setlocal
cd /d "%~dp0.."

REM Bash POSIX (Git Bash), bukan WSL — WSL tak punya python Windows & tak bisa cd ke path ini.
set "BASH=%SIGA_BASH%"
if not defined BASH if exist "C:\Program Files\Git\bin\bash.exe" set "BASH=C:\Program Files\Git\bin\bash.exe"
if not defined BASH if exist "C:\Program Files (x86)\Git\bin\bash.exe" set "BASH=C:\Program Files (x86)\Git\bin\bash.exe"
if not defined BASH set "BASH=bash"

REM Interpreter venv (punya Scrapling) + mesin panen Scrapling.
set "PYTHON=%CD%\.venv-sigascrape\Scripts\python.exe"
set "SIGA_HARVESTER=scrape_siga.py"
if not defined SIGA_FORCE_PREV_DAYS set "SIGA_FORCE_PREV_DAYS=7"

"%BASH%" scripts/refresh.sh --workers 3 %*
exit /b %ERRORLEVEL%
