/**
 * Unduhan tabel: CSV dan Excel (`.xlsx` asli — OOXML dalam arsip ZIP).
 *
 * `.xlsx` dibangun sendiri tanpa dependency: beberapa part XML + arsip ZIP
 * metode STORE (tanpa kompresi) yang ditulis langsung ke `Uint8Array`.
 * Dengan begitu Excel/LibreOffice membuka berkas tanpa peringatan format
 * (SpreadsheetML `.xls` lama memicu peringatan ekstensi), dan fitur tabel
 * rapi (header bertingkat, freeze, autofilter, zebra, border) didukung penuh.
 */

import type { ReportData } from '@/lib/data'

const NUMERIC = /^-?[\d.,]+$/

/**
 * `"1.234,5"` → `1234.5`; `null` bila bukan angka.
 * Titik tunggal hanya dianggap pemisah ribuan bila berpola ribuan
 * (`1.234`, `12.345.678`); selain itu (`0.5`, `12.34`) dianggap desimal.
 */
function toNumber(v: string): number | null {
  const raw = v.replace(/\s/g, '')
  if (!NUMERIC.test(raw)) return null
  if (/^0\d/.test(raw)) return null // kode berawalan nol jangan jadi angka
  let s = raw
  if (s.includes(',') && s.includes('.')) {
    s = s.replace(/\./g, '').replace(',', '.')
  } else if (s.includes(',')) {
    s = s.replace(',', '.')
  } else if (s.includes('.')) {
    s = /^-?\d{1,3}(\.\d{3})+$/.test(s) ? s.replace(/\./g, '') : s
  }
  const n = Number(s)
  return Number.isFinite(n) ? n : null
}

/** Karakter kontrol ilegal di XML 1.0 dibuang, bukan di-escape. */
function xmlText(v: string): string {
  return v
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

/** Nama berkas mengikuti pola CSV yang sudah dipakai repo. */
function fileStem(data: ReportData, suffix: string): string {
  const base = `${data.module}-${data.reportName}-${data.periodKey}${suffix}`
  return (
    base
      .toLowerCase()
      .replace(/[^a-z0-9-]+/g, '-')
      .replace(/-+/g, '-')
      .replace(/^-|-$/g, '') || 'laporan'
  )
}

export function csvFilename(data: ReportData, suffix = ''): string {
  return `${fileStem(data, suffix)}.csv`
}

export function excelFilename(data: ReportData, suffix = ''): string {
  return `${fileStem(data, suffix)}.xlsx`
}

function triggerDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

/**
 * Unduh tabel yang SEDANG tampil. `data` dioper dari view supaya CSV ikut
 * berisi hasil saringan (kecamatan/desa), bukan snapshot kabupaten.
 */
export function downloadCsv(data: ReportData, suffix = '') {
  const esc = (v: string) => `"${(v ?? '').replace(/"/g, '""')}"`
  const lines = [
    data.columns.map(esc).join(','),
    ...data.rows.map((row) => row.map(esc).join(',')),
  ]
  triggerDownload(
    new Blob(['\ufeff' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' }),
    csvFilename(data, suffix),
  )
}

// ------------------------------------------------------------------ Excel

type HeaderCell = { label: string; span: number; down: number; col: number }

/**
 * Header bertingkat, sama persis dengan render `DataTable.buildHeaderGroups`:
 * untuk kolom dengan path sepanjang L, baris L-1 memuat daun dengan
 * `down = depth - L + 1` (merge vertikal), sel bertetangga digabung bila
 * label dan `down` sama. Kolom yang dicakup merge vertikal dilewati di baris
 * bawahnya; posisi sel ditulis eksplisit lewat referensi `A1` sehingga tidak
 * bergeser.
 */
function buildHeaderRows(data: ReportData): HeaderCell[][] {
  const n = data.columns.length
  if (n === 0) return []
  const groups = data.columnGroups
  const paths = Array.from({ length: n }, (_, i) => {
    const p = groups?.[i]
    return p && p.length ? p : [data.columns[i] || `Kolom ${i + 1}`]
  })
  const depth = Math.max(1, ...paths.map((p) => p.length))
  const rows: HeaderCell[][] = []
  for (let level = 0; level < depth; level++) {
    const cells: HeaderCell[] = []
    for (let col = 0; col < n; col++) {
      const path = paths[col]
      if (level > path.length - 1) continue
      const isLeaf = level === path.length - 1
      const label = path[level] ?? data.columns[col] ?? `Kolom ${col + 1}`
      const down = isLeaf ? depth - path.length + 1 : 1
      const prev = cells[cells.length - 1]
      if (prev && prev.label === label && prev.down === down && prev.col + prev.span === col) {
        prev.span += 1
      } else {
        cells.push({ label, span: 1, down, col })
      }
    }
    rows.push(cells)
  }
  return rows
}

/** Lebar kolom dalam point (satuan `width` OOXML), dari isi & header. */
function columnWidths(data: ReportData): number[] {
  const n = data.columns.length
  return Array.from({ length: n }, (_, i) => {
    let chars = Math.min(Math.max((data.columns[i] ?? '').length, 4), 24)
    const group = data.columnGroups?.[i]
    if (group) {
      for (const g of group) chars = Math.max(chars, Math.min(g.length, 24))
    }
    let longestValue = 0
    for (const row of data.rows) {
      longestValue = Math.max(longestValue, (row[i] ?? '').length)
    }
    chars = Math.max(chars, Math.min(longestValue, 32))
    return Math.min(200, Math.max(48, chars * 5.3 + 10))
  })
}

function colLetter(index: number): string {
  let s = ''
  for (let n = index + 1; n > 0; n = Math.floor((n - 1) / 26)) {
    s = String.fromCharCode(65 + ((n - 1) % 26)) + s
  }
  return s
}

function inlineCell(ref: string, style: number, text: string): string {
  const t = xmlText(text ?? '')
  if (!t) return `<c r="${ref}" s="${style}"/>`
  return `<c r="${ref}" s="${style}" t="inlineStr"><is><t xml:space="preserve">${t}</t></is></c>`
}

function dataCellXml(ref: string, raw: string, alt: boolean): string {
  const v = raw ?? ''
  if (v.trim() === '' || v.includes('\uFFFD')) return `<c r="${ref}" s="${alt ? 8 : 6}"/>`
  const n = toNumber(v)
  if (n !== null) return `<c r="${ref}" s="${alt ? 9 : 7}"><v>${n}</v></c>`
  return inlineCell(ref, alt ? 8 : 6, v)
}

const HEADER_WORDS =
  /^(KODE|URAIAN|NO\.?|JUMLAH|TOTAL|PEMERINTAH|SWASTA|JKN|PUS|LK|PR|JENIS|KELOMPOK|TAHUN|BULAN|KEGIATAN)\b/i

function looksLikeHeaderRow(row: string[]): boolean {
  const cells = row.map((c) => c.trim()).filter(Boolean)
  if (cells.length < 2) return false
  const textCells = cells.filter((c) => !/^-?[\d.,]+$/.test(c))
  return textCells.length >= 2 && textCells.filter((c) => HEADER_WORDS.test(c)).length >= 2
}

/**
 * Pisahkan laporan multi-bagian dalam satu halaman (mis. DALLAP Tabel1B/1C
 * yang menumpuk beberapa sub-tabel dengan header berulang) menjadi tabel
 * terpisah. Baris judul bagian ("B. PESERTA KB AKTIF") jadi subtitle sheet;
 * baris header di tengah data jadi nama kolom bagian itu; kolom layout yang
 * kosong di bagian tersebut dibuang agar tabel rapat.
 */
function expandSections(data: ReportData): ReportData[] {
  if (data.rows.length === 0) return [data]
  const splitIdx: number[] = []
  data.rows.forEach((row, i) => {
    if (looksLikeHeaderRow(row)) splitIdx.push(i)
  })
  if (splitIdx.length === 0) return [data]

  type Seg = { rows: string[][]; header: string[] | null; label: string | null }
  const segs: Seg[] = []
  let cur: Seg = { rows: [], header: null, label: null }
  let pendingLabel: string | null = null
  const flush = () => {
    if (cur.rows.length > 0 || cur.header) segs.push(cur)
    cur = { rows: [], header: null, label: null }
  }
  data.rows.forEach((row, i) => {
    if (splitIdx.includes(i)) {
      flush()
      cur = { rows: [], header: row, label: pendingLabel }
      pendingLabel = null
      return
    }
    const filled = row.map((c) => c.trim()).filter(Boolean)
    if (filled.length === 1 && !/^-?[\d.,]+$/.test(filled[0]) && /[A-Za-z]{3,}/.test(filled[0])) {
      flush()
      pendingLabel = filled[0]
      return
    }
    cur.rows.push(row)
  })
  flush()

  const out: ReportData[] = []
  for (const seg of segs) {
    if (seg.rows.length === 0 && !seg.header) continue
    const rows = seg.rows
    const n = data.columns.length
    const used: number[] = []
    for (let i = 0; i < n; i++) {
      if (rows.some((r) => (r[i] ?? '').trim() !== '')) used.push(i)
      else if (seg.header && (seg.header[i] ?? '').trim() !== '' && rows.length === 0) used.push(i)
    }
    if (used.length === 0) continue
    const labels = used.map((i) => {
      const fromHeader = seg.header?.[i]?.trim()
      return fromHeader || data.columns[i] || `Kolom ${i + 1}`
    })
    out.push({
      ...data,
      subtitle: [data.subtitle, seg.label].filter(Boolean).join(' · ') || null,
      columns: labels,
      columnGroups: labels.map((l) => [l]),
      colNumbers: null,
      rows: rows.map((r) => used.map((i) => r[i] ?? '')),
      empty: rows.length === 0,
    })
  }
  return out.length > 0 ? out : [data]
}

function sheetName(data: ReportData): string {
  const raw = `${data.reportName} ${data.periodKey}`.replace(/[[\]:*?/\\]/g, ' ').trim()
  return raw.slice(0, 31) || 'Laporan'
}

/** Style index di `STYLES_XML`. */
const STYLE = {
  title: 1,
  subtitle: 2,
  metaBold: 3,
  meta: 4,
  header: 5,
  text: 6,
  number: 7,
  textAlt: 8,
  numberAlt: 9,
} as const

function sheetXml(data: ReportData): string {
  const n = data.columns.length
  const lastCol = colLetter(Math.max(n - 1, 0))
  const widths = columnWidths(data)
  const header = buildHeaderRows(data)
  const outRows: string[] = []
  const merges: string[] = []
  let r = 0

  // Judul & metadata: tiap baris digabung selebar tabel.
  const meta: { text: string; style: number; height: number }[] = []
  const title = data.title || data.description || data.reportName
  if (title) meta.push({ text: title, style: STYLE.title, height: 24 })
  if (data.subtitle) meta.push({ text: data.subtitle, style: STYLE.subtitle, height: 18 })
  const period = data.period || data.periodLabel
  if (period) meta.push({ text: period, style: STYLE.metaBold, height: 17 })
  const wilayah = Object.entries(data.wilayah ?? {})
    .filter(([, v]) => /[A-Za-z]{3,}/.test(v) && !/^[^A-Za-z0-9]/.test(v.trim()))
    .map(([k, v]) => `${k.charAt(0).toUpperCase()}${k.slice(1)}: ${v}`)
    .join(' · ')
  if (wilayah) meta.push({ text: wilayah, style: STYLE.meta, height: 17 })
  if (data.empty) meta.push({ text: 'Tidak ada data pada periode ini', style: STYLE.meta, height: 17 })

  for (const line of meta) {
    r++
    outRows.push(
      `<row r="${r}" ht="${line.height}" customHeight="1">${inlineCell(`A${r}`, line.style, line.text)}</row>`,
    )
    if (n > 1) merges.push(`A${r}:${lastCol}${r}`)
  }
  if (meta.length > 0) {
    r++
    outRows.push(`<row r="${r}" ht="6" customHeight="1"/>`)
  }

  const headerStart = r + 1
  for (const cells of header) {
    r++
    const parts: string[] = []
    let height = 20
    for (const c of cells) {
      const ref = `${colLetter(c.col)}${r}`
      const spanWidth = widths.slice(c.col, c.col + c.span).reduce((a, b) => a + b, 0)
      const charsPerLine = Math.max(6, Math.floor((spanWidth - 8) / 5.3))
      const lines = Math.max(1, Math.ceil((c.label.length || 1) / charsPerLine))
      height = Math.max(height, Math.min(96, lines * 13 + 7))
      parts.push(inlineCell(ref, STYLE.header, c.label))
      if (c.span > 1 || c.down > 1) {
        merges.push(`${ref}:${colLetter(c.col + c.span - 1)}${r + c.down - 1}`)
      }
    }
    outRows.push(`<row r="${r}" ht="${height}" customHeight="1">${parts.join('')}</row>`)
  }
  const headerEnd = r

  data.rows.forEach((row, ri) => {
    r++
    const alt = ri % 2 === 1
    const parts: string[] = []
    for (let ci = 0; ci < n; ci++) {
      parts.push(dataCellXml(`${colLetter(ci)}${r}`, row[ci] ?? '', alt))
    }
    outRows.push(`<row r="${r}">${parts.join('')}</row>`)
  })
  const lastRow = Math.max(r, 1)

  const cols = widths
    .map((w, i) => `<col min="${i + 1}" max="${i + 1}" width="${w.toFixed(1)}" customWidth="1"/>`)
    .join('')
  const freeze = headerEnd
  const pane = freeze > 0
    ? `<pane ySplit="${freeze}" topLeftCell="A${freeze + 1}" activePane="bottomLeft" state="frozen"/>` +
      `<selection pane="bottomLeft" activeCell="A${freeze + 1}" sqref="A${freeze + 1}"/>`
    : ''
  const autoFilter = data.rows.length > 0 && n > 0
    ? `<autoFilter ref="A${headerStart}:${lastCol}${lastRow}"/>`
    : ''
  const mergeXml = merges.length > 0
    ? `<mergeCells count="${merges.length}">${merges.map((m) => `<mergeCell ref="${m}"/>`).join('')}</mergeCells>`
    : ''

  return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <dimension ref="A1:${lastCol}${lastRow}"/>
  <sheetViews>
    <sheetView workbookViewId="0">${pane}</sheetView>
  </sheetViews>
  <sheetFormatPr defaultRowHeight="15"/>
  <cols>${cols}</cols>
  <sheetData>${outRows.join('')}</sheetData>
  ${autoFilter}
  ${mergeXml}
</worksheet>`
}

const STYLES_XML = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <numFmts count="1">
    <numFmt numFmtId="164" formatCode="#,##0.##"/>
  </numFmts>
  <fonts count="4">
    <font><sz val="11"/><color rgb="FF0F172A"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF0F172A"/><name val="Calibri"/></font>
    <font><b/><sz val="14"/><color rgb="FF0F172A"/><name val="Calibri"/></font>
    <font><i/><sz val="10"/><color rgb="FF475569"/><name val="Calibri"/></font>
  </fonts>
  <fills count="4">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFE2E8F0"/><bgColor indexed="64"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFF8FAFC"/><bgColor indexed="64"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border>
      <left style="thin"><color rgb="FFD6DBE3"/></left>
      <right style="thin"><color rgb="FFD6DBE3"/></right>
      <top style="thin"><color rgb="FFD6DBE3"/></top>
      <bottom style="thin"><color rgb="FFD6DBE3"/></bottom>
      <diagonal/>
    </border>
  </borders>
  <cellStyleXfs count="1">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>
  </cellStyleXfs>
  <cellXfs count="10">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1">
      <alignment horizontal="left" vertical="center"/>
    </xf>
    <xf numFmtId="0" fontId="3" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1">
      <alignment horizontal="left" vertical="center"/>
    </xf>
    <xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1">
      <alignment horizontal="left" vertical="center"/>
    </xf>
    <xf numFmtId="0" fontId="3" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1">
      <alignment horizontal="left" vertical="center"/>
    </xf>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="center" vertical="center" wrapText="1"/>
    </xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1">
      <alignment horizontal="left" vertical="top"/>
    </xf>
    <xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="right" vertical="top"/>
    </xf>
    <xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="left" vertical="top"/>
    </xf>
    <xf numFmtId="164" fontId="0" fillId="3" borderId="1" xfId="0" applyNumberFormat="1" applyFill="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="right" vertical="top"/>
    </xf>
  </cellXfs>
  <cellStyles count="1">
    <cellStyle name="Normal" xfId="0" builtinId="0"/>
  </cellStyles>
</styleSheet>`

const ROOT_RELS_XML = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>`

const encoder = new TextEncoder()

function crc32(buf: Uint8Array): number {
  let c = 0xffffffff
  for (let i = 0; i < buf.length; i++) {
    c ^= buf[i]
    for (let k = 0; k < 8; k++) c = (c >>> 1) ^ (0xedb88320 & -(c & 1))
  }
  return (c ^ 0xffffffff) >>> 0
}

/** Arsip ZIP sederhana (metode STORE) — cukup untuk paket OOXML. */
function buildZip(files: { name: string; data: Uint8Array }[]): Uint8Array {
  const chunks: Uint8Array[] = []
  const central: Uint8Array[] = []
  let offset = 0
  const DOS_DATE = 0x21 // 1980-01-01, deterministik
  for (const f of files) {
    const name = encoder.encode(f.name)
    const crc = crc32(f.data)

    const local = new Uint8Array(30 + name.length)
    const lv = new DataView(local.buffer)
    lv.setUint32(0, 0x04034b50, true)
    lv.setUint16(4, 20, true)
    lv.setUint16(6, 0x0800, true) // nama UTF-8
    lv.setUint16(8, 0, true) // STORE
    lv.setUint16(10, 0, true)
    lv.setUint16(12, DOS_DATE, true)
    lv.setUint32(14, crc, true)
    lv.setUint32(18, f.data.length, true)
    lv.setUint32(22, f.data.length, true)
    lv.setUint16(26, name.length, true)
    lv.setUint16(28, 0, true)
    local.set(name, 30)
    chunks.push(local, f.data)

    const cd = new Uint8Array(46 + name.length)
    const cv = new DataView(cd.buffer)
    cv.setUint32(0, 0x02014b50, true)
    cv.setUint16(4, 20, true) // dibuat oleh
    cv.setUint16(6, 20, true) // versi minimum
    cv.setUint16(8, 0x0800, true)
    cv.setUint16(10, 0, true)
    cv.setUint16(12, 0, true)
    cv.setUint16(14, DOS_DATE, true)
    cv.setUint32(16, crc, true)
    cv.setUint32(20, f.data.length, true)
    cv.setUint32(24, f.data.length, true)
    cv.setUint16(28, name.length, true)
    cv.setUint16(30, 0, true)
    cv.setUint16(32, 0, true)
    cv.setUint16(34, 0, true)
    cv.setUint16(36, 0, true)
    cv.setUint32(38, 0, true)
    cv.setUint32(42, offset, true)
    cd.set(name, 46)
    central.push(cd)
    offset += local.length + f.data.length
  }

  const centralSize = central.reduce((sum, c) => sum + c.length, 0)
  const end = new Uint8Array(22)
  const ev = new DataView(end.buffer)
  ev.setUint32(0, 0x06054b50, true)
  ev.setUint16(8, files.length, true)
  ev.setUint16(10, files.length, true)
  ev.setUint32(12, centralSize, true)
  ev.setUint32(16, offset, true)

  const all = [...chunks, ...central, end]
  const total = all.reduce((sum, c) => sum + c.length, 0)
  const result = new Uint8Array(total)
  let pos = 0
  for (const c of all) {
    result.set(c, pos)
    pos += c.length
  }
  return result
}

/** Bangun berkas `.xlsx` lengkap sebagai byte (diekspor untuk pengujian). */
export function buildXlsx(data: ReportData): Uint8Array {
  const parts = expandSections(data)
  if (parts.length === 1) {
    return buildWorkbookBytes([{ name: sheetName(data), data }])
  }
  const specs = parts.map((d, i) => ({
    name: `${data.reportName} ${i + 1}`.replace(/[[\]:*?/\\]/g, ' ').slice(0, 31),
    data: d,
  }))
  return buildWorkbookBytes(specs)
}

function buildWorkbookBytes(specs: { name: string; data: ReportData }[]): Uint8Array {
  const usedNames = new Set<string>()
  const sheets = specs.map((spec, i) => {
    const base = (spec.name || `Sheet${i + 1}`).replace(/[[\]:*?/\\]/g, ' ').trim() || `Sheet${i + 1}`
    let name = base.slice(0, 31)
    let n = 2
    while (usedNames.has(name.toLowerCase())) {
      const suffix = ` (${n++})`
      name = base.slice(0, 31 - suffix.length) + suffix
    }
    usedNames.add(name.toLowerCase())
    return { name, xml: sheetXml(spec.data) }
  })
  if (sheets.length === 0) {
    sheets.push({ name: 'Laporan', xml: sheetXml(specs[0]?.data ?? ({} as ReportData)) })
  }

  const workbook = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
${sheets.map((s, i) => `    <sheet name="${xmlText(s.name)}" sheetId="${i + 1}" r:id="rId${i + 1}"/>`).join('\n')}
  </sheets>
</workbook>`

  const workbookRels = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
${sheets.map((_, i) => `  <Relationship Id="rId${i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet${i + 1}.xml"/>`).join('\n')}
  <Relationship Id="rId${sheets.length + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>`

  const contentTypes = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
${sheets.map((_, i) => `  <Override PartName="/xl/worksheets/sheet${i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`).join('\n')}
</Types>`

  const files: { name: string; data: Uint8Array }[] = [
    { name: '[Content_Types].xml', data: encoder.encode(contentTypes) },
    { name: '_rels/.rels', data: encoder.encode(ROOT_RELS_XML) },
    { name: 'xl/workbook.xml', data: encoder.encode(workbook) },
    { name: 'xl/_rels/workbook.xml.rels', data: encoder.encode(workbookRels) },
    { name: 'xl/styles.xml', data: encoder.encode(STYLES_XML) },
    ...sheets.map((s, i) => ({
      name: `xl/worksheets/sheet${i + 1}.xml`,
      data: encoder.encode(s.xml),
    })),
  ]
  return buildZip(files)
}

/** Bangun satu workbook `.xlsx` dari beberapa laporan/bagian (test seam). */
export function buildSeriesXlsx(datas: ReportData[]): Uint8Array {
  const specs: { name: string; data: ReportData }[] = []
  for (const d of datas) {
    const parts = expandSections(d)
    if (parts.length === 1) specs.push({ name: d.reportName, data: parts[0] })
    else parts.forEach((part, i) => specs.push({ name: `${d.reportName} ${i + 1}`, data: part }))
  }
  return buildWorkbookBytes(specs)
}

/** Unduh beberapa laporan sebagai SATU workbook (satu sheet per bagian). */
export function downloadSeriesExcel(datas: ReportData[], suffix = '') {
  if (datas.length === 0) return
  const bytes = buildSeriesXlsx(datas)
  const buf = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer
  triggerDownload(
    new Blob([buf], {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    }),
    `${fileStem(datas[0], `${suffix}-gabungan`)}.xlsx`,
  )
}

export function downloadExcel(data: ReportData, suffix = '') {
  const bytes = buildXlsx(data)
  // Salin ke ArrayBuffer murni: Blob tidak menerima SharedArrayBuffer.
  const buf = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer
  triggerDownload(
    new Blob([buf], {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    }),
    excelFilename(data, suffix),
  )
}
