"""Regresi parser: batas header vs baris data.

Kasus nyata yang pernah rusak: laporan YAN KB per kecamatan (Tabel1) berisi
faskes dengan penanda `V`, jadi baris data hanya punya SATU sel numerik (kode
faskes). Parser lama menganggap semua baris data sebagai lanjutan header,
sehingga `columns` berisi nama faskes dan tabelnya kehilangan baris.

Jalankan: python scripts/test_parse_header.py
"""

import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "bs", os.path.join(HERE, "build_snapshot.py"))
bs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bs)

# 3 baris header (dengan colspan + rowspan seperti Jasper), baris penomoran
# kolom, dua baris data ber-penanda V, dan baris total.
HTML = """
<table>
<tr><td>TABEL 1</td></tr>
<tr><td>JUMLAH TEMPAT PELAYANAN KB</td></tr>
<tr><td>TAHUN: 2026</td></tr>
<tr><td>Kec : TAKISUNG</td></tr>
<tr>
  <td rowspan="3">KODE</td><td rowspan="3">NAMA FASKES</td>
  <td colspan="2">JENIS FASKES</td><td colspan="2">JENIS JARINGAN</td>
</tr>
<tr><td rowspan="2">RS UMUM</td><td rowspan="2">PUSKESMAS</td>
    <td colspan="2">JEJARING</td></tr>
<tr><td>PUSTU</td><td>POSKESDES/POLINDES</td></tr>
<tr><td>1</td><td>2</td><td>3</td><td>4</td><td>5</td><td>6</td></tr>
<tr><td>630100512</td><td>Polindes Benua Lawas</td><td></td><td></td><td></td><td>V</td></tr>
<tr><td>630100505</td><td>Polindes Tabanio</td><td></td><td>1</td><td></td><td>V</td></tr>
<tr><td>Jumlah Total</td><td></td><td>0</td><td>1</td><td>0</td><td>2</td></tr>
</table>
"""

d = bs.parse_report(HTML)
assert d["columns"] == ["KODE", "NAMA FASKES", "RS UMUM", "PUSKESMAS",
                        "PUSTU", "POSKESDES/POLINDES"], d["columns"]
assert len(d["rows"]) == 3, d["rows"]
assert d["rows"][0][:2] == ["630100512", "Polindes Benua Lawas"], d["rows"][0]
assert d["rows"][1][2:4] == ["", "1"], d["rows"][1]
assert d["columnGroups"][5] == ["JENIS JARINGAN", "JEJARING", "POSKESDES/POLINDES"], \
    d["columnGroups"][5]
assert d["empty"] is False
# Judul laporan ("JUMLAH TEMPAT PELAYANAN KB") juga cocok heuristik header; ia
# tidak boleh menghentikan pemindaian sebelum baris TAHUN/wilayah terbaca.
assert d["printedPeriod"] == "TAHUN: 2026", d["printedPeriod"]
assert d["wilayah"] == {"kec": "TAKISUNG"}, d["wilayah"]

# Laporan kosong wajib tetap membawa `columnGroups` supaya aturan cache
# `"columnGroups" not in cached` tidak menganggapnya basi di setiap panen.
for html, reason in (
    ("<html><body></body></html>", "empty-table"),
    ("<table><tr><td>HASIL PENCARIAN DATA TIDAK DITEMUKAN</td></tr></table>", "no-data"),
):
    e = bs.parse_report(html)
    assert e["empty"] is True and e["emptyReason"] == reason, e
    assert e["columnGroups"] == [], e

# "LEMBAR SAMBUNGAN" (DALLAP Tabel20D/21D/22D): tabel matriks dipecah antar
# halaman; jangan tampilkan sebagai tabel kosong biasa.
SAMBUNGAN = """
<table>
<tr><td>LEMBAR SAMBUNGAN REKAPITULASI DATA POTENSI WILAYAH (4)</td></tr>
<tr><td>Tahun</td><td>:</td><td>2026</td></tr>
<tr><td>1</td><td>2</td><td>84</td><td>85</td></tr>
<tr><td>22</td><td>1732</td><td>935</td><td>537</td></tr>
</table>
"""
s = bs.parse_report(SAMBUNGAN)
assert s["empty"] is True and s["emptyReason"] == "layout-tak-terbaca", s

print("OK parser: batas header, hierarki kolom, laporan kosong, lembar sambungan")