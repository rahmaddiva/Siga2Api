#!/usr/bin/env python3
"""
build_snapshot.py — Bangun snapshot data laporan SIGA untuk satu kabupaten.

Mengambil laporan dari endpoint viewReport (HTML JasperReports), mem-parse tabelnya,
lalu menyimpan JSON statis yang dipakai oleh web Siga2Api.

Default: Kabupaten Tanah Laut (prov 22, kab 322), Kalimantan Selatan.

Output: public/data/<modul>/<reportName>.json + public/data/index.json

Catatan:
- Hanya laporan AGREGAT yang diambil. Laporan by-name (KRS Tabel3/Tabel5,
  Bumil/Pascasalin Individu) dilewati karena memuat data pribadi.
- Resumable: laporan yang sudah ada di cache tidak diambil ulang (kecuali --force).
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

GATEWAY = "https://siga-api-gateway.bkkbn.go.id"
CATALOG = GATEWAY + "/report-siga-ocp/getReportParameter"

# Laporan yang memuat data pribadi per-orang -> tidak pernah diambil.
PII_REPORTS = {
    ("STUNTING", "Tabel3"),      # rekap KRS berdasarkan nama & alamat
    ("STUNTING", "Tabel5"),      # formulir verval berdasarkan nama & alamat
    ("Bumil-Individu", None),
    ("Pascasalin-Individu", None),
}

# Laporan yang server-nya SELALU membalas body 0 byte (diuji 2026-11 untuk semua
# bulan, dengan/tanpa kabupaten/kecamatan, html & xlsx). Mengambil ulang = 4
# percobaan dengan jeda tiap panen, tanpa hasil. File tetap ditulis sekali
# sebagai `no-data` supaya katalog utuh; `--retry-known-empty` memaksa ulang
# bila pemilik SIGA memperbaiki templatnya.
KNOWN_EMPTY = {
    "Dallap-RekapBulanan": {
        "Tabel1A", "Tabel2", "Tabel2A", "Tabel2B", "Tabel2C",
        "Tabel3", "Tabel3A", "Tabel3B", "Tabel3C",
        "Tabel4", "Tabel4A", "Tabel4B", "Tabel4C",
    },
    "YanKB-Tahunan": {
        "Tabel12", "Tabel12A", "Tabel12B", "Tabel12C",
        "Tabel13", "Tabel13A", "Tabel13B", "Tabel13C",
    },
}

# modul -> (service, daftar grup katalog, apakah pakai periode bulanan)
MODULES = {
    "yankb": {
        "label": "YAN KB",
        "service": "report-siga-yankb-ocp",
        "groups": ["yankbTahunan", "yankbBulanan"],
        "host": "gateway",
    },
    "dallap": {
        "label": "DALLAP",
        "service": "report-siga-dallap-ocp",
        "groups": ["dallapTahunan", "dallapBulanan", "dallapRekapBulanan"],
        "host": "gateway",
    },
    "krs": {
        "label": "Keluarga Berisiko Stunting",
        # Tabel3/4/5 (by-name & rekap wilayah) ada di pk23; tabulasi verval
        # (Tabel1/2/6) ada di report-siga-krs-ocp. Kategori juga berbeda.
        "service": None,
        "groups": ["verval", "vervalTabulasi"],
        "host": "pk23",
        "groupOverrides": {
            "verval": {"host": "pk23", "service": None, "category": "STUNTING2025"},
            "vervalTabulasi": {"host": "gateway", "service": "report-siga-krs-ocp",
                               "category": "Verval-Tabulasi"},
        },
    },
    "elsimil": {
        "label": "ELSIMIL",
        "service": "report-siga-elsimil-ocp",
        "groups": ["catinTahunan", "catinBulanan", "catinKomulatif",
                   "bumilTahunan", "bumilBulanan", "bumilKomulatif",
                   "pascasalinTahunan", "pascasalinBulanan", "pascasalinKomulatif",
                   "elsimilBadutaTahunan", "elsimilBadutaBulanan", "elsimilBadutaKumulatif",
                   "elsimilMbg"],
        "host": "gateway",
    },
}

BASE = {
    "gateway": GATEWAY,
    "pk23": "https://pk23-portal-gw.bkkbn.go.id/report",
}


# ---------------------------------------------------------------- HTTP

def fetch(url, token=None, retries=3, timeout=30):
    """GET dengan retry.

    Server SIGA kadang membalas `200` dengan body kosong (0 byte) untuk laporan
    yang sebenarnya ada — jadi body kosong diperlakukan sebagai kegagalan sementara.
    """
    last = None
    for i in range(retries):
        try:
            hdrs = {"Accept": "text/html,application/json"}
            if token:
                hdrs["Authorization"] = "Bearer " + token
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read().decode("utf-8", "replace")
            if body.strip():
                return body
            last = "body kosong"
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(1.0 + 1.5 * i)
    raise RuntimeError(f"gagal: {url} -> {last}")


# ---------------------------------------------------------------- parsing

ENTITIES = {
    "&nbsp;": " ", "&amp;": "&", "&lt;": "<", "&gt;": ">",
    "&quot;": '"', "&#39;": "'", "&apos;": "'",
}


# Kata kunci yang menandai baris header tabel (bukan baris metadata/wilayah).
HEADER_HINT = ("KODE", "KECAMATAN", "KELURAHAN", "DESA", "JUMLAH", "URAIAN",
               "NAMA", "KELOMPOK", "SASARAN", "TOTAL", "JENIS", "NO")

# Alias label wilayah -> kunci baku. ELSIMIL memakai "KABUPATEN"/"PROVINSI",
# DALLAP memakai "Kab"/"Prov".
WILAYAH_ALIASES = {
    "prov": ("prov", "propinsi", "provinsi"),
    "kab": ("kab", "kabupaten"),
    "kec": ("kec", "kecamatan"),
    "desa": ("desa", "kelurahan", "kel"),
}
WILAYAH_KEY = {a: k for k, al in WILAYAH_ALIASES.items() for a in al}


def usable_period(t: str) -> str | None:
    """Kembalikan nilai periode, atau None bila hanya placeholder kosong.

    Template ELSIMIL kadang mencetak "TAHUN null" / "TAHUN :" tanpa nilai.
    `periodKey`/`periodLabel` dari harvest tetap jadi acuan sebenarnya.
    """
    v = t.strip()
    if re.search(r"\bnull\b", v, re.I):
        return None
    if ":" in v:
        return v if v.split(":", 1)[1].strip() else None
    return v if re.search(r"\d", v) else None


# Nama/abreviasi bulan Indonesia yang muncul di label periode cetak.
MONTH_WORDS = {
    "januari": 1, "jan": 1, "februari": 2, "feb": 2, "maret": 3, "mar": 3,
    "april": 4, "apr": 4, "mei": 5, "juni": 6, "jun": 6, "juli": 7, "jul": 7,
    "agustus": 8, "agu": 8, "agt": 8, "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "okt": 10, "november": 11, "nov": 11, "desember": 12, "des": 12,
}


def extract_printed_period(s: str | None) -> tuple[int | None, int | None]:
    """Ambil (tahun, bulan) dari label periode yang DICETAK template.

    Konservatif: kalau tahun tidak bisa dipastikan (tidak ada angka 4 digit,
    atau ada beberapa tahun berbeda) kembalikan None — jangan menebak.
    Bulan hanya diisi bila benar-benar tercetak (nama bulan / "YYYY-MM").
    """
    if not s:
        return None, None
    years = {int(y) for y in re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)", s)}
    year = years.pop() if len(years) == 1 else None

    months = {MONTH_WORDS[w.lower()] for w in re.findall(r"[A-Za-z]+", s)
              if w.lower() in MONTH_WORDS}
    if len(months) > 1:
        months = set()  # ambigu -> anggap bulan tidak tercetak
    if not months:
        m = (re.search(r"(?<!\d)(?:19|20)\d{2}-(0[1-9]|1[0-2])(?!\d)", s)
             or re.search(r"(?<!\d)(0[1-9]|1[0-2])/(?:19|20)\d{2}(?!\d)", s))
        if m:
            months = {int(m.group(1))}
    month = months.pop() if len(months) == 1 else None
    return year, month


def period_status(printed_period: str | None, requested_key: str) -> str:
    """Status tri-state: "match" | "mismatch" | "unknown".

    Sengaja tri-state, bukan boolean: sebagian template mencetak label basi
    ("SEMESTER II 2023" untuk tahun apa pun) atau tidak mencetak periode sama
    sekali ("TAHUN : null"). "Tidak tahu" harus bisa dibedakan dari "cocok".
    """
    year, month = extract_printed_period(printed_period)
    if year is None:
        return "unknown"
    parts = str(requested_key or "").split("-")
    try:
        req_year = int(parts[0])
    except (TypeError, ValueError):
        return "unknown"
    if year != req_year:
        return "mismatch"
    if len(parts) > 1:
        try:
            req_month = int(parts[1])
        except (TypeError, ValueError):
            return "unknown"
        if month is not None and month != req_month:
            return "mismatch"
    return "match"


def cell_text(inner: str) -> str:
    txt = re.sub(r"<br\s*/?>", " ", inner)
    txt = re.sub(r"<[^>]+>", "", txt)
    for k, v in ENTITIES.items():
        txt = txt.replace(k, v)
    txt = txt.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", txt).strip()


def collapse_layout_columns(columns, column_groups, rows, col_numbers):
    """Gabungkan kolom layout (colspan) yang kembar dan kosong.

    Laporan seperti DALLAP-RekapBulanan Tabel1 memakai 22 kolom fisik untuk 4
    kolom logis (NO, URAIAN, JUMLAH YANG ADA, JUMLAH YANG LAPOR). Ekspansi
    colspan menghasilkan beberapa kolom bersebelahan dengan path header sama;
    kolom setelah yang pertama tidak pernah berisi data, jadi dilebur ke
    kolom pertama. Kolom Kosong di ujung kanan juga dibuang.
    """
    n = len(columns)
    if n == 0 or not rows:
        return columns, column_groups, rows, col_numbers

    def grp(i):
        return tuple(column_groups[i]) if i < len(column_groups) else ()

    def used(i):
        return any((r[i] if i < len(r) else "").strip() for r in rows)

    keep = []
    i = 0
    while i < n:
        keep.append(i)
        j = i + 1
        while j < n and grp(j) == grp(i) and columns[j] == columns[i] and not used(j):
            j += 1
        i = j
    while keep and not used(keep[-1]):
        keep.pop()
    if not keep:
        return columns, column_groups, rows, col_numbers

    return (
        [columns[i] for i in keep],
        [column_groups[i] if i < len(column_groups) else [] for i in keep],
        [[(r[i] if i < len(r) else "") for i in keep] for r in rows],
        [col_numbers[i] for i in keep] if col_numbers and len(col_numbers) >= n else col_numbers,
    )


def parse_report(html: str) -> dict:
    """Parse satu halaman JasperReports menjadi {meta, columns, rows}.

    JasperReports memakai colspan/rowspan berat, jadi sel diekspansi dulu ke grid
    2D penuh agar setiap baris punya jumlah kolom yang sama.
    """
    trs = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S)

    # --- 1. ekspansi colspan/rowspan ke grid
    grid: list[list[str]] = []
    occupied: dict[tuple[int, int], str] = {}
    # Rentang sel asli per baris: (kolom_awal, colspan, teks). Dipakai untuk
    # mewarisi label dari header induk (lihat bagian 4).
    spans: list[list[tuple[int, int, str]]] = []
    for ri, tr in enumerate(trs):
        cells = re.findall(r"<t[dh]([^>]*)>(.*?)</t[dh]>", tr, re.S)
        row: list[str] = []
        row_spans: list[tuple[int, int, str]] = []
        col = 0
        for attrs, inner in cells:
            cs_m = re.search(r'colspan\s*=\s*"?(\d+)', attrs)
            rs_m = re.search(r'rowspan\s*=\s*"?(\d+)', attrs)
            cs = int(cs_m.group(1)) if cs_m else 1
            rs = int(rs_m.group(1)) if rs_m else 1
            val = cell_text(inner)
            while (ri, col) in occupied:
                row.append(occupied.pop((ri, col)))
                col += 1
            row.append(val)
            row_spans.append((col, cs, val))
            for k in range(1, cs):
                row.append("")
            for dr in range(1, rs):
                for dc in range(cs):
                    occupied[(ri + dr, col + dc)] = val if dc == 0 else ""
            col += cs
        while (ri, col) in occupied:
            row.append(occupied.pop((ri, col)))
            col += 1
        grid.append(row)
        spans.append(row_spans)

    width = max((len(r) for r in grid), default=0)
    grid = [r + [""] * (width - len(r)) for r in grid]

    if not grid or width == 0:
        return {"title": None, "subtitle": None, "period": None,
                "printedPeriod": None, "wilayah": {}, "columns": [],
                "columnGroups": [], "colNumbers": None, "rows": [],
                "empty": True, "emptyReason": "empty-table"}

    # JasperReports menandai hasil kosong dengan teks khusus, bukan tabel kosong.
    # `emptyReason` membedakan "server bilang tidak ada data" dari "tabel kosong"
    # supaya UI tidak menyuruh pengguna memanen ulang tanpa alasan.
    flat_upper = " ".join(v for row in grid for v in row).upper()
    if "DATA TIDAK DITEMUKAN" in flat_upper:
        return {"title": None, "subtitle": None, "period": None,
                "printedPeriod": None, "wilayah": {}, "columns": [],
                "columnGroups": [], "colNumbers": None, "rows": [],
                "empty": True, "emptyReason": "no-data"}

    def is_table_header_row(row: list[str]) -> bool:
        """Baris judul kolom tabel (bukan metadata), mis. NO/KODE/KECAMATAN.

        Sel dipecah jadi kata: label gabungan seperti "DESA/KELURAHAN" atau
        "JUMLAH KELOMPOK KEGIATAN ..." tidak pernah cocok bila dibandingkan utuh,
        sehingga header asli terlewat dan seluruh tabel bergeser (Tabel22D
        berakhir dengan kolom ":" dan "Kolom 12..30").
        """
        toks: set[str] = set()
        for v in row:
            for w in re.split(r"[^A-Za-z0-9]+", v.upper()):
                if w:
                    toks.add(w)
        return len(toks & set(HEADER_HINT)) >= 2

    def wilayah_pairs(vals: list[str]):
        """Ambil pasangan (kunci, nilai) wilayah dari sel-sel satu baris.

        Menangani dua bentuk cetak: satu sel ("Prov : X" / "Prov X") dan dua
        sel ("KABUPATEN", ": TANAH LAUT"). Placeholder `null` dan kata tingkat
        wilayah tanpa nama ("Tingkat : Kabupaten") diabaikan.
        """
        for i, v in enumerate(vals):
            # Pisah label dari nilainya: "Kab : X", "Kab: X", atau "Kab X".
            m = re.match(r"(?i)\s*(" + "|".join(WILAYAH_KEY) + r")\b\s*[:.]?\s*(.*)$", v)
            if not m:
                continue
            key = WILAYAH_KEY[m.group(1).lower()]
            val = m.group(2).strip(" .-")
            if not val and i + 1 < len(vals):
                nxt = vals[i + 1].lstrip()
                val = (nxt[1:] if nxt.startswith(":") else nxt).strip(" .-")
            if (val and len(val) <= 60 and re.search(r"[A-Za-z]{2}", val)
                    and val.lower() not in WILAYAH_KEY
                    and not re.search(r"\bnull\b", val, re.I)):
                yield key, val

    # --- 2. metadata dokumen
    title = subtitle = period = None
    # Label periode apa adanya dari halaman (satu-satunya ground truth cetak).
    printed_period = None
    # Label periode yang nilainya dicetak di baris berikutnya, mis. ["TAHUN :"].
    pending_label = None
    wilayah: dict[str, str] = {}
    # Metadata dicetak sebelum tabel; berhenti di baris judul kolom pertama.
    for row in grid[:24]:
        vals = [v for v in row if v]
        if not vals:
            continue
        # Berhenti hanya di baris judul kolom yang PENUH (>=3 sel). Judul
        # laporan seperti "JUMLAH TEMPAT PELAYANAN KB" juga cocok dengan
        # heuristik header, dan dulu memotong pemindaian sebelum baris
        # "TAHUN"/wilayah terbaca (live YAN KB per kecamatan).
        if len(vals) >= 3 and is_table_header_row(row):
            break
        for key, val in wilayah_pairs(vals):
            wilayah.setdefault(key, val)

        # Periode bisa dicetak tiga bentuk: satu sel ("TAHUN: 2026"), dua sel
        # (["PERIODE", ": SEMESTER II 2023"]) atau label & nilai terpisah
        # (["TAHUN :"] lalu ["2026"]). Cocokkan pada baris yang sudah digabung.
        joined = re.sub(r"\s+", " ", " ".join(vals)).strip()
        if pending_label:
            if re.fullmatch(r"[\d/\-.\s]+", joined):
                joined = f"{pending_label} {joined}"
            pending_label = None
        # "BULAN" ikut dikenali: laporan bulanan DALLAP/YAN KB mencetak
        # "BULAN : OKT - 2026" (bukan "TAHUN"/"PERIODE"), dan tanpa ini
        # printedPeriod tetap None sehingga periodStatus selalu "unknown".
        if re.match(r"(?i)^(TAHUN|PERIODE|BULAN)\b", joined):
            val = usable_period(joined)
            if val:
                period = period or val
                printed_period = printed_period or joined
            elif re.fullmatch(r"(?i)(TAHUN|PERIODE|BULAN)\s*:?", joined):
                # Placeholder tanpa nilai ("TAHUN :") -> tunggu baris berikut.
                pending_label = joined
            else:
                # Placeholder berisi nilai tak terpakai ("TAHUN : null"):
                # simpan mentahnya agar bisa dibedakan dari "tidak tercetak".
                printed_period = printed_period or joined
            continue

        if len(vals) == 1:
            t = vals[0]
            if t.upper().startswith("TABEL") and not title:
                title = t
            elif (title and not subtitle and len(t) > 3
                  and not t.upper().startswith("TAHUN")
                  and not re.fullmatch(r"null", t, re.I)):
                subtitle = t

    # --- 3. blok header
    # Dokumen "LEMBAR SAMBUNGAN" (mis. DALLAP Tabel20D/21D/22D) memecah satu
    # tabel matriks ke beberapa halaman; hasil parsenya bukan tabel utuh (0
    # baris, atau "header" berupa baris angka). Menampilkannya sebagai tabel
    # kosong menyesatkan — angkanya ada di HTML, hanya tidak tersusun.
    if "LEMBAR SAMBUNGAN" in flat_upper:
        return {
            "title": title, "subtitle": subtitle, "period": period,
            "printedPeriod": printed_period,
            "wilayah": wilayah, "columns": [], "colNumbers": None,
            "columnGroups": [], "rows": [], "empty": True,
            "emptyReason": "layout-tak-terbaca",
        }

    # Utamakan baris yang benar-benar berisi >=2 judul kolom. Heuristik lama
    # ("mengandung satu kata hint") menangkap baris METADATA seperti
    # "Kecamatan : TAKISUNG", sehingga header asli terlewat dan tabel bergeser
    # (Tabel22D: kolom ":" + "Kolom 12..30", nama desa tidak terbaca).
    def is_index_row(row: list[str]) -> bool:
        """Baris penomoran kolom: (1) (2) (3) 3=4+12+13 6=5/4*100 — bukan header/data."""
        vals = [v for v in row if v]
        if len(vals) < 3:
            return False
        # `/` dan `%` ikut diizinkan: rumus kolom sering ditulis "6 = 5/4*100".
        # Aman karena semua sel harus pendek & numerik — baris data selalu punya
        # nama kecamatan/desa, yang tidak cocok dengan pola ini.
        return all(re.fullmatch(r"[\d\s.,=+\-∑Σ()*/%]*", v) and len(v) <= 14 for v in vals)

    def numeric_count(row: list[str]) -> int:
        return sum(1 for v in row if v and re.fullmatch(r"[\d.,\-]+", v))

    def is_data_row(row: list[str]) -> bool:
        """Baris data, bukan lanjutan header.

        Dua bentuk yang harus dikenali:
        - baris dengan >=2 sel numerik (tabel angka biasa);
        - baris berpola "kode | teks": kode 4+ digit (YAN KB per kecamatan) atau
          nomor baris 1-3 digit diikuti nama (mis. "1 | TAKISUNG | 21 | 16") —
          tabel dengan penanda `V` hanya punya SATU sel numerik.
        """
        vals = [v for v in row if v.strip()]
        if len(vals) < 2:
            return False
        first = vals[0]
        if numeric_count(row) >= 2 or re.fullmatch(r"\d{4,}", first):
            return True
        return bool(re.fullmatch(r"\d{1,4}", first)
                    and any(re.search(r"[A-Za-z]{3,}", v) for v in vals[1:]))

    def is_table_header_row(row: list[str]) -> bool:
        """Baris judul kolom tabel (bukan metadata), mis. NO/KODE/KECAMATAN.

        Sel dipecah jadi kata: label gabungan seperti "DESA/KELURAHAN" atau
        "JUMLAH KELOMPOK KEGIATAN ..." tidak pernah cocok bila dibandingkan utuh,
        sehingga header asli terlewat dan seluruh tabel bergeser (Tabel22D
        berakhir dengan kolom ":" dan "Kolom 12..30").
        """
        toks: set[str] = set()
        for v in row:
            for w in re.split(r"[^A-Za-z0-9]+", v.upper()):
                if w:
                    toks.add(w)
        return len(toks & set(HEADER_HINT)) >= 2

    # Heuristik header: baris dengan >=2 kata kunci judul kolom, lalu cadangan
    # "mengandung minimal satu kata kunci". Dokumen yang labelnya terpecah ke
    # beberapa baris dan tidak punya satu baris pun dengan dua kata kunci masih
    # bisa salah; menanganinya butuh parser sadar-layout (tabel header & body
    # dicetak sebagai tabel terpisah dengan origin kolom berbeda).
    header_idx = None
    for i, row in enumerate(grid):
        vals = [v for v in row if v]
        if len(vals) >= 3 and is_table_header_row(row):
            header_idx = i
            break
    if header_idx is None:
        for i, row in enumerate(grid):
            vals = [v for v in row if v]
            if len(vals) < 3:
                continue
            if any(any(h in v.upper() for h in HEADER_HINT) for v in vals):
                header_idx = i
                break

    def has_text(row: list[str]) -> bool:
        return any(re.search(r"[A-Za-z]{2,}", v) for v in row)

    if header_idx is None:
        body = [r for r in grid if any(r)]
        has_body = any(any(x.strip() for x in r) for r in body)
        return {"title": title, "subtitle": subtitle, "period": period,
                "printedPeriod": printed_period,
                "wilayah": wilayah, "columns": [], "colNumbers": None,
                "columnGroups": [], "rows": body,
                "empty": not has_body,
                "emptyReason": None if has_body else "empty-table"}

    def numeric_count(row: list[str]) -> int:
        return sum(1 for v in row if v and re.fullmatch(r"[\d.,\-]+", v))

    header_rows: list[list[str]] = []
    header_row_idx: list[int] = []
    index_rows: list[list[str]] = []
    data_start = None
    for i in range(header_idx, len(grid)):
        row = grid[i]
        if not any(v.strip() for v in row):
            continue
        if is_index_row(row):
            index_rows.append(row)
            continue
        if i > header_idx and is_data_row(row):
            data_start = i
            break
        header_rows.append(row)
        header_row_idx.append(i)
        if len(header_rows) > 5:
            data_start = i + 1
            break

    # --- 4. nama kolom: gabung path header, pakai daun; beri prefiks bila duplikat
    # `paths` menyimpan hierarki header apa adanya (induk -> anak), sehingga
    # UI bisa merender header bertingkat seperti dokumen aslinya. Nilai ini
    # diekspor sebagai `columnGroups`; `columns` tetap rata untuk kompatibilitas.
    # Path dibangun dari RENTANG SEL ASLI (start, colspan, teks), bukan dari grid
    # hasil ekspansi. Grid hanya menaruh teks di kolom pertama sel ber-colspan,
    # sehingga anak-anak kolom kedua dan seterusnya kehilangan nama induknya
    # (mis. "VIRTUAL" kehilangan induk "CARA PENYULUHAN"). Data rows tetap
    # memakai grid apa adanya supaya nilai tidak terduplikasi.
    paths: list[list[str]] = [[] for _ in range(width)]
    for ri in header_row_idx:
        for start, cs, txt in spans[ri]:
            if not txt:
                continue
            for c in range(start, min(start + cs, width)):
                if txt not in paths[c]:
                    paths[c].append(txt)


    leaves = [(p[-1] if p else "") for p in paths]
    counts: dict[str, int] = {}
    for lf in leaves:
        counts[lf] = counts.get(lf, 0) + 1

    columns: list[str] = []
    for p in paths:
        if not p:
            columns.append("")
            continue
        lf = p[-1]
        if counts[lf] > 1 and len(p) >= 2:
            columns.append(f"{p[-2]} / {lf}")
        else:
            columns.append(lf)

    column_groups = [list(p) for p in paths]

    # nomor kolom dari baris indeks (kalau ada), untuk referensi
    col_numbers = None
    if index_rows:
        cand = index_rows[-1]
        if sum(1 for v in cand if v) >= width * 0.6:
            col_numbers = cand

    # --- 5. baris data
    rows: list[list[str]] = []
    if data_start is not None:
        for row in grid[data_start:]:
            if not any(v.strip() for v in row):
                continue
            if is_index_row(row):
                continue
            # Baris footer JasperReports ("Sumber: ...", "Dicetak: ...") bukan data.
            # Tanda ":" wajib ada: tanpa itu desa bernama "SUMBER MAKMUR" /
            # "SUMBER MULIA" / "SUMBER JAYA" ikut terbuang dan laporan per
            # kecamatan kehilangan baris desa tersebut.
            filled = [v for v in row if v.strip()]
            if len(filled) <= 2 and re.match(
                r"^(sumber|dicetak|diprint|halaman|page|cetak)\s*:", filled[0].strip(), re.I
            ):
                continue
            rows.append(row)

    # Buang kolom yang seluruhnya kosong di ujung kanan/kiri (artefak layout).
    if rows and columns:
        keep = [i for i in range(len(columns))
                if any((r[i] if i < len(r) else "").strip() for r in rows)]
        if keep:
            lo, hi = keep[0], keep[-1]
            columns = columns[lo:hi + 1]
            rows = [(r[lo:hi + 1] if len(r) >= hi + 1 else r[lo:] + [""] * (hi + 1 - len(r))) for r in rows]
            if col_numbers:
                col_numbers = col_numbers[lo:hi + 1]
            if column_groups:
                column_groups = column_groups[lo:hi + 1]
            # Rentang sel ikut digeser agar indeksnya tetap sejajar `columns`.
            spans = [[(start - lo, cs, txt) for start, cs, txt in row]
                     for row in spans]

    # --- 6. label kolom yang kosong
    # JasperReports kadang tidak mencetak sel anak untuk sebagian kolom. Untuk
    # kolom BERISI DATA, warisi nama grup induk terdekat; kolom kosong (spacer
    # layout) sengaja diberi "Kolom N" saja agar tidak meminjam nama tetangga.
    def index_label(col: int) -> str:
        if col_numbers and col < len(col_numbers):
            # Baris indeks ditulis "(1) (2) 3=Σ(4-12)"; ambil angkanya saja.
            num = col_numbers[col].strip().strip("()[] ")
            if num:
                return f"Kolom {num}"
        return f"Kolom {col + 1}"

    def parent_label(col: int) -> str:
        """Nama grup induk terdekat yang membentang di atas `col`.

        Level terdalam dilewati: sel lebar di level itu adalah tetangga
        (mis. "PERORANGAN" mencakup kolom di sebelahnya), bukan induk kolom ini.
        """
        for level in range(len(header_rows) - 2, -1, -1):
            for start, cs, txt in spans[header_row_idx[level]]:
                if txt and start <= col < start + cs:
                    return txt
        return ""

    filled: list[str] = []
    for i, lbl in enumerate(columns):
        if lbl:
            filled.append(lbl)
            continue
        has_data = any((r[i] if i < len(r) else "").strip() for r in rows)
        inherited = parent_label(i) if has_data else ""
        # Hindari label kembar: warisan grup sering sama dengan sel tetangga.
        if inherited and inherited not in filled:
            filled.append(inherited)
        else:
            filled.append(index_label(i))
    columns = filled

    # --- 7. kolom layout (colspan) yang kembar & kosong dilebur
    columns, column_groups, rows, col_numbers = collapse_layout_columns(
        columns, column_groups, rows, col_numbers)

    # `printedPeriod` = label periode apa adanya dari halaman. `periodStatus`
    # TIDAK dihitung di sini: parse_report murni HTML->dict dan tidak tahu
    # periode yang diminta. Status dihitung pemanggil (lihat `work`).
    return {
        "title": title, "subtitle": subtitle, "period": period,
        "printedPeriod": printed_period,
        "wilayah": wilayah, "columns": columns, "colNumbers": col_numbers,
        "columnGroups": column_groups, "rows": rows, "empty": not rows,
        "emptyReason": None if rows else "empty-table",
    }


# ---------------------------------------------------------------- build

def build_catalog(token):
    raw = json.loads(fetch(CATALOG, token))
    return raw


MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
              "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]


# Kategori kumulatif butuh rentang bulan, bukan satu bulan. Diverifikasi live
# 2026-10 dengan sel non-nol Tabel1:
#   Catin-Komulatif      tahun=24, tahun+bulan=141, awal+akhir=24  -> pakai `bulan`
#   Bumil-Komulatif      tahun=26, tahun+bulan=26,  awal+akhir=168 -> pakai rentang
#   Pascasalin-Komulatif tahun=47, tahun+bulan=47,  awal+akhir=253 -> pakai rentang
#   Baduta-Kumulatif     tahun=29, tahun+bulan=29,  awal+akhir=220 -> pakai rentang
# Tanpa filter yang benar, laporan "berisi" tapi angkanya cuma potongan tahun.
RANGE_CUMULATIVE = {"bumil", "pascasalin", "baduta", "elsimilbaduta"}


def period_type_of(category: str) -> str:
    """`bulanan` | `cumulative` | `annual`."""
    c = category.lower()
    if "komulatif" in c or "kumulatif" in c:
        return "cumulative"
    return "monthly" if "bulanan" in c else "annual"


def period_label(key: str) -> str:
    if "-" in key:
        y, m = key.split("-")
        return f"{MONTH_ABBR[int(m) - 1]} {y}"
    return key


def enumerate_periods(args) -> tuple[list[str], list[str]]:
    """Kembalikan (keys_tahunan, keys_bulanan) yang akan dipanen."""
    annual = [] if args.skip_annual else [str(y) for y in args.years]
    monthly = [] if args.skip_monthly else [
        f"{y}-{m:02d}" for y in args.years for m in args.months]
    # Laporan kumulatif dipanen per bulan juga (satu file per bulan akhir).
    return annual, monthly


def report_url(module, report, args, group, period_type, period_key):
    svc = MODULES[module]
    ov = (svc.get("groupOverrides") or {}).get(group or "", {})
    host = ov.get("host", svc["host"])
    service = ov.get("service", svc["service"])
    category = ov.get("category", report["reportCategory"])
    filt = {"reportName": report["reportName"], "reportType": "html",
            "reportCategory": category}
    # Laporan bulanan: kirim "tahun" + "bulan" (int) untuk SEMUA kategori
    # monthly — jangan menyalin bundle aplikasi. Bundle `_re/js/chunks/11.js`
    # hanya menambahkan "bulan" bila `"Dallap-Bulanan" === catTable`, tetapi
    # uji live membuktikan `Dallap-RekapBulanan` juga menghormati "bulan".
    # Diverifikasi live (2026-10, kab 322):
    #   kategori              | periode saja | tahun saja | tahun+bulan
    #   YanKB-Bulanan-Kec     |   11 td      |   365 td   |   365 td (isi beda/bln)
    #   Dallap-Bulanan        |   11 td      |   272 td   |   272 td (isi beda/bln)
    #   Dallap-RekapBulanan   |    0 td      |     9 td   |   242 td (isi beda/bln)
    # Kesimpulan: "periode" selalu salah (diabaikan server); "bulan" wajib agar
    # angkanya benar-benar per bulan.
    if period_type in ("monthly", "cumulative"):
        year, month = period_key.split("-")
        filt["tahun"] = year
        cat_l = category.lower()
        if period_type == "cumulative" and any(k in cat_l for k in RANGE_CUMULATIVE):
            # Kumulatif (kecuali Catin) memakai rentang bulan, bukan satu bulan.
            filt["bulanAwal"] = 1
            filt["bulanAkhir"] = int(month)
        else:
            filt["bulan"] = int(month)
    else:
        filt["tahun"] = period_key
    filt["provinsiId"] = str(args.prov)
    if args.kab:
        filt["kabupatenId"] = str(args.kab)
    base = BASE[host]
    if service:
        base = f"{base}/{service}"
    url = base + "/viewReport?filterPencarian=" + urllib.parse.quote(
        json.dumps(filt, separators=(",", ":")))
    return url, filt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prov", type=int, default=22)
    ap.add_argument("--kab", type=int, default=322)
    ap.add_argument("--years", default="2026",
                    help="daftar tahun dipisah koma, mis. 2025,2026")
    ap.add_argument("--months", default="1-10",
                    help="bulan untuk laporan bulanan: '1-10' atau '1,2,3'")
    ap.add_argument("--out", default="public/data")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--retry-known-empty", action="store_true",
                    help="ambil ulang laporan yang biasanya body 0 byte "
                         "(lihat KNOWN_EMPTY)")
    ap.add_argument("--only", default=None, help="modul: yankb|dallap|krs|elsimil")
    ap.add_argument("--max", type=int, default=0, help="batasi jumlah job (0=semua)")
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--index-only", action="store_true",
                    help="susun ulang index.json dari file lokal")
    ap.add_argument("--skip-annual", action="store_true",
                    help="jangan panen laporan tahunan")
    ap.add_argument("--skip-monthly", action="store_true",
                    help="jangan panen laporan bulanan")
    args = ap.parse_args()
    args.years = [int(y) for y in str(args.years).split(",") if y.strip()]
    args.months = _parse_months(args.months)

    # Token OPSIONAL. Endpoint laporan SIGA saat ini tidak menegakkan
    # autentikasi (lihat reverse-engineering.md §13.1), jadi panen bisa jalan
    # tanpa kredensial — itu yang membuat cron bulanan tidak perlu menyimpan
    # secret. Kalau TOKEN diisi, header Authorization tetap dikirim; pakai itu
    # begitu pemilik sistem menegakkan verifikasi JWT.
    token = os.environ.get("TOKEN")
    if not token and not args.index_only:
        print("  INFO tanpa TOKEN — memakai endpoint apa adanya (tanpa Authorization)",
              file=sys.stderr)

    if args.index_only:
        mods = [args.only] if args.only else list(MODULES)
        write_index(args, merge_index(args, collect_local(args), mods))
        return

    catalog = build_catalog(token)
    annual_keys, monthly_keys = enumerate_periods(args)

    jobs = []
    mods = [args.only] if args.only else list(MODULES)
    for mod in mods:
        cfg = MODULES[mod]
        os.makedirs(os.path.join(args.out, mod), exist_ok=True)
        for group in cfg["groups"]:
            for rep in catalog.get(group, []):
                cat = rep["reportCategory"]
                if (cat, rep["reportName"]) in PII_REPORTS:
                    print(f"  SKIP PII {mod}/{rep['reportName']}", file=sys.stderr)
                    continue
                if any(k == cat and v is None for k, v in PII_REPORTS):
                    print(f"  SKIP PII {mod}/{cat}", file=sys.stderr)
                    continue
                ptype = period_type_of(cat)
                keys = annual_keys if ptype == "annual" else monthly_keys
                for key in keys:
                    jobs.append((mod, cfg, group, rep, ptype, key))

    if args.max:
        jobs = jobs[: args.max]

    def work(job):
        mod, cfg, group, rep, ptype, key = job
        cat = rep["reportCategory"]
        fname = f"{cat}__{rep['reportName']}__{key}".replace("/", "_")
        path = os.path.join(args.out, mod, fname + ".json")
        url, filt = report_url(mod, rep, args, group, ptype, key)

        # Cache hanya dipakai bila isinya masih SAH. File lama bisa basi karena:
        #   - panen sebelumnya error (jaringan/server) -> wajib dicoba lagi;
        #   - dibuat dengan bentuk filter lama (`periode`), yang diabaikan server
        #     sehingga isinya kosong walau sebenarnya ada data.
        # Tanpa pemeriksaan ini, `--force` harus dipakai untuk SEMUA file setiap
        # kali panen parsial, dan itu berjam-jam untuk 1570 periode.
        if os.path.exists(path) and not args.force:
            try:
                with open(path, encoding="utf-8") as f:
                    cached = json.load(f)
                stale = (
                    bool(cached.get("error"))
                    or cached.get("filter") != filt
                    # Skema baru: file lama belum punya hierarki header.
                    or "columnGroups" not in cached
                )
                if not stale:
                    return ("cache", job, cached, fname)
            except Exception:  # noqa: BLE001
                pass

        base_meta = {
            "module": mod, "moduleLabel": cfg["label"], "group": group,
            "reportName": rep["reportName"], "reportCategory": filt["reportCategory"],
            "description": rep.get("reportDescription", ""),
            "periodType": ptype, "periodKey": key, "periodLabel": period_label(key),
            "filter": filt, "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "source": "SIGA BKKBN — snapshot statis",
        }

        # Laporan yang templatnya tidak ada (body 0 byte) tidak perlu diambil
        # ulang tiap panen: 4 percobaan dengan jeda, hasilnya tetap sama.
        if not args.retry_known_empty and rep["reportName"] in KNOWN_EMPTY.get(cat, ()):
            if os.path.exists(path):
                try:
                    with open(path, encoding="utf-8") as f:
                        cached = json.load(f)
                    # Stub `fetch-error` lama diganti `no-data`: sebabnya bukan
                    # gangguan jaringan, templatnya memang tidak ada.
                    if not cached.get("error") and cached.get("emptyReason") == "no-data":
                        return ("cache", job, cached, fname)
                except Exception:  # noqa: BLE001
                    pass
            stub = {"title": rep["reportName"],
                    "subtitle": rep.get("reportDescription", ""),
                    "period": None, "printedPeriod": None, "printedYear": None,
                    "periodStatus": "unknown",
                    "wilayah": {}, "columns": [], "columnGroups": [], "rows": [],
                    "empty": True, "emptyReason": "no-data", **base_meta}
            with open(path, "w", encoding="utf-8") as f:
                json.dump(stub, f, ensure_ascii=False, separators=(",", ":"))
            return ("skip", job, stub, fname)

        try:
            t0 = time.monotonic()
            html = fetch(url, token)
            took = time.monotonic() - t0
            if took >= 10:
                print(f"  SLOW {mod}/{rep['reportName']}/{key} {took:.0f}s",
                      file=sys.stderr)
        except Exception as e:  # noqa: BLE001
            # Satu gangguan jaringan tidak boleh menghapus hasil panen yang sah:
            # bila berkas lama sudah terparse tanpa error, biarkan apa adanya.
            prev = None
            if os.path.exists(path):
                try:
                    with open(path, encoding="utf-8") as f:
                        prev = json.load(f)
                except Exception:  # noqa: BLE001
                    prev = None
            if prev and not prev.get("error"):
                return ("kept", job, prev, fname)

            stub = {"title": rep["reportName"],
                    "subtitle": rep.get("reportDescription", ""),
                    "period": None, "printedPeriod": None, "printedYear": None,
                    "periodStatus": "unknown",
                    "wilayah": {}, "columns": [], "rows": [],
                    "empty": True, "emptyReason": "fetch-error",
                    "error": f"{type(e).__name__}: {e}"[:200],
                    **base_meta}
            with open(path, "w", encoding="utf-8") as f:
                json.dump(stub, f, ensure_ascii=False, separators=(",", ":"))
            return ("err", job, stub, fname)

        parsed = parse_report(html)
        # Status tri-state dihitung di sini karena hanya pemanggil yang tahu
        # periode yang DIMINTA (parse_report sengaja murni HTML->dict).
        printed = parsed.get("printedPeriod")
        parsed["printedYear"] = extract_printed_period(printed)[0]
        parsed["periodStatus"] = period_status(printed, key)
        parsed.update(base_meta)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(parsed, f, ensure_ascii=False, separators=(",", ":"))
        return ("ok", job, parsed, fname)

    by_id: dict[tuple, dict] = {}
    done = ok = err = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(work, j) for j in jobs]
        for fut in as_completed(futures):
            status, job, parsed, fname = fut.result()
            mod, cfg, group, rep, ptype, key = job
            done += 1
            if status == "err":
                err += 1
                print(f"  ERR  {mod}/{rep['reportName']}/{key}: "
                      f"{parsed.get('error', '')[:70]}", file=sys.stderr)
            elif status == "kept":
                err += 1
                print(f"  KEEP {mod}/{rep['reportName']}/{key}: gagal ambil ulang, "
                      f"berkas lama ({parsed.get('fetchedAt', '?')}) dipertahankan",
                      file=sys.stderr)
            elif status == "ok":
                ok += 1
                note = "kosong" if parsed["empty"] else f"{len(parsed['rows'])} baris"
                print(f"  OK   {mod}/{rep['reportCategory']}/{rep['reportName']}/{key}"
                      f" -> {note}", file=sys.stderr)
            ident = (mod, group, rep["reportName"], rep["reportCategory"], ptype)
            slot = by_id.setdefault(ident, {"mod": mod, "cfg": cfg, "group": group,
                                            "rep": rep, "ptype": ptype, "periods": []})
            slot["periods"].append({
                "key": key,
                "label": period_label(key),
                "file": f"{mod}/{fname}.json",
                "empty": parsed.get("empty", True),
                "error": parsed.get("error"),
                "rowCount": len(parsed.get("rows", [])),
                "colCount": len(parsed.get("columns", [])),
                "periodStatus": parsed.get("periodStatus") or "unknown",
            })

    index = merge_index(args, [entry_from(slot) for slot in by_id.values()], mods)
    print(f"\n{done} job: {ok} ok, {err} error", file=sys.stderr)
    write_index(args, index)


def _parse_months(spec: str) -> list[int]:
    out: list[int] = []
    for part in str(spec).split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return sorted({m for m in out if 1 <= m <= 12})


def collect_local(args) -> list[dict]:
    """Susun index dari file yang sudah ada di disk (tanpa jaringan)."""
    by_id: dict[tuple, dict] = {}
    for mod in ([args.only] if args.only else list(MODULES)):
        cfg = MODULES[mod]
        d = os.path.join(args.out, mod)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".json"):
                continue
            # File bisa setengah tertulis bila panen terbunuh saat json.dump
            # (tidak atomik). Lewati, jangan gagalkan seluruh penyusunan index.
            try:
                with open(os.path.join(d, fn), encoding="utf-8") as f:
                    parsed = json.load(f)
            except (OSError, ValueError) as e:  # noqa: BLE001
                print(f"  SKIP rusak {mod}/{fn}: {type(e).__name__}", file=sys.stderr)
                continue
            # Kategori adalah sumber kebenaran, bukan `periodType` tersimpan:
            # file lama memuat "annual" untuk laporan yang sekarang tergolong
            # kumulatif, sehingga satu laporan muncul dua kali di index.
            ptype = period_type_of(parsed.get("reportCategory", ""))
            ident = (mod, parsed.get("group", ""), parsed.get("reportName", ""),
                     parsed.get("reportCategory", ""), ptype)
            slot = by_id.setdefault(ident, {
                "mod": mod, "cfg": cfg, "group": parsed.get("group", ""),
                "rep": {"reportName": parsed.get("reportName", ""),
                        "reportCategory": parsed.get("reportCategory", ""),
                        "reportDescription": parsed.get("description", "")},
                "ptype": ptype, "periods": [],
            })
            key = parsed.get("periodKey", "")
            slot["periods"].append({
                "key": key,
                "label": parsed.get("periodLabel") or period_label(key),
                "file": f"{mod}/{fn[:-5]}.json",
                "empty": parsed.get("empty", True),
                "error": parsed.get("error"),
                "rowCount": len(parsed.get("rows", [])),
                "colCount": len(parsed.get("columns", [])),
                # Berkas lama (sebelum perubahan ini) belum punya periodStatus.
                "periodStatus": parsed.get("periodStatus") or "unknown",
            })
    return [entry_from(slot) for slot in by_id.values()]


def merge_index(args, index: list[dict], mods: list[str]) -> list[dict]:
    """Gabungkan entri baru ke index.json lama agar katalog tetap utuh.

    `--only` hanya membatasi modul yang DIPANEN, bukan isi index. Tanpa merge,
    hasil panen sebagian akan menimpa katalog dengan 47 laporan, bukan 300.
    """
    path = os.path.join(args.out, "index.json")
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
        old_reports = old["reports"]
        if not isinstance(old_reports, list):
            raise ValueError("reports bukan list")
    except (OSError, ValueError, KeyError, TypeError) as e:  # index hilang/rusak
        print(f"  index lama tidak terbaca ({e.__class__.__name__}), "
              f"memakai hasil panen saja", file=sys.stderr)
        return index

    # Merge PER-PERIODE, bukan per-laporan. Panen parsial (`--months 10`,
    # `--skip-annual`, `--max`) hanya menyegarkan sebagian periode; periode lain
    # dari laporan yang sama harus tetap ada di index. Bug lama membuang laporan
    # utuh sehingga 1848 periode menyusut jadi 1425.
    #
    # Kunci identitas = (module, group, reportName, reportCategory); kunci
    # periode = `file`, yang sekaligus mendedup identitas kembar (mis.
    # `krs/STUNTING__Tabel4__2026.json` tercatat "STUNTING" di index lama dan
    # "STUNTING2025" di index baru karena `groupOverrides` menimpa kategori).
    fresh_ids = {(r["module"], r["group"], r["reportName"], r["reportCategory"])
                 for r in index}
    fresh_files = {p["file"] for r in index for p in r.get("periods", [])}
    by_ident = {(r["module"], r["group"], r["reportName"], r["reportCategory"]): r
                for r in index}

    added = 0
    dropped = 0
    for old_rep in old_reports:
        ident = (old_rep.get("module"), old_rep.get("group"),
                 old_rep.get("reportName"), old_rep.get("reportCategory"))
        kept_periods = []
        for p in old_rep.get("periods", []):
            if p.get("file") in fresh_files:
                continue
            # Berkas bisa sudah dihapus/diganti (mis. laporan kumulatif tahunan
            # lama digantikan satu berkas per bulan akhir). Mempertahankan
            # entri seperti itu membuat index menunjuk berkas yang tidak ada,
            # dan UI gagal memuatnya (404).
            if not os.path.exists(os.path.join(args.out, p.get("file", ""))):
                dropped += 1
                continue
            kept_periods.append(p)
        if not kept_periods:
            continue
        if ident in fresh_ids:
            by_ident[ident]["periods"].extend(kept_periods)
        else:
            old_rep["periods"] = kept_periods
            index.append(old_rep)
            by_ident[ident] = old_rep
        added += len(kept_periods)

    if dropped:
        print(f"  merge index: {dropped} periode lama dibuang (berkasnya tidak ada)",
              file=sys.stderr)
    if added:
        print(f"  merge index: {added} periode lama dipertahankan", file=sys.stderr)
    return index


def write_index(args, index):
    index.sort(key=lambda r: (r["module"], r["group"], r["reportName"]))
    for r in index:
        r["periods"].sort(key=lambda p: p["key"], reverse=True)
    meta = {
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "wilayah": {"provinsi": "Kalimantan Selatan", "provinsiId": args.prov,
                    "kabupaten": "Tanah Laut", "kabupatenId": args.kab},
        "years": args.years,
        "months": args.months,
        "totalReports": len(index),
        "totalPeriods": sum(len(r["periods"]) for r in index),
        "modules": [{"id": m, "label": MODULES[m]["label"]} for m in MODULES],
        "reports": index,
    }
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "index.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(f"Selesai: {len(index)} laporan / {meta['totalPeriods']} periode "
          f"-> {args.out}/index.json", file=sys.stderr)


def entry_from(slot):
    rep = slot["rep"]
    periods = slot["periods"]
    filled = [p for p in periods if not p["empty"] and not p["error"]]
    return {
        "module": slot["mod"],
        "moduleLabel": slot["cfg"]["label"],
        "group": slot["group"],
        "reportName": rep["reportName"],
        "reportCategory": rep["reportCategory"],
        "description": rep.get("reportDescription", ""),
        "periodType": slot["ptype"],
        "periods": periods,
        "rowCount": max((p["rowCount"] for p in filled), default=0),
        "colCount": max((p["colCount"] for p in filled), default=0),
        "empty": not filled,
        "error": None if filled else next(
            (p["error"] for p in periods if p["error"]), None),
    }


if __name__ == "__main__":
    main()
