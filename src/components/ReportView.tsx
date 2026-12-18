import { useEffect, useMemo, useState } from 'react'
import { AlertTriangle, ChevronRight, Download, FileSpreadsheet, Loader2, Printer, Radio } from 'lucide-react'

import type { PeriodEntry, ReportData, ReportEntry } from '@/lib/data'
import { cleanDescription, isAllDataZero, loadReport, prettyGroup } from '@/lib/data'
import { fetchLiveReport, type LiveResult } from '@/lib/live'
import { DESA_AWARE_MODULES, loadWilayah } from '@/lib/wilayah'
import { downloadExcel, downloadSeriesExcel } from '@/lib/export'
import { DataTable } from '@/components/DataTable'
import { PeriodPicker } from '@/components/PeriodPicker'
import { WilayahPicker } from '@/components/WilayahPicker'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'

type Props = {
  entry: ReportEntry
  /** Periode & wilayah dikendalikan induk (URL) agar tampilan bisa di-deep-link. */
  period: PeriodEntry | null
  kecamatanId: number | null
  desaId: number | null
  onPeriodChange: (p: PeriodEntry) => void
  onWilayahChange: (kecamatanId: number | null, desaId: number | null) => void
  onDownload: (data: ReportData, suffix: string) => void
  /** Laporan lanjutan se-seri (Tabel1/1A/1B/1C) untuk ekspor gabungan. */
  series?: ReportEntry[]
  /** Kembali ke ringkasan modul (dashboard). */
  onBackToDashboard?: () => void
}

/** Nama kolom yang biasanya memuat nama desa/kelurahan. */
const DESA_HEADER = /(desa|kelurahan|kel\/desa)/i

/**
 * Saring baris ke satu desa.
 *
 * `kelurahanId` diabaikan server untuk DALLAP/YAN KB/ELSIMIL, jadi penyaringan
 * dilakukan di klien. Kolom desa dicari lewat NILAI sel, bukan judul kolom:
 * header JasperReports kadang tetap "KECAMATAN" walau barisnya sudah desa, dan
 * ELSIMIL Catin mencetak "KELURAHAN" berulang di beberapa kolom dengan nama
 * hanya di kolom pertama. Judul hanya dipakai sebagai preferensi bila ada
 * beberapa kolom yang cocok.
 */
function filterByDesa(data: ReportData, desaNama: string): ReportData {
  const target = desaNama.trim().toUpperCase()
  if (!target) return data

  const candidates = data.columns
    .map((label, i) => ({
      i,
      byHeader: DESA_HEADER.test(label.trim()) ? 1 : 0,
      byValue: data.rows.some((r) => (r[i] ?? '').trim().toUpperCase() === target) ? 1 : 0,
    }))
    .filter((c) => c.byValue === 1)
    .sort((a, b) => b.byHeader - a.byHeader)

  const col = candidates[0]?.i
  if (col === undefined) return { ...data, rows: [], empty: true }

  const rows = data.rows.filter((r) => (r[col] ?? '').trim().toUpperCase() === target)
  return { ...data, rows, empty: rows.length === 0 }
}

export function ReportView({
  entry,
  period,
  kecamatanId,
  desaId,
  onPeriodChange,
  onWilayahChange,
  onDownload,
  onBackToDashboard,
  series,
}: Props) {
  const [data, setData] = useState<ReportData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [seriesBusy, setSeriesBusy] = useState(false)

  const [live, setLive] = useState<LiveResult | null>(null)
  const [liveError, setLiveError] = useState<string | null>(null)
  const [liveLoading, setLiveLoading] = useState(false)
  const [wilayah, setWilayah] = useState<{
    kecNama: string
    desaNama: string
    /** Nama semua desa di kecamatan ini, untuk memeriksa apakah laporan berbaris desa. */
    desaNames: string[]
  } | null>(null)

  // Pilihan wilayah tidak berlaku lintas laporan: kecamatan berbeda punya
  // desa berbeda, dan tidak semua modul dirinci per desa.
  useEffect(() => {
    setLive(null)
    setLiveError(null)
    setWilayah(null)
  }, [entry])

  useEffect(() => {
    if (!period) {
      setData(null)
      setLoading(false)
      return
    }
    let alive = true
    setLoading(true)
    setError(null)
    setData(null)
    loadReport(period.file)
      .then((d) => {
        if (alive) setData(d)
      })
      .catch((e: Error) => {
        if (alive) setError(e.message)
      })
      .finally(() => {
        if (alive) setLoading(false)
      })
    return () => {
      alive = false
    }
  }, [period])

  // Data live hanya diminta saat kecamatan dipilih; tanpa pilihan itu snapshot
  // statis dipakai apa adanya (baris kecamatan).
  useEffect(() => {
    if (kecamatanId === null || !period) {
      setLive(null)
      setLiveError(null)
      setLiveLoading(false)
      return
    }
    const controller = new AbortController()
    setLiveLoading(true)
    setLiveError(null)
    fetchLiveReport(entry, period, kecamatanId, controller.signal)
      .then((r) => {
        if (!controller.signal.aborted) setLive(r)
      })
      .catch((e: Error) => {
        if (controller.signal.aborted) return
        setLiveError(
          e.name === 'AbortError'
            ? 'Permintaan dibatalkan.'
            : `${e.message} Data per kecamatan diambil langsung dari server SIGA, jadi butuh koneksi internet.`,
        )
        setLive(null)
      })
      .finally(() => {
        if (!controller.signal.aborted) setLiveLoading(false)
      })
    return () => controller.abort()
  }, [entry, period, kecamatanId])

  // Nama kecamatan/desa terpilih, dipakai untuk menyaring baris dan memberi
  // konteks pada judul tabel.
  useEffect(() => {
    if (kecamatanId === null) {
      setWilayah(null)
      return
    }
    let alive = true
    loadWilayah()
      .then((w) => {
        if (!alive) return
        const kec = w.kecamatan.find((k) => k.id === kecamatanId)
        const desa = kec?.desa.find((d) => d.id === desaId)
        setWilayah({
          kecNama: kec?.nama ?? '',
          desaNama: desa?.nama ?? '',
          desaNames: (kec?.desa ?? []).map((d) => d.nama.trim().toUpperCase()),
        })
      })
      .catch(() => {
        if (alive) setWilayah(null)
      })
    return () => {
      alive = false
    }
  }, [kecamatanId, desaId])

  /** Sumber baris aktif: data live bila kecamatan dipilih, selain itu snapshot. */
  const view = useMemo<ReportData | null>(() => {
    if (kecamatanId !== null) {
      if (!live) return null
      return wilayah?.desaNama ? filterByDesa(live, wilayah.desaNama) : live
    }
    return data
  }, [kecamatanId, live, data, wilayah])

  /**
   * Apakah laporan live ini benar-benar berbaris desa.
   *
   * Sebagian laporan (mis. DALLAP Tabel20/21/22D) tetap berbaris
   * kabupaten/kecamatan walau `kecamatanId` diisi, sehingga pilihan desa
   * menyaring habis semua baris. Tanpa pemeriksaan ini, tabel kosong itu
   * terbaca sebagai "desa ini tidak punya data".
   */
  const liveHasDesaRows = useMemo(() => {
    const names = wilayah?.desaNames ?? []
    return Boolean(
      live &&
        names.length > 0 &&
        live.rows.some((row) => row.some((cell) => names.includes(cell.trim().toUpperCase()))),
    )
  }, [live, wilayah])

  /** Akhiran nama berkas CSV agar unduhan tidak tertukar antar wilayah. */
  const downloadSuffix = wilayah
    ? `-${wilayah.kecNama.toLowerCase().replace(/[^a-z0-9]+/g, '-')}${
        wilayah.desaNama ? `-${wilayah.desaNama.toLowerCase().replace(/[^a-z0-9]+/g, '-')}` : ''
      }`
    : ''

  async function handleSeriesDownload() {
    if (!period || !series || series.length < 2) return
    setSeriesBusy(true)
    try {
      const parts: ReportData[] = []
      for (const e of series) {
        const p = e.periods.find((x) => x.key === period.key && !x.error)
        if (!p) continue
        parts.push(await loadReport(p.file))
      }
      if (parts.length > 0) downloadSeriesExcel(parts, downloadSuffix)
    } finally {
      setSeriesBusy(false)
    }
  }

  const periodSummary = useMemo(() => {
    const filled = entry.periods.filter((p) => !p.empty && !p.error)
    return { filled: filled.length, total: entry.periods.length }
  }, [entry.periods])

  return (
    <section aria-labelledby="judul-laporan" className="min-w-0">
      <nav aria-label="Lokasi" className="mb-3 flex flex-wrap items-center gap-1.5 text-xs">
        {onBackToDashboard ? (
          <button
            type="button"
            onClick={onBackToDashboard}
            className="cursor-pointer rounded-sm text-muted-foreground transition-colors hover:text-primary hover:underline"
          >
            {entry.moduleLabel}
          </button>
        ) : (
          <span className="text-muted-foreground">{entry.moduleLabel}</span>
        )}
        <ChevronRight className="size-3 text-muted-foreground/60" aria-hidden="true" />
        <span className="text-muted-foreground">{prettyGroup(entry.group)}</span>
        <ChevronRight className="size-3 text-muted-foreground/60" aria-hidden="true" />
        <span className="font-medium text-foreground">{entry.reportName}</span>
      </nav>

      <header className="mb-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1 basis-full sm:basis-0">
            <h2
              id="judul-laporan"
              className="text-lg leading-snug font-semibold text-balance sm:text-2xl"
            >
              {cleanDescription(entry.description)}
            </h2>
            <div className="mt-2 flex flex-wrap items-center gap-1.5">
              <Badge variant="muted" className="tabular">
                {entry.reportName}
              </Badge>
              <Badge variant="outline">{entry.reportCategory}</Badge>
              <Badge variant="outline">
                {entry.periodType === 'monthly'
                  ? 'Bulanan'
                  : entry.periodType === 'cumulative'
                    ? 'Kumulatif'
                    : 'Tahunan'}
              </Badge>
              <span className="tabular text-xs text-muted-foreground">
                {periodSummary.filled}/{periodSummary.total} periode berisi data
              </span>
            </div>
            {view?.wilayah && Object.keys(view.wilayah).length > 0 && (
              <p className="mt-2 text-sm text-muted-foreground">
                {Object.entries(view.wilayah)
                  .map(([k, v]) => `${k.charAt(0).toUpperCase()}${k.slice(1)}: ${v}`)
                  .join(' · ')}
              </p>
            )}
          </div>

          <div className="no-print flex shrink-0 items-center gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => view && onDownload(view, downloadSuffix)}
              disabled={!view || view.empty}
            >
              <Download />
              CSV
            </Button>
            <Button
              type="button"
              variant="outline"
              onClick={() => view && downloadExcel(view, downloadSuffix)}
              disabled={!view || view.empty}
            >
              <FileSpreadsheet />
              Excel
            </Button>
            {series && series.length > 1 && (
              <Button
                type="button"
                variant="outline"
                onClick={handleSeriesDownload}
                disabled={!period || seriesBusy || kecamatanId !== null}
                title={
                  kecamatanId !== null
                    ? 'Ekspor gabungan memakai snapshot kabupaten (pilih Semua kecamatan dulu)'
                    : `Gabungan: ${series.map((s) => s.reportName).join(', ')}`
                }
              >
                <FileSpreadsheet />
                {seriesBusy ? 'Menyiapkan…' : 'Excel gabungan'}
              </Button>
            )}
            <Button
              type="button"
              variant="outline"
              onClick={() => window.print()}
              disabled={!view || view.empty}
              title="Cetak atau simpan sebagai PDF"
            >
              <Printer />
              PDF
            </Button>
          </div>
        </div>
      </header>

      <div className="no-print mb-5 rounded-lg border border-border bg-card">
        <div className="flex flex-col gap-4 p-4">
          <PeriodPicker
            periods={entry.periods}
            activeKey={period?.key ?? null}
            periodType={entry.periodType}
            onSelect={onPeriodChange}
          />

          <WilayahPicker
            kecamatanId={kecamatanId}
            desaId={desaId}
            onKecamatanChange={(id) => onWilayahChange(id, null)}
            onDesaChange={(id) => onWilayahChange(kecamatanId, id)}
            desaAvailable={DESA_AWARE_MODULES[entry.module] === true}
            disabled={loading || !period}
            className="border-t border-border pt-4"
          />
        </div>
      </div>

      {periodSummary.total > 0 && periodSummary.filled === 0 && (
        <Alert variant="warning" className="mb-4">
          <AlertTriangle />
          <AlertTitle>Belum ada data pada semua periode yang tersedia</AlertTitle>
          <AlertDescription>
            SIGA tidak mengembalikan data untuk{' '}
            {entry.periodType === 'annual' ? 'tahun-tahun' : 'bulan-bulan'} yang tersedia. Laporan
            ini mungkin diisi pada tingkat wilayah lain (provinsi), atau memang belum ada
            pelaporan pada periode tersebut.
          </AlertDescription>
        </Alert>
      )}

      {view && view.periodStatus === 'mismatch' && (
        <Alert variant="warning" className="mb-4">
          <AlertTriangle />
          <AlertTitle>Periode laporan tidak cocok</AlertTitle>
          <AlertDescription>
            Laporan ini diminta untuk periode {view.periodLabel}
            {view.printedPeriod ? (
              <>, tetapi dokumen yang dikembalikan mencetak &quot;{view.printedPeriod}&quot;. </>
            ) : (
              ', tetapi dokumen yang dikembalikan mencetak periode lain. '
            )}
            Angka di bawah adalah data untuk periode yang diminta, namun label pada dokumen sumber
            tidak diperbarui.
            {(view.empty || isAllDataZero(view)) && (
              <>
                {' '}
                Tabel ini tidak memuat angka selain nol: templat sumber tampaknya hanya terisi untuk
                tahun yang dicetak, sehingga nilai nol di sini kemungkinan berarti &quot;belum ada
                data pada periode ini&quot;, bukan nol sesungguhnya.
              </>
            )}
          </AlertDescription>
        </Alert>
      )}

      {kecamatanId !== null && liveLoading && <TableSkeleton />}

      {liveError && (
        <Alert variant="warning" className="mb-4">
          <AlertTriangle />
          <AlertTitle>Gagal mengambil rincian per kecamatan</AlertTitle>
          <AlertDescription>{liveError}</AlertDescription>
        </Alert>
      )}

      {view && live && !liveError && (
        <Alert className="mb-4">
          <Radio />
          <AlertTitle>Data live per kecamatan</AlertTitle>
          <AlertDescription>
            Tabel ini diambil langsung dari server SIGA saat halaman dibuka
            {wilayah?.kecNama ? ` untuk Kec. ${wilayah.kecNama}` : ''}
            {wilayah?.desaNama ? `, desa ${wilayah.desaNama}` : ''} — bukan dari snapshot statis.
            Angka dapat berubah sewaktu-waktu.
          </AlertDescription>
        </Alert>
      )}

      {loading && kecamatanId === null && <TableSkeleton />}

      {error && (
        <Alert variant="destructive">
          <AlertTitle>Gagal memuat data</AlertTitle>
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      {!loading && view && view.error && (
        <Alert variant="warning" className="mb-4">
          <AlertTriangle />
          <AlertTitle>Laporan ini gagal diambil dari server SIGA</AlertTitle>
          <AlertDescription>
            <p>
              Coba periode lain, atau jalankan ulang{' '}
              <code className="rounded bg-card px-1 py-0.5 font-mono text-xs">
                build_snapshot.py --force
              </code>{' '}
              saat server stabil.
            </p>
            <p className="tabular text-xs opacity-80">{view.error}</p>
          </AlertDescription>
        </Alert>
      )}

      {/* Sebagian laporan (mis. DALLAP Tabel20/21/22D) tetap berbaris
          kabupaten/kecamatan walau `kecamatanId` diisi, sehingga pilihan desa
          menyaring habis semua baris. Itu bukan "tidak ada data" — beri tahu,
          jangan tampilkan tabel kosong tanpa penjelasan. */}
      {wilayah?.desaNama && live && !liveLoading && !liveHasDesaRows && live.rows.length > 0 && (
        <Alert variant="warning" className="mb-4">
          <AlertTriangle />
          <AlertTitle>Laporan ini tidak dirinci per desa</AlertTitle>
          <AlertDescription>
            Server SIGA mengembalikan baris tingkat wilayah di atas desa untuk laporan ini, jadi
            desa {wilayah.desaNama} tidak punya baris sendiri. Pilih{' '}
            <em>Semua desa di kecamatan ini</em> untuk melihat rincian Kec. {wilayah.kecNama}.
          </AlertDescription>
        </Alert>
      )}

      {!loading && view && <DataTable data={view} />}

      {!loading && view && !view.empty && (
        <p className="mt-4 text-xs text-muted-foreground">
          Periode {view.periodLabel} · sumber: SIGA BKKBN —{' '}
          {live ? 'data live diambil' : 'snapshot statis diambil'}{' '}
          {new Date(view.fetchedAt).toLocaleString('id-ID')}. Data bersifat agregat per wilayah;
          tidak memuat identitas perorangan.
        </p>
      )}
    </section>
  )
}

function TableSkeleton() {
  return (
    <div aria-busy="true" aria-label="Memuat data" className="flex flex-col gap-3">
      <div className="flex items-center gap-2 text-xs text-muted-foreground" role="status">
        <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
        Memuat tabel…
      </div>
      <Skeleton className="h-8 w-full max-w-xs" />
      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <Skeleton className="h-10 w-full rounded-none" />
        {Array.from({ length: 8 }).map((_, i) => (
          <div key={i} className="flex gap-4 border-b border-border/60 px-4 py-3 last:border-0">
            <Skeleton className="h-3 w-6" />
            <Skeleton className="h-3 flex-1" />
            <Skeleton className="h-3 w-16" />
            <Skeleton className="h-3 w-12" />
          </div>
        ))}
      </div>
    </div>
  )
}
