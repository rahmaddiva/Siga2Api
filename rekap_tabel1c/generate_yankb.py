#!/usr/bin/env python3
"""Rekap bulanan YAN KB -> PDF, satu PDF per laporan.

Laporan yang direkap (Tabel3 & Tabel4, YanKB-Bulanan-Kec):
- Tabel 3: JUMLAH PELAYANAN PESERTA KB BARU BERDASARKAN METODE KONTRASEPSI
- Tabel 4: JUMLAH PELAYANAN PESERTA KB BARU PASCA PERSALINAN BERDASARKAN
  METODE KONTRASEPSI

Sumber: public/data/yankb/YanKB-Bulanan-Kec__<tabel>__<tahun>-<bulan>.json
Output: docs/<tabel>_<nama>_Rekap_<tahun>_<bulan awal>-<bulan akhir>.pdf

Tabel disusun per bulan: tiap bulan satu blok (baris = wilayah, kolom = metode
kontrasepsi), dengan hierarki header seperti dokumen aslinya.

Jalankan dari root repo:
    python rekap_tabel1c/generate_yankb.py            # Jan-Apr 2026
    python rekap_tabel1c/generate_yankb.py --months 1-6
"""
import argparse
import json
import os
import sys

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (PageBreak, Paragraph, SimpleDocTemplate, Spacer,
                               Table, TableStyle)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "public", "data", "yankb")
OUT_DIR = os.path.join(ROOT, "docs")

BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli",
         "Agustus", "September", "Oktober", "November", "Desember"]

# (reportName, slug nama file, judul) -- urutan = urutan cetak.
REPORTS = [
    ("Tabel3", "Pelayanan-KB-Baru",
     "JUMLAH PELAYANAN PESERTA KB BARU BERDASARKAN METODE KONTRASEPSI"),
    ("Tabel4", "Pelayanan-KB-Baru-Pasca-Persalinan",
     "JUMLAH PELAYANAN PESERTA KB BARU PASCA PERSALINAN BERDASARKAN METODE KONTRASEPSI"),
]


def load(report: str, tahun: int, bulan: int) -> dict | None:
    path = os.path.join(DATA, f"YanKB-Bulanan-Kec__{report}__{tahun}-{bulan:02d}.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def header_matrix(groups: list[list[str]]) -> list[list[tuple[str, int, int]]]:
    """Ubah columnGroups -> grid header (teks, colspan, rowspan), seperti DataTable.

    Jumlah baris = path terpanjang; daun menempati baris terakhir path-nya dan
    dijulangkan (rowspan) sampai baris terakhir. Sel yang tertutup rowspan dari
    baris atas tetap ada di grid (teks kosong) karena SPAN reportlab butuh
    koordinat selnya; sel bertetangga digabung bila teks DAN rowspan sama.
    """
    ncols = len(groups)
    max_len = max((len(g) for g in groups), default=1)
    if max_len <= 1:
        return [[(g[0] if g else "", 1, 1) for g in groups]]

    grid = [[""] * ncols for _ in range(max_len)]
    rowspan = [[1] * ncols for _ in range(max_len)]
    for c, g in enumerate(groups):
        for level, txt in enumerate(g):
            grid[level][c] = txt
            if level == len(g) - 1:
                rowspan[level][c] = max_len - len(g) + 1

    rows: list[list[tuple[str, int, int]]] = []
    for level in range(max_len):
        row: list[tuple[str, int, int]] = []
        for c in range(ncols):
            txt, rs = grid[level][c], rowspan[level][c]
            if not txt:
                # Sel tertutup span dari atas: placeholder agar koordinat utuh.
                row.append(("", 1, 1))
            elif row and row[-1][0] == txt and row[-1][2] == rs and txt:
                t, cs, r = row[-1]
                row[-1] = (t, cs + 1, r)
            else:
                row.append((txt, 1, rs))
        rows.append(row)
    return rows


def build_report(report: str, slug: str, judul: str, tahun: int,
                 m_start: int, m_end: int) -> str:
    months = list(range(m_start, m_end + 1))
    slots = [(m, load(report, tahun, m)) for m in months]
    avail = [(m, d) for m, d in slots if d is not None and not d.get("error")]
    if not avail:
        sys.exit(f"Tidak ada data {report} untuk periode ini.")

    styles = getSampleStyleSheet()
    title = ParagraphStyle("t", parent=styles["Title"], fontSize=13, spaceAfter=2)
    sub = ParagraphStyle("s", parent=styles["Heading2"], fontSize=10.5,
                         alignment=1, spaceAfter=2)
    note = ParagraphStyle("n", parent=styles["Normal"], fontSize=8,
                          textColor=colors.HexColor("#555555"), alignment=1)
    month = ParagraphStyle("m", parent=styles["Heading3"], fontSize=10,
                           spaceBefore=6, spaceAfter=4)
    cell = ParagraphStyle("c", parent=styles["Normal"], fontSize=7, leading=8.2)
    cell_b = ParagraphStyle("cb", parent=cell, fontName="Helvetica-Bold")
    head = ParagraphStyle("h", parent=cell_b, textColor=colors.white)

    def p(text: str, st: ParagraphStyle = cell) -> Paragraph:
        return Paragraph(str(text).replace("&", "&amp;").replace("<", "&lt;"), st)

    story = [
        Paragraph(judul, title),
        Paragraph(f"Kabupaten Tanah Laut, Provinsi Kalimantan Selatan &middot; "
                  f"Tahun {tahun} &middot; {BULAN[m_start - 1]} - {BULAN[m_end - 1]}", note),
        Spacer(1, 6),
    ]

    width = landscape(A4)[0] - 24 * mm
    first = True
    for m, d in slots:
        label = f"{BULAN[m - 1]} {tahun}"
        if not first:
            story.append(PageBreak())
        first = False
        story.append(Paragraph(label, month))
        if d is None or d.get("error"):
            story.append(Paragraph("Tidak ada data untuk bulan ini.", note))
            continue

        groups = d.get("columnGroups") or [[c] for c in d["columns"]]
        hrows = header_matrix(groups)
        body: list[list] = []
        for hr in hrows:
            body.append([p(txt, head) for txt, _, _ in hr])
        style = [
            ("BACKGROUND", (0, 0), (-1, len(hrows) - 1), colors.HexColor("#1f3a5f")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#999999")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("ALIGN", (1, len(hrows)), (-1, -1), "RIGHT"),
            ("ROWBACKGROUNDS", (0, len(hrows)), (-1, -1),
             [colors.white, colors.HexColor("#f2f5f9")]),
        ]
        # Spans dari matriks header.
        for level, hr in enumerate(hrows):
            c = 0
            for _, cs, rs in hr:
                if cs > 1 or rs > 1:
                    style.append(("SPAN", (c, level), (c + cs - 1, level + rs - 1)))
                c += cs
        for row in d["rows"]:
            is_total = not str(row[0]).isdigit()
            body.append([p(v, cell_b if is_total else cell) for v in row])
            if is_total:
                style.append(("BACKGROUND", (0, len(body) - 1), (-1, len(body) - 1),
                              colors.HexColor("#e3e9f2")))

        ncols = len(d["columns"])
        kec_w = 32 * mm
        col_w = [15 * mm, kec_w] + [(width - 15 * mm - kec_w) / (ncols - 2)] * (ncols - 2)
        t = Table(body, colWidths=col_w, repeatRows=len(hrows))
        t.setStyle(TableStyle(style))
        story.append(t)

    fname = f"{report}_{slug}_Rekap_{tahun}_{m_start:02d}-{m_end:02d}.pdf"
    out = os.path.join(OUT_DIR, fname)
    doc = SimpleDocTemplate(out, pagesize=landscape(A4), leftMargin=12 * mm,
                            rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
                            title=f"{report} - Rekap {tahun}")
    doc.build(story)
    return out


def _parse(spec: str) -> list[int]:
    nums: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            nums.extend(range(int(a), int(b) + 1))
        elif part:
            nums.append(int(part))
    return nums


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tahun", type=int, default=2026)
    ap.add_argument("--months", default="1-4")
    args = ap.parse_args()
    ms = _parse(args.months)
    os.makedirs(OUT_DIR, exist_ok=True)
    for report, slug, judul in REPORTS:
        print(build_report(report, slug, judul, args.tahun, min(ms), max(ms)))


if __name__ == "__main__":
    main()
