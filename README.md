# Siga2Api

Penampil data laporan **SIGA** (BKKBN / Kementerian Kependudukan dan Pembangunan Keluarga)
untuk **Kabupaten Tanah Laut, Provinsi Kalimantan Selatan**.

Web statis (Vite + React + Tailwind v4 + shadcn/ui) yang membaca snapshot JSON hasil panen
laporan dari API SIGA. Tidak ada token, tidak ada backend, tidak ada data perorangan.

Snapshot statis berisi angka **tingkat kabupaten** (baris = kecamatan). Untuk melihat rincian
**per desa**, aplikasi meminta laporan satu kecamatan langsung ke gateway SIGA saat halaman
dibuka — lihat [Rincian per desa](#rincian-per-desa-kecamatan--desa).

---

## Apa yang ditampilkan

Empat modul, masing-masing dengan katalog tabelnya sendiri:

| Modul | Isi | Contoh tabel |
|---|---|---|
| **YAN KB** | Tempat pelayanan KB, pelayanan peserta KB, alokon | Tabel 1 (faskes per jenis), Tabel 3 (KB baru per metode) |
| **DALLAP** | Data potensi wilayah, PKB/PLKB, PPKBD, BKB/BKR/BKL/UPPKA/PIK-R, Kampung KB | Tabel 1 (cakupan wilayah), Tabel 8A (BKB) |
| **Keluarga Berisiko Stunting** | Rekap KRS per wilayah, tabulasi verval | Tabel 4 (rekap per wilayah), Tabel 1 (tabulasi verval) |
| **ELSIMIL** | Catin, ibu hamil, pascapersalinan, baduta, MBG | Catin Tabel 1, Bumil Tabel 1 |

**Yang sengaja tidak diambil**: laporan by-name (`KRS Tabel3`/`Tabel5`,
`Bumil-Individu`, `Pascasalin-Individu`) karena memuat NIK, nama, dan alamat warga.
Lihat `scripts/build_snapshot.py` → `PII_REPORTS`.

---

## Menjalankan

```bash
bun install
bun run dev          # http://localhost:5173
```

Build produksi:

```bash
bun run build        # -> dist/
bun run preview
```

Di `bun run dev` ada tombol **refresh** kecil di kaki sidebar (sebelah tulisan sumber/snapshot).
Klik → panel memilih mode: **"Bulan ini saja · cepat"** atau **"Panen penuh"** (bulan lalu
bila ≤7 hari sejak ganti bulan + seluruh laporan tahunan). `POST /api/snapshot` di
`vite.config.ts` menjalankan `scripts/refresh.sh`; selama panen berjalan muncul panel progres
(lama berjalan + 10 baris log terakhir), lalu halaman dimuat ulang otomatis bila exit code 0.
Kalau gagal (mis. `python` tidak ada di PATH atau bash yang terpilih adalah WSL), panel
menampilkan **exit code + ekor log** dan tombol "Coba lagi" — dulu tombol ini diam lalu
reload, sehingga kegagalan tidak terlihat. Bash dicari di `SIGA_BASH` →
`C:\Program Files\Git\bin\bash.exe` → `/bin/bash`; set `SIGA_BASH` bila bash Anda di lokasi
lain. Di build produksi tombolnya tetap tampil, tetapi membuka panel **info** berisi tanggal
snapshot terakhir dan perintah penyegaran (`refresh.sh` → `bun run build` → deploy), karena
situs statis tidak punya proses Python untuk memanen.

---

## Deploy (Firebase Hosting)

Situs statis, jadi deploy = unggah `dist/`:

```bash
bun run build
npx -y firebase-tools@latest deploy --only hosting
```

| Item | Nilai |
|---|---|
| Project | `siga-tanah-laut` (`.firebaserc`) |
| URL | https://siga-tanah-laut.web.app |
| Direktori | `dist` (`firebase.json`) |

`firebase.json` sengaja **tanpa `rewrites`**: navigasi memakai hash (`#/yankb/…`), jadi
semua rute ditangani klien; permintaan `/data/…json` yang tidak ada harus tetap 404, bukan
dibalas `index.html`. Header cache: `index.html`, `/`, `sw.js`, `manifest.webmanifest`
→ `no-cache` (supaya deploy baru langsung terpakai); `/assets/**` → immutable 1 tahun
(nama ber-hash); `/data/**` → `max-age=300` (service worker memakai
stale-while-revalidate).

Tombol refresh snapshot di produksi hanya menampilkan cara menyegarkan (tanggal snapshot +
perintah `refresh.sh`, build, deploy) — tidak memanggil backend apa pun, karena situs statis
tidak punya proses Python. Di `bun run dev` tombol yang sama menjalankan panen sungguhan.

---

## Periode (bulan / tahun)

Setiap tabel punya **deret periode** yang bisa dipilih di UI:

- Laporan **bulanan** (`reportCategory` mengandung `Bulanan`) → chip per bulan: `Jan 2026`, `Feb 2026`, …
- Laporan **kumulatif** (`Komulatif`/`Kumulatif`) → juga chip per bulan, berlabel "Periode kumulatif"
- Laporan **tahunan** / verval → chip per tahun: `2025`, `2026`

Chip yang tidak punya data tetap ditampilkan tapi diredupkan, dengan tooltip
"belum ada data", supaya terlihat jelas periode mana yang kosong. Kalau **semua**
periode kosong, muncul peringatan kuning di atas tabel.

### Penyegaran otomatis bulanan

`scripts/refresh.sh` memanen ulang snapshot, lalu menyusun ulang `index.json`. Ada dua mode:

```bash
./scripts/refresh.sh --fast        # HANYA bulan berjalan (±¼ waktu)
./scripts/refresh.sh               # penuh: bulan ini + bulan lalu (bila ≤7 hari
                                   # sejak ganti bulan) + seluruh laporan tahunan
./scripts/refresh.sh --max 5       # uji cepat, hanya 5 job per tahap
```

Kenapa bulan lalu hanya diambil di awal bulan: data SIGA masih bisa disusulkan setelah bulan
berganti, tetapi peluangnya mengecil setelah seminggu. Batasnya bisa diubah lewat
`SIGA_FORCE_PREV_DAYS` (default `7`); setelah itu hanya bulan berjalan yang di-`--force`.
`index.json` digabung **per periode**, jadi periode lama tidak hilang (terlihat di log:
`merge index: 1948 periode lama dipertahankan`).

**Laporan yang templatnya tidak ada tidak diambil ulang.** `KNOWN_EMPTY` di
`scripts/build_snapshot.py` memuat 13 tabel `Dallap-RekapBulanan` (`Tabel1A`, `Tabel2*`,
`Tabel3*`, `Tabel4*`) dan 8 tabel `YanKB-Tahunan` `Tabel12/13*` yang server-nya selalu
membalas body 0 byte. Periode itu ditulis sekali sebagai `no-data`; untuk mencoba ulang
(setelah pemilik SIGA memperbaiki templatnya) jalankan dengan `--retry-known-empty`.

**Retry lebih pendek.** `fetch()` memakai 3 percobaan dengan timeout 30 s (dulu 4 × 45 s),
supaya satu laporan yang macet tidak menahan panen bermenit-menit.

**Token tidak diperlukan.** Endpoint laporan SIGA saat ini membalas tanpa header
`Authorization` (temuan `reverse-engineering.md` §13.1), jadi cron tidak menyimpan secret
apa pun. Kalau nanti autentikasi ditegakkan, cukup `export TOKEN=<jwt>` sebelum
menjalankan skrip — script tetap mengirim header itu bila ada.

Pasang jadwal (awal bulan, 03:15):

```cron
# Linux/macOS — crontab -e
15 3 1 * *  cd /path/ke/Siga2Api && ./scripts/refresh.sh >> _re/logs/cron.log 2>&1
```

```powershell
# Windows — Task Scheduler, aksi "Start a program":
#   Program:   bash
#   Arguments: scripts/refresh.sh
#   Start in:  C:\path\ke\Siga2Api
```

Yang perlu diingat:

- Cron hanya memperbarui **berkas di disk**. Kalau situs disajikan dari `dist/`, jalankan
  `bun run build` lalu deploy; kalau dari repo, commit `public/data/` hasil panen.
- Laporan yang memang tidak pernah terisi (mis. YAN KB `Tabel12`/`Tabel13*` tingkat
  provinsi, DALLAP `Tabel18–20` bulanan) tetap ditandai `error`/`empty` — script mencatat
  `ERR` di log dan **tidak** menghapus periode lain.
- Modul **Verval KRS** tidak ikut: ia selalu live, tidak memakai snapshot.

### Rincian per desa (kecamatan → desa)

Di bawah pemilih periode ada **Rincian wilayah**: pilih kecamatan, lalu (opsional) desa.

```
RINCIAN WILAYAH   [ Semua kecamatan (snapshot) ▾ ]  [ Semua desa di kecamatan ini ▾ ]
```

- **Semua kecamatan** (default) → snapshot statis, baris = kecamatan, tanpa jaringan.
- **Satu kecamatan** → aplikasi memanggil `viewReport` live dengan `kecamatanId`, dan
  laporan SIGA berubah menjadi **baris desa** (10–20 desa per kecamatan).
- **Satu desa** → baris disaring di klien ke desa itu.

Kenapa desa disaring di klien, bukan dikirim ke server: `kelurahanId` **diabaikan** oleh
`report-siga-dallap-ocp`, `report-siga-yankb-ocp`, dan `report-siga-elsimil-ocp` (body
respons byte-identik dengan/tanpa parameter). Hanya `report-siga-krs-ocp` dan
`pk23-portal-gw/report` (KRS Tabel4) yang menghormatinya — tetapi karena hasil satu
kecamatan sudah memuat semua desa, satu jalur penyaringan dipakai untuk semua modul.

Catatan:

- **YAN KB tidak punya dimensi desa.** Barisnya daftar faskes, bukan wilayah; dropdown
  desa dinonaktifkan dan diberi keterangan. `kecamatanId` tetap menyaring faskes.
  Ini terverifikasi live (kec. Takisung, Nov 2026): 34 tabel tahunan tidak mencetak
  kolom `DESA`/`KELURAHAN`, dan tabel bulanan yang judul kolomnya `KELURAHAN` justru
  mengisinya dengan **nama faskes** ("Polindes Takisung", "PMB SITI NGATMINAH") — 0 dari
  210 sel bernilai nama desa. Pemetaan faskes→desa memang ada di SIGA
  (`getListFaskesByKabupaten`), tetapi endpoint itu menolak tanpa token, jadi penyaringan
  nama tidak bisa dibuat akurat dan sengaja tidak dipaksakan.
- **Sebagian laporan DALLAP tetap berbaris di atas desa.** Diuji seluruh 73 laporan
  tahunan DALLAP (kec. Takisung, Nov 2026): 51 mengembalikan baris desa; 10 tidak punya
  kolom desa sama sekali (mis. `Tabel20A`–`20F`, `Tabel21B`/`21C`, `Tabel22`), dan
  `Tabel20` (baris kabupaten), `Tabel21` (baris kecamatan), serta `Tabel22D` (template
  sumber mengembalikan halaman terfragmentasi) tidak berbaris desa. Untuk laporan seperti
  itu, memilih desa menampilkan banner **"Laporan ini tidak dirinci per desa"** —
  bukan tabel kosong tanpa penjelasan.
- Pilihan wilayah **direset** saat laporan diganti, karena tiap kecamatan punya daftar desa
  sendiri dan tidak semua modul dirinci per desa.
- Data live butuh koneksi internet. Kalau gagal, muncul banner kuning dan tabel snapshot
  tidak ditampilkan (bukan angka campuran) supaya tidak salah tafsir. Permintaan diulang
  sekali (gateway SIGA kadang memutus koneksi atau membalas body kosong), dan hasilnya
  di-cache per laporan+periode+kecamatan — berpindah desa tidak memanggil server lagi.
- Daftar 11 kecamatan / 135 desa ada di `public/data/wilayah.json`, di-vendor dari
  `location-service` (`getListKecamatanByIdKabupaten` + `getListKelurahanByIdKecamatan`).
  Daftar ini statis; kode wilayah tidak berubah antar bulan.
- Baris rekap (`JUMLAH TOTAL`) dibuang saat satu desa dipilih, karena nilainya mencakup
  seluruh kecamatan.
- "Unduh CSV" mengikuti tabel yang sedang tampil, jadi CSV ikut tersaring per desa.

## Verval KRS (live)

Modul **Verval KRS** di sidebar tidak memakai snapshot: datanya diambil langsung dari
`getMonitoringKrs` saat dibuka.

```
GET https://siga-api-gateway.bkkbn.go.id/modul-stunting-sigabaru/siga/stunting/getMonitoringKrs
    ?tahun=2026&periode=2&idProvinsi=22&idKabupaten=322[&idKecamatan=…]
```

- Pilih **tahun** (2023–2026), **semester** (1/2), lalu kecamatan dan desa seperti laporan lain.
- Baris mengikuti wilayah terdalam: kabupaten → 11 kecamatan; +kecamatan → 10–20 desa.
- **Semester wajib.** Tanpa `periode` server membalas 200 tetapi menjumlahkan semester 1 + 2,
  sehingga cakupan bisa 200% dan `kelurahanVerval` melebihi target. UI selalu mengirimnya.
- Angka dikirim sebagai string berpemisah ribuan (`"1,198"`); dinormalisasi sebelum dirender.
- Hanya **agregat** (keluarga, PUS, baduta, balita, cakupan). Tidak ada NIK/nama/KK — endpoint
  mentah `getDataStatusVerval` sengaja tidak dipakai karena memuat data pribadi.

### Kenapa laporan KRS di snapshot kosong

Laporan KRS di `public/data/krs/` berasal dari mesin laporan lama (JasperReports di
`pk23-portal-gw` / `report-siga-krs-ocp`). Basis data itu hanya terisi sampai **semester II
2023/2024**; tahun 2025–2026 kosong sementara labelnya tetap tercetak
`PERIODE : SEMESTER II 2023`.

Diukur dengan menghitung sel non-nol (kab. Tanah Laut):

| Laporan | 2023 | 2024 | 2026 |
|---|---|---|---|
| `Verval-Tabulasi` Tabel1 | 59 | 117 | **0** |
| `Verval-Tabulasi` Tabel2 | 39 | — | **0** |
| `Verval-Tabulasi` Tabel6 | 72 | — | **0** |
| `STUNTING2025` Tabel4 | — | — | **0** |

Angka verval 2026 yang sebenarnya ada di endpoint `getMonitoringKrs` (mis. Takisung 166
keluarga terverval, semester 2). Jadi kekosongan itu **bukan** bug filter maupun bug scraper:
laporan tersebut memang membaca dataset lama yang tidak lagi diisi. Karena itu modul
**Verval KRS** membaca sumber yang benar, bukan menambal snapshot.

### Memanen beberapa periode

```bash
# Semua bulan Jan–Okt 2026 + tahunan 2026
python scripts/build_snapshot.py --years 2026 --months 1-10

# Beberapa tahun + hanya Desember
python scripts/build_snapshot.py --years 2024,2025,2026 --months 12

# Hanya laporan tahunan (lebih cepat)
python scripts/build_snapshot.py --skip-monthly

# Hanya laporan bulanan
python scripts/build_snapshot.py --skip-annual --months 1-10
```

Struktur file mengikuti periode:

```
public/data/yankb/YanKB-Tahunan-Kec__Tabel1__2026.json
public/data/yankb/YanKB-Bulanan-Kec__Tabel3__2026-10.json
public/data/dallap/Dallap-Bulanan__Tabel1__2026-10.json
```

`index.json` mengelompokkan periode per tabel. `periodType` bernilai
`annual` / `monthly` / `cumulative`; laporan kumulatif tetap memakai satu file per bulan
akhir, jadi chip-nya juga bulanan:

```jsonc
{
  "module": "yankb",
  "reportName": "Tabel3",
  "periodType": "monthly",
  "periods": [
    { "key": "2026-10", "label": "Okt 2026", "file": "yankb/…__2026-10.json",
      "empty": true, "rowCount": 0 },
    { "key": "2026-09", "label": "Sep 2026", "file": "…", "empty": false, "rowCount": 12 }
  ]
}
```

### Catatan ketersediaan data

Hasil panen nyata untuk Kab. Tanah Laut (Okt 2026): laporan bulanan **berisi data**
setelah filter diperbaiki (lihat catatan di bawah); tahunan berisi data, dengan
kepercayaan periode yang berbeda per modul — lihat tabel tunggal
**"Kapan angka boleh dipercaya"** di bawah.

> **Koreksi (Okt 2026).** Catatan lama "YAN KB & DALLAP bulanan kosong" dan "ELSIMIL
> bulanan identik antar bulan" adalah **artefak bug scraper**, bukan perilaku server.
> Scraper mengirim `"periode": "YYYY-MM"`, yang diabaikan server (jawaban: tabel kosong
> 11 `<td>`). Filter yang benar adalah `"tahun": "YYYY"` + `"bulan": <int>`. Dengan
> filter itu: YAN KB bulanan Tabel1 → 365 `<td>`, DALLAP Tabel3B → 272 `<td>`, dan
> ELSIMIL berbeda antar bulan.

---

## Membangun ulang snapshot data

Snapshot disimpan di `public/data/` dan ikut ter-commit supaya web bisa jalan tanpa token.
Untuk menyegarkan data:

```bash
# 1. Ambil token dari sesi login SIGA Anda sendiri (browser, localStorage.token)
export TOKEN='<jwt>'

# 2. Panen semua laporan (paralel, ~8 worker)
python scripts/build_snapshot.py --out public/data --workers 8

# Opsi lain
python scripts/build_snapshot.py --only yankb          # satu modul saja
python scripts/build_snapshot.py --years 2025          # tahun lain
python scripts/build_snapshot.py --months 9            # periode bulanan lain
python scripts/build_snapshot.py --force               # abaikan cache
```

Default: `--prov 22 --kab 322 --years 2026 --months 1-10` (Tanah Laut, 2026, Jan–Okt).

Script ini **resumable**: file yang sudah ada di `public/data/` tidak diambil ulang,
kecuali `--force` atau file itu terbukti basi (mis. dibuat dengan filter lama). Aturan
lengkapnya ada di `AGENTS.md` §10. `index.json` digabung **per periode**
(`periods[].file`), jadi panen sebagian seperti `--months 10` atau `--skip-annual`
tidak menghapus periode lain dari laporan yang sama. Entri lama yang berkasnya sudah
tidak ada di disk dibuang, supaya index tidak menunjuk berkas hilang.

#### Scrapling (transport + login opsional)

`scripts/scrape_siga.py` membungkus mesin panen yang sama dengan **Scrapling**
(`curl_cffi`/impersonate Chrome), plus login HTTP atau browser stealth. Kredensial
hanya lewat environment, tidak pernah ditulis ke file:

```bash
# sekali: venv + scrapling (termasuk extra AI/MCP)
python -m venv .venv-sigascrape
.venv-sigascrape/Scripts/python -m pip install "scrapling[ai]>=0.5.3"

# panen; tanpa login pun jalan, dengan login:
SIGA_USER='<username>' SIGA_PASS='<password>' \
  .venv-sigascrape/Scripts/python scripts/scrape_siga.py \
  --years 2026 --months 1-12 --workers 3 --out public/data

# cek koneksi saja
.venv-sigascrape/Scripts/python scripts/scrape_siga.py --preflight-only
```

`scripts/refresh.sh` otomatis memakai `.venv-sigascrape` + `scrape_siga.py` bila
tersedia (jatuh ke `build_snapshot.py` bila tidak). `--browser` memakai login lewat
StealthySession bila WAF memblokir HTTP. Server MCP Scrapling:
`.venv-sigascrape/Scripts/scrapling-mcp.exe` (stdio).

---

## Struktur

```
public/data/
  index.json                 # katalog + metadata semua laporan
  wilayah.json               # 11 kecamatan + 135 desa (referensi location-service)
  yankb/<kategori>__<tabel>__<periode>.json
  dallap/…
  krs/…
  elsimil/…

public/
  manifest.webmanifest       # PWA: nama, ikon, warna tema
  sw.js                      # service worker (app shell, data, aset)
  icons/                     # ikon 192/512 + maskable (dibuat scripts/make_icons.mjs)

scripts/
  build_snapshot.py          # panen + parse laporan -> JSON
  fetch_verval.py            # ambil data verval (mode masked by default)
  make_icons.mjs             # generate ikon PNG tanpa dependency

src/
  App.tsx                    # shell: header sticky, sidebar (Sheet di mobile), area konten
  components/
    Sidebar.tsx              # navigasi modul + pencarian laporan
    ReportView.tsx           # header laporan + unduh CSV/Excel + banner peringatan
    PeriodPicker.tsx         # chip periode (ToggleGroup)
    WilayahPicker.tsx        # dropdown kecamatan + desa (Select)
    VervalView.tsx           # modul Verval KRS (live, agregat)
    DataTable.tsx            # tabel: header bertingkat, sort, filter, sembunyikan kolom kosong
    Dashboard.tsx            # ringkasan modul: KPI, cakupan modul, laporan teratas
    ThemeToggle.tsx          # pilih tema terang/gelap/ikuti sistem
    ui/                      # primitives shadcn/ui (button, card, table, alert, …)
  lib/route.ts               # parse/build hash deep-link (tanpa router)
  lib/export.ts              # unduh CSV + Excel (.xlsx OOXML)
  lib/modules.ts             # ikon & metadata modul bersama
  lib/data.ts                # loader + label helper
  lib/jasper.ts              # parser HTML JasperReports (port dari build_snapshot.py)
  lib/live.ts                # pengambilan laporan live per kecamatan
  lib/verval.ts              # agregat Verval KRS (getMonitoringKrs)
  lib/sleep.ts               # jeda retry permintaan SIGA
  lib/wilayah.ts             # loader wilayah.json + daftar modul ber-rincian desa
  lib/utils.ts               # cn() untuk merge class
```

### Konvensi UI (shadcn/ui)

- Primitives ada di `src/components/ui/` (gaya `new-york`). Tambah komponen lewat
  `bunx --bun shadcn@latest add <nama>`, jangan menulis tombol/kartu manual lagi.
  `npx shadcn@latest add` juga sah; `bunx` dipilih agar konsisten dengan repo yang
  memakai `bun.lock` dan tidak memunculkan lockfile kedua.
- Token warna & radius di `src/index.css` (`:root` + `@theme inline`). Prinsipnya:
  netral slate untuk permukaan/teks, **satu** aksen biru (`--primary`) untuk aksi dan
  status terpilih, amber hanya untuk peringatan, hijau hanya untuk "ada data". Tidak
  ada gradient — semua permukaan solid agar tabel angka tetap terbaca. `--accent` di
  shadcn berarti permukaan hover, **bukan** warna merek; `--warning-surface` dan
  `--destructive-surface` dipakai `Alert`/`Badge` agar warnanya tidak dari opasitas.
- Alias `@/` → `src/` (lihat `components.json` + `vite.config.ts`).
- **Jebakan:** jangan membungkus `ToggleGroupItem` dengan `TooltipTrigger asChild`.
  Radix menimpa `data-state` item (`on` → `closed`) sehingga gaya terpilih hilang
  diam-diam. Pakai atribut `title` native untuk chip periode.
- Fokus keyboard memakai `outline` (aturan top-level di `index.css`), bukan utility
  `ring-*`: di build Tailwind v4 ini `--tw-ring-shadow` terkomposisi transparan.
- Sidebar dirender dua kali (aside desktop + Sheet mobile); setiap instance wajib
  diberi `idPrefix` berbeda agar `id` DOM tidak kembar. Modul memakai pola akordeon
  satu-terbuka: 300 laporan sekaligus tidak terbaca.
- Memilih modul menampilkan `Dashboard` modul itu; memilih laporan baru mengisi
  `ReportView`. Breadcrumb di `ReportView` mengembalikan ke dashboard.
- **Semua state tampilan ada di URL** (`src/lib/route.ts`). `App.tsx` membaca
  `location.hash`, jadi periode, kecamatan, dan desa bisa di-deep-link dan tombol
  Back/Forward berfungsi. Pindah halaman memakai `pushState`; mengubah periode atau
  wilayah memakai `replaceState` agar riwayat tidak dipenuhi klik chip.
- Mode gelap memakai token `.dark` di `index.css` (bukan hanya media query) karena
  varian Tailwind-nya `@custom-variant dark (&:is(.dark *))`. `index.html` menerapkan
  class itu sebelum React hidup supaya tidak ada kedipan putih.
- Mencetak: elemen non-konten diberi class `.no-print`; aturan `@media print` di
  `index.css` membuka scroller tabel agar semua baris ikut tercetak (bukan hanya
  yang terlihat di layar) dan memaksa skema terang.

### Format satu file laporan

```jsonc
{
  "title": "TABEL 1",
  "subtitle": "JUMLAH TEMPAT PELAYANAN KB BERDASARKAN JENIS",
  "period": "TAHUN: 2026",
  "wilayah": { "prov": "KALIMANTAN SELATAN", "kab": "TANAH LAUT" },
  "columns": ["KODE", "KECAMATAN", "JUMLAH FASKES", "RS UMUM"],
  "colNumbers": ["1", "", "2", "3=4+12+13"],
  "columnGroups": [
    ["KODE"],
    ["KECAMATAN"],
    ["JENIS TEMPAT PELAYANAN KB", "JUMLAH FASKES"],
    ["JENIS TEMPAT PELAYANAN KB", "JENIS FASKES", "RS UMUM"]
  ],
  "rows": [["01", "TAKISUNG", "14", "3"]],
  "empty": false,
  "module": "yankb",
  "reportName": "Tabel1",
  "reportCategory": "YanKB-Tahunan-Kec",
  "description": "TABEL 1 - JUMLAH TEMPAT PELAYANAN KB BERDASARKAN JENIS",
  "periodKey": "2026",
  "periodLabel": "2026",
  "fetchedAt": "2026-10-18T02:10:00",
  "printedPeriod": "TAHUN: 2026",
  "printedYear": 2026,
  "periodStatus": "match"
}
```

`printedPeriod` / `printedYear` adalah teks periode yang **dicetak di dalam dokumen**;
`periodStatus` (`"match"` / `"mismatch"` / `"unknown"`) membandingkannya dengan periode
yang diminta. `unknown` berarti tidak ada label yang bisa diurai (mis. `TAHUN : null`);
file lama tanpa field ini dibaca sebagai `unknown`.

`columnGroups` sejajar indeks dengan `columns` dan menyimpan **path header asli** dari
induk ke daun (mis. `["CARA PENYULUHAN", "VIRTUAL"]`). `columns` tetap datar untuk
kompatibilitas: isinya daun, dan bila daun itu duplikat **dan punya induk** diberi
prefiks induk langsungnya (mis. dua kolom `POSKESDES/ POLINDES` →
`"JENIS JARINGAN / JEJARING / POSKESDES/ POLINDES"`). `columnGroups` dibangun dari
rentang sel **asli** (`colspan`/`rowspan`), bukan dari grid hasil ekspansi — grid hanya
menaruh teks di kolom pertama sel ber-`colspan`, sehingga anak kolom kedua dan seterusnya
kehilangan nama induknya. File lama tanpa field ini dirender dengan header satu baris
biasa.

`colNumbers` (opsional) adalah baris penomoran kolom dokumen (`3=4+12+13`) bila templat
mencetaknya; nilainya `null` kalau tidak ada.

### Label periode basi di dokumen sumber (PENTING)

Beberapa templat SIGA mencetak label periode **hardcoded** yang tidak mengikuti parameter
yang diminta. Ini ditemukan nyata dan tidak boleh disalahartikan sebagai data salah:

- **KRS tabulasi** (`report-siga-krs-ocp`, kategori `Verval-Tabulasi`, Tabel1/2/6) selalu
  mencetak `PERIODE : SEMESTER II 2023`, apa pun `tahun` yang diminta.
- **Data tetap mengikuti `tahun` yang diminta**: `tahun=2023` memang mengembalikan angka
  sungguhan (Tabel1 berisi 42 sel non-zero), sedangkan tahun lain (2015–2027)
  mengembalikan body **nol semua dengan label 2023 itu**. Jadi file tersimpan 2026 adalah
  **data 2026 yang memang kosong, dengan label basi** — BUKAN data 2023. Angkanya benar
  per tahun; yang basi hanya labelnya.
- **Laporan bulanan** (semua modul) memakai `tahun` + `bulan` (int). Mengirim
  `periode: "YYYY-MM"` membuat server menjawab tabel kosong — itulah sebabnya snapshot
  lama tampak kosong/identik antar bulan.
- **YAN KB dan ELSIMIL tahunan** menghormati tahun dengan benar. **DALLAP tahunan**
  mencetak tahun yang benar tapi angkanya statis antar tahun.

Karena itu tabel mismatch **sengaja tidak dikeluarkan dari snapshot**: angka tetap valid
untuk periode yang diminta, dan tabel yang diisi hanya untuk tahun yang dicetak justru
harus tetap terlihat. Sinyalnya adalah peringatan, bukan penghapusan — UI menampilkan
banner kuning di atas tabel plus penanda di chip periode (lihat
`src/components/ReportView.tsx` dan `PeriodPicker.tsx`).

### Kapan angka boleh dipercaya

| Modul / jenis | `tahun`/`bulan` dihormati? | Catatan |
|---|---|---|
| YAN KB tahunan | ✅ ya | label dan angka sesuai permintaan |
| ELSIMIL tahunan | ✅ ya | — |
| DALLAP tahunan | ⚠️ label saja | tahun tercetak benar, angka statis antar tahun |
| KRS tabulasi (Verval-Tabulasi) | ⚠️ hanya 2023 | hanya tahun 2023 yang terisi; tahun lain nol dengan label 2023 |
| YAN KB bulanan | ✅ ya | `BULAN : OKT - 2026` tercetak sesuai permintaan |
| DALLAP bulanan | ✅ ya | `BULAN : OKT - 2026` tercetak sesuai permintaan |
| ELSIMIL bulanan | ✅ ya | body berbeda antar bulan setelah filter `tahun`+`bulan` |
| ELSIMIL kumulatif | ✅ ya | `Catin-Komulatif` pakai `bulan`; `Bumil-`/`Pascasalin-`/`Baduta-Kumulatif` pakai `bulanAwal`+`bulanAkhir` — salah filter hanya memotong tahun, tabelnya tidak kosong |

Parser (`parse_report`) mengekspansi `colspan`/`rowspan` JasperReports menjadi grid 2D,
menyimpan hierarki header aslinya di `columnGroups`, menggabungkan header multi-tingkat
jadi nama kolom, dan membuang baris penomoran kolom (`(1) (2) (3)` / `3=4+12+13`).
`DataTable` merender `columnGroups` jadi header bertingkat (rowspan/colspan) persis
dokumen aslinya; penggabungan sel dilakukan saat render, bukan di parser. Metadata
periode kini juga menangani baris multi-sel dan baris label/nilai terpisah — mis.
`["PERIODE", ": SEMESTER II 2023"]` — yang sebelumnya dilewati sehingga label basi tak
terdeteksi; `is_index_row` kini juga menerima `/` dan `%` agar baris penomoran seperti
`6 = 5/4*100` tidak bocor jadi baris data pertama. Mode `--index-only` membaca
`periodStatus` dari tiap file, default `unknown`.

---

## Catatan keamanan

Repo ini berisi **agregat**, bukan data pribadi. Endpoint SIGA yang dipakai untuk panen
memang terbuka tanpa autentikasi (lihat `reverse-engineering.md` §13) — itu temuan yang
dilaporkan, bukan izin untuk menarik data per orang. Jangan tambahkan laporan by-name ke
snapshot.

Token tidak pernah disimpan di repo. `_re/` dan `data/` sudah gitignored.

**Rincian per kecamatan memakai panggilan live tanpa token.** Aplikasi memanggil
`viewReport` langsung dari browser saat kecamatan dipilih; ini hanya bekerja karena
gateway SIGA membalas tanpa memeriksa `Authorization` (temuan §13.1 di
`reverse-engineering.md`). Konsekuensinya, kalau pemilik sistem menegakkan autentikasi,
fitur ini akan berhenti dengan banner galat — bukan diam-diam menampilkan angka salah.
Aplikasi tetap tidak mengirim, menyimpan, atau meminta token apa pun.

### Deep link

Semua tampilan punya URL sendiri, jadi bisa dikirim lewat WhatsApp/email dan dibuka
langsung pada laporan yang sama.

| URL | Tampilan |
|-----|----------|
| `#/` | dashboard YAN KB |
| `#/dallap` | dashboard DALLAP |
| `#/yankb/tabel38c` | laporan Tabel38C, periode default |
| `#/yankb/tabel38c/2026-03` | laporan Tabel38C periode Maret 2026 |
| `#/yankb/tabel38c/2026-03?kec=6157&desa=55467` | + rincian Kec. Takisung / Desa Banua Lawas |
| `#/verval?tahun=2025&semester=1&kec=6157` | Verval KRS semester I 2025 per kecamatan |

URL yang tidak dikenal tidak pernah menghasilkan layar kosong: modul asing jatuh ke
dashboard default, laporan yang tidak ada di katalog jatuh ke dashboard modulnya, dan
periode yang tidak tersedia diganti periode awal laporan itu.

### PWA & offline

`public/sw.js` memakai tiga strategi: navigasi network-first (fallback app shell),
`/data/*` stale-while-revalidate, dan aset ber-hash cache-first. Snapshot 7,9 MB
sengaja **tidak** di-precache — 1851 berkas akan menggantung instalasi di jaringan
lambat; berkas data masuk cache saat benar-benar dibuka. Service worker hanya
didaftarkan pada build produksi (`import.meta.env.PROD`), karena saat `vite dev`
cache SW akan menyajikan bundel basi.

### Ekspor

Tombol **CSV** dan **Excel** mengunduh tabel yang sedang tampil (termasuk hasil
saringan wilayah). Excel memakai format `.xlsx` asli (OOXML dalam arsip ZIP STORE yang
dibangun sendiri di `src/lib/export.ts`, tanpa dependency). Header bertingkat ikut
tergabung sesuai `columnGroups`, judul/metadata digabung selebar tabel, sel memakai
border tipis + zebra, angka rata kanan dengan format ribuan, baris header dibekukan,
lebar kolom menyesuaikan isi, dan tabel data punya autofilter.

Laporan dengan bagian lanjutan (mis. DALLAP-RekapBulanan `Tabel1`/`1A`/`1B`/`1C`)
menampilkan tombol **Excel gabungan**: satu workbook berisi semua bagian untuk periode
yang dipilih (satu sheet per bagian; sub-tabel bertingkat seperti `Tabel1B` dipecah
jadi beberapa sheet dengan kolom rapat). Tombol **PDF** membuka dialog cetak browser
(Simpan sebagai PDF) memakai stylesheet cetak yang sudah ada (`@media print`).
