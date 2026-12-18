#!/usr/bin/env python3
"""Harvester SIGA berbasis Scrapling (login otomatis + transport anti-bot).

Skrip ini TIDAK menduplikasi logika panen/parse. Ia memanggil `build_snapshot.py`
(mesin panen yang sudah terverifikasi: katalog `getReportParameter`, `report_url`,
`parse_report`, merge `index.json`) lalu menukar SATU-satunya chokepoint HTTP-nya
(`bs.fetch`) dengan versi Scrapling. Jadi aturan filter bulanan/kumulatif, daftar
PII, `KNOWN_EMPTY`, kontrak parser — semuanya tetap milik build_snapshot.

Kredensial TIDAK PERNAH ditulis ke file. Login dibaca dari env:
    SIGA_USER   username SIGA (mis. admin.xxxxx)
    SIGA_PASS   password SIGA

Contoh:
    # endpoint laporan publik (tanpa login)
    .venv-sigascrape/Scripts/python scripts/scrape_siga.py --only yankb --years 2026 --months 1-10

    # login dulu (HTTP), lalu panen semua modul
    SIGA_USER=... SIGA_PASS=... .venv-sigascrape/Scripts/python scripts/scrape_siga.py \\
        --years 2026 --months 1-10 --out _re/scrape-demo

    # login via browser stealth (mis. kalau HTTP diblokir WAF)
    SIGA_USER=... SIGA_PASS=... .venv-sigascrape/Scripts/python scripts/scrape_siga.py --browser --max 3

Catatan: token juga bisa diberikan langsung lewat env TOKEN (dilewati apa adanya
ke build_snapshot). Kalau SIGA_USER/SIGA_PASS tidak diset, skrip jalan anonim
seperti build_snapshot.

Opsi tambahan (selain semua opsi build_snapshot: --only --years --months --out
--force --max --workers --skip-annual --skip-monthly --retry-known-empty --index-only):
    --browser     login lewat StealthySession (browser) alih-alih HTTP
    --headful     tampilkan jendela browser (hanya bila --browser)
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_snapshot as bs  # noqa: E402

GATEWAY = bs.GATEWAY
SIGNIN = GATEWAY + "/sigaauthorizationservice/auth/signin?"

# Browser dianggap "terdeteksi" kalau respons tak membawa accessToken walau 200.
REPORT_ACCEPT = "text/html,application/json"


def _find_token(obj):
    """Cari accessToken di struktur JSON sedalam apa pun (bentuk respons bisa beda)."""
    if isinstance(obj, dict):
        for k in ("accessToken", "access_token", "token"):
            v = obj.get(k)
            if isinstance(v, str) and v:
                return v
        for v in obj.values():
            t = _find_token(v)
            if t:
                return t
    elif isinstance(obj, list):
        for v in obj:
            t = _find_token(v)
            if t:
                return t
    return None


def login_http(user: str, password: str) -> str:
    """POST /auth/signin via Scrapling FetcherSession (curl_cffi, impersonate Chrome)."""
    from scrapling.fetchers import FetcherSession

    with FetcherSession(impersonate="chrome", stealthy_headers=True, timeout=40) as s:
        r = s.post(SIGNIN, json={"username": user, "password": password, "idAplikasi": 2})
        if r.status != 200:
            raise SystemExit(f"login gagal: HTTP {r.status}")
        try:
            data = r.json()
        except Exception as e:  # noqa: BLE001
            raise SystemExit(f"login: respons bukan JSON ({e})")
    token = _find_token(data)
    if not token:
        raise SystemExit("login: accessToken tidak ditemukan di respons")
    print(f"  login OK (HTTP) — token {len(token)} char", file=sys.stderr)
    return token


def login_browser(user: str, password: str, headless: bool = True) -> str:
    """Login lewat browser stealth.

    Buka SPA, jalankan signin di konteks halaman (pakai kredensial), lalu ambil
    accessToken dari localStorage — persis seperti frontend aslinya. Dipakai
    hanya bila jalur HTTP terhalang WAF.
    """
    from scrapling.fetchers import StealthySession

    app = "https://newsiga-siga.kemendukbangga.go.id/"
    holder = {"token": None}

    # StealthySession.fetch() mengembalikan Response Scrapling (bukan objek
    # Playwright), jadi automasi halaman harus lewat `page_action`, yang
    # menerima `page` Playwright asli. Galat di dalam callback hanya di-log,
    # jadi kita tetap periksa `holder` setelah fetch.
    def _action(page):
        holder["token"] = page.evaluate(
            """async ({url, body}) => {
                const r = await fetch(url, {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(body),
                });
                if (!r.ok) return null;
                const j = await r.json();
                const t = j.accessToken || j.token || (j.data && j.data.accessToken);
                if (t) { try { localStorage.setItem('token', t); } catch (e) {} }
                return t || null;
            }""",
            {"url": SIGNIN, "body": {"username": user, "password": password, "idAplikasi": 2}},
        )

    with StealthySession(headless=headless, network_idle=True, timeout=60000) as session:
        session.fetch(app, page_action=_action)

    token = holder["token"]
    if not token:
        raise SystemExit("login browser: accessToken tidak ditemukan")
    print(f"  login OK (browser) — token {len(token)} char", file=sys.stderr)
    return token


APP_ORIGIN = "https://newsiga-siga.kemendukbangga.go.id/"

# URL probe nyata untuk preflight: satu laporan YAN KB tahunan. Kalau ini gagal,
# renderer report di gateway sedang down/throttle dan seluruh panen sia-sia.
PREFLIGHT_URL = (
    GATEWAY + "/report-siga-yankb-ocp/viewReport?filterPencarian="
    "%7B%22reportName%22%3A%22Tabel1%22%2C%22reportType%22%3A%22html%22"
    "%2C%22reportCategory%22%3A%22YanKB-Tahunan-Kec%22%2C%22tahun%22%3A%222026%22"
    "%2C%22provinsiId%22%3A%2222%22%2C%22kabupatenId%22%3A%22322%22%7D"
)


def _report_headers(auth: str | None) -> dict:
    """Header request laporan. `stealthy_headers=False` di Fetcher supaya tak
    mengirim Referer google (mencurigakan); kita set Referer origin SIGA sendiri."""
    h = {"Accept": REPORT_ACCEPT, "Referer": APP_ORIGIN}
    if auth:
        h["Authorization"] = "Bearer " + auth
    return h


def install_fetch(token: str | None, fail_fast: int = 6, timeout: int = 120):
    """Ganti `bs.fetch` dengan versi Scrapling + circuit-breaker.

    Meniru bentuk `fetch(url, token=None, retries=3, timeout=30)` milik
    build_snapshot (termasuk memperlakukan body kosong sebagai kegagalan
    sementara), NAMUN argumen `timeout` per-panggilan dari build_snapshot
    DIABAIKAN: wrapper memakai `timeout` tetapnya sendiri (default 120s) karena
    laporan SIGA memang lambat. `retries` tetap dihormati.

    Circuit-breaker: kegagalan dihitung hanya bila KERAS (exception timeout/putus
    atau HTTP 5xx/429). Body kosong & 4xx = lunak, tidak memicu abort.
    """
    import threading

    from scrapling.fetchers import Fetcher

    lock = threading.Lock()
    st = {"n": 0, "last": None}

    def trip(err):
        with lock:
            st["n"] += 1
            st["last"] = err
            n = st["n"]
        if n >= fail_fast:
            raise SystemExit(
                f"ABORT: {n} permintaan viewReport gagal berturut-turut "
                f"(server report SIGA kemungkinan down/throttle). Data lama "
                f"dipertahankan, tidak ada yang ditimpa. Terakhir: {err}"[:300])

    def ok():
        with lock:
            st["n"] = 0

    def fetch(url, tok=None, retries=3, timeout_=timeout):
        last = None
        hard = False  # True = kegagalan "keras" (tanda server down), dihitung breaker
        for i in range(retries):
            try:
                r = Fetcher.get(url, headers=_report_headers(token or tok),
                                impersonate="chrome", stealthy_headers=False,
                                timeout=timeout_, retries=1)
                st = getattr(r, "status", 0)
                body = r.body
                if isinstance(body, (bytes, bytearray)):
                    body = body.decode("utf-8", "replace")
                if st == 200 and body and body.strip():
                    ok()
                    return body
                if st == 200:
                    # 200 tapi body kosong: kondisi per-laporan (KNOWN_EMPTY /
                    # data belum tersedia / transien), BUKAN server down ->
                    # JANGAN trip, supaya tidak abort panen palsu.
                    last, hard = "body kosong", False
                else:
                    # 5xx / 429 = server/rate-limit bermasalah -> keras.
                    # 4xx lain = masalah spesifik satu laporan -> lunak.
                    last = f"HTTP {st}"
                    hard = st >= 500 or st == 429
            except Exception as e:  # noqa: BLE001
                last, hard = e, True  # timeout / koneksi putus = keras
            import time as _t
            _t.sleep(1.0 + 1.5 * i)
        if hard:
            trip(last)  # hanya kegagalan keras yang dihitung circuit-breaker
        raise RuntimeError(f"gagal: {url} -> {last}")

    bs.fetch = fetch


def preflight(timeout: int = 90) -> tuple[bool, str]:
    """Satu GET viewReport sungguhan sebelum panen. Kembalikan (ok, pesan)."""
    from scrapling.fetchers import Fetcher
    import time as _t

    t0 = _t.time()
    try:
        r = Fetcher.get(PREFLIGHT_URL, headers=_report_headers(None),
                        impersonate="chrome", stealthy_headers=False,
                        timeout=timeout, retries=1)
        body = r.body
        if isinstance(body, (bytes, bytearray)):
            body = body.decode("utf-8", "replace")
        if getattr(r, "status", 0) == 200 and body and body.strip():
            return True, f"OK ({_t.time()-t0:.0f}s)"
        return False, f"status {getattr(r, 'status', '?')}, body kosong ({_t.time()-t0:.0f}s)"
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {str(e)[:80]} ({_t.time()-t0:.0f}s)"


def main():
    # Pisahkan opsi milik skrip ini; sisanya diteruskan apa adanya ke build_snapshot.
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--browser", action="store_true")
    pre.add_argument("--headful", action="store_true")
    pre.add_argument("--preflight-only", action="store_true",
                     help="hanya jalankan preflight lalu keluar (0=OK, 1=gagal)")
    pre.add_argument("--no-preflight", action="store_true",
                     help="lewati cek preflight satu laporan sebelum panen")
    pre.add_argument("--fail-fast", type=int, default=6,
                     help="abort setelah N kegagalan viewReport berturut (default 6)")
    ours, passthrough = pre.parse_known_args()

    if ours.preflight_only:
        okp, msg = preflight()
        print(("preflight OK — " if okp else "preflight GAGAL — ") + msg,
              file=sys.stderr)
        sys.exit(0 if okp else 1)

    index_only = "--index-only" in passthrough

    token = os.environ.get("TOKEN") or None
    user, password = os.environ.get("SIGA_USER"), os.environ.get("SIGA_PASS")

    # Login hanya bila kredensial tersedia dan tidak sedang menyusun index saja.
    if not index_only and (user and password):
        token = login_browser(user, password, headless=not ours.headful) if ours.browser \
            else login_http(user, password)
    if user and password and not os.environ.get("TOKEN"):
        os.environ["TOKEN"] = token  # dibaca bs.main -> diteruskan ke fetch()

    # Preflight: satu viewReport sungguhan sebelum menggiling ratusan job. Kalau
    # server report sedang down/throttle, berhenti di sini (data lama utuh) alih-alih
    # menghabiskan berjam-jam. Dilewati untuk --index-only atau bila dimatikan.
    if not index_only and not ours.no_preflight:
        okp, msg = preflight()
        if not okp:
            raise SystemExit(
                "[preflight GAGAL] viewReport tidak merespons (" + msg + "). "
                "Server report SIGA kemungkinan down/throttle; panen dibatalkan, "
                "snapshot lama TIDAK disentuh. Coba lagi nanti, atau jalankan "
                "dengan --no-preflight bila yakin.")
        print(f"  preflight OK — viewReport merespons ({msg})", file=sys.stderr)

    install_fetch(token, fail_fast=ours.fail_fast)

    # Serahkan kendali ke mesin panen lama dengan argumen build_snapshot saja.
    sys.argv = [sys.argv[0]] + passthrough
    bs.main()


if __name__ == "__main__":
    main()
