#!/usr/bin/env python3
"""Rekap Tabel 1C LANJUTAN (DALLAP-ReBapBulanan) per bulan -> PDF.

Sumber: public/data/dallap/Dallap-RekapBulanan__Tabel1C__<tahun>-<bulan>.json
Output: rekap_tabel1c/Tabel1C_Rekap_<tahun>_<bulan awal>-<bulan akhir>.pdf

Jalankan dari root repo:
    python rekap_tabel1c/generate.py                 # Jan-Apr 2026
    python rekap_tabel1c/generate.py --tahun 2026 --months 1-4
"""
import argparse
import json
import os
import re
import sys

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                               TableStyle)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "public", "data", "dallap")
OUT_DIR = os.path.join(ROOT, "docs")

BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli",
         "Agustus", "September", "Oktober", "November", "Desember"]

# Baris ber-kode "V. ..." adalah judul bagian, bukan angka.
SECTION_RE = re.compile(r"^[IVX]+\.\s")


def load(tahun: int, bulan: int) -> dict | None:
    path = os.path.join(DATA, f"Dallap-RekapBulanan__Tabel1C__{tahun}-{bulan:02d}.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def table_rows(slots: list[dict | None]) -> list[list[str]]:
    """Gabung baris semua bulan; kolom nilai = satu per bulan (kosong bila hilang)."""
    first = next(s for s in slots if s is not None)["rows"]
    out: list[list[str]] = []
    for i, row in enumerate(first):
        if row[0] == "KODE":  # header kolom tabel internal
            continue
        kode, uraian = row[0], row[1]
        if SECTION_RE.match(kode) or not uraian:
            out.append(["", uraian or kode, *[""] * len(slots)])
            continue
        vals = []
        for rep in slots:
            r = (rep or {}).get("rows", [])
            r = r[i] if i < len(r) else ["", "", ""]
            vals.append(r[2] if len(r) > 2 else "")
        out.append([kode, uraian, *vals])
    return out


def build(tahun: int, m_start: int, m_end: int) -> str:
    months = list(range(m_start, m_end + 1))
    slots: list[dict | None] = []
    labels: list[str] = []
    for m in months:
        rep = load(tahun, m)
        if rep is None or rep.get("error"):
            slots.append(None)
            labels.append(f"{BULAN[m - 1]} (tidak ada data)")
            continue
        slots.append(rep)
        labels.append(BULAN[m - 1])
    if all(s is None for s in slots):
        sys.exit("Tidak ada data untuk periode ini.")

    rows = table_rows(slots)
    head = ["KODE", "URAIAN", *labels]

    styles = getSampleStyleSheet()
    title = ParagraphStyle("t", parent=styles["Title"], fontSize=14, spaceAfter=2)
    sub = ParagraphStyle("s", parent=styles["Heading2"], fontSize=11,
                         alignment=1, spaceAfter=2)
    note = ParagraphStyle("n", parent=styles["Normal"], fontSize=8,
                          textColor=colors.HexColor("#555555"), alignment=1)
    cell = ParagraphStyle("c", parent=styles["Normal"], fontSize=7.2, leading=8.6)
    cell_b = ParagraphStyle("cb", parent=cell, fontName="Helvetica-Bold")
    sec = ParagraphStyle("sec", parent=cell_b, textColor=colors.HexColor("#1f3a5f"))

    def p(text: str, bold: bool = False, is_sec: bool = False) -> Paragraph:
        st = sec if is_sec else (cell_b if bold else cell)
        return Paragraph(str(text).replace("&", "&amp;").replace("<", "&lt;"), st)

    body = [[p(h, bold=True) for h in head]]
    for kode, uraian, *vals in rows:
        is_sec = not kode.isdigit() and not any(vals)
        body.append([p(kode, is_sec=is_sec), p(uraian, is_sec=is_sec),
                     *[p(v, is_sec=is_sec) for v in vals]])

    width = landscape(A4)[0] - 24 * mm
    col_w = [14 * mm, width - 14 * mm - 20 * mm * len(labels)] + [20 * mm] * len(labels)
    t = Table(body, colWidths=col_w, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3a5f")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#999999")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f5f9")]),
    ]))

    fname = f"Tabel1C_Rekap_{tahun}_{m_start:02d}-{m_end:02d}.pdf"
    out = os.path.join(OUT_DIR, fname)
    doc = SimpleDocTemplate(out, pagesize=landscape(A4), leftMargin=12 * mm,
                            rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
                            title=f"Tabel 1C Lanjutan - Rekap {tahun}")
    doc.build([
        Paragraph("TABEL 1C LANJUTAN", title),
        Paragraph("REKAPITULASI DATA HASIL PENGENDALIAN LAPANGAN TINGKAT PROVINSI", sub),
        Paragraph(f"Kabupaten Tanah Laut, Provinsi Kalimantan Selatan &middot; "
                  f"Tahun {tahun} &middot; {BULAN[m_start - 1]} - {BULAN[m_end - 1]}", note),
        Spacer(1, 6),
        t,
    ])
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
    out = build(args.tahun, min(ms), max(ms))
    print(out)


if __name__ == "__main__":
    main()
