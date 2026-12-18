import { useEffect, useMemo, useState } from 'react'
import { AlertTriangle, Download, FileSpreadsheet, Loader2, Printer, Radio } from 'lucide-react'

import type { ReportData } from '@/lib/data'
import { fetchVerval, VERVAL_COLUMNS, type VervalData } from '@/lib/verval'
import { loadWilayah } from '@/lib/wilayah'
import { downloadExcel } from '@/lib/export'
import { DataTable } from '@/components/DataTable'
import { WilayahPicker } from '@/components/WilayahPicker'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'

const TAHUN = [2026, 2025, 2024, 2023]

type Props = {
  /** Semua filter dikendalikan induk (URL) agar tampilan bisa di-deep-link. */
  tahun: number
  semester: 1 | 2
  kecamatanId: number | null
  desaId: number | null
  onChange: (
    next: { tahun: number; semester: 1 | 2; kec: number | null; desa: number | null },
    mode: 'push' | 'replace',
  ) => void
  onDownload: (data: ReportData, suffix: string) => void
}

/**
 * Verval KRS — agregat pendataan verval per wilayah, diambil live.
 *
 * Tidak memakai snapshot: `public/data/` hanya berisi laporan JasperReports, dan
 * laporan KRS di sana kosong untuk tahun berjalan (basis data lama hanya terisi
 * s.d. semester II 2023/2024). Angka verval terkini justru ada di endpoint
 * `getMonitoringKrs`.
 */
export function VervalView({
  tahun,
  semester,
  kecamatanId,
  desaId,
  onChange,
  onDownload,
}: Props) {
  const periode = semester
  const [data, setData] = useState<VervalData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [nama, setNama] = useState<{ kec: string; desa: string }>({ kec: '', desa: '' })

  useEffect(() => {
    let alive = true
    setLoading(true)
    setError(null)
    fetchVerval({ tahun, periode, kecamatanId })
      .then((d) => {
        if (alive) setData(d)
      })
      .catch((e: Error) => {
        if (!alive) return
        setData(null)
        setError(
          `${e.message} Data verval diambil langsung dari server SIGA, jadi butuh koneksi internet.`,
        )
      })
      .finally(() => {
        if (alive) setLoading(false)
      })
    return () => {
      alive = false
    }
  }, [tahun, periode, kecamatanId])

  useEffect(() => {
    let alive = true
    if (kecamatanId === null) {
      setNama({ kec: '', desa: '' })
      return
    }
    loadWilayah()
      .then((w) => {
        if (!alive) return
        const kec = w.kecamatan.find((k) => k.id === kecamatanId)
        const desa = kec?.desa.find((d) => d.id === desaId)
        setNama({ kec: kec?.nama ?? '', desa: desa?.nama ?? '' })
      })
      .catch(() => {
        if (alive) setNama({ kec: '', desa: '' })
      })
    return () => {
      alive = false
    }
  }, [kecamatanId, desaId])

  /** Bentuk tabel yang dipakai `DataTable` (sort/filter/sembunyikan kolom kosong). */
  const table = useMemo<ReportData | null>(() => {
    if (!data) return null
    const rows = nama.desa
      ? data.rows.filter((r) => r.namaDaerah.toUpperCase() === nama.desa.toUpperCase())
      : data.rows
    return {
      title: 'MONITORING VERVAL KRS',
      subtitle: `Semester ${periode} ${tahun}`,
      period: `SEMESTER ${periode === 1 ? 'I' : 'II'} ${tahun}`,
      wilayah: {},
      columns: VERVAL_COLUMNS.map((c) => c.label),
      // `columnGroups` adalah path penuh induk→daun (kontrak parser JasperReports);
      // kolom tanpa grup tetap butuh satu elemen agar header tidak hilang.
      columnGroups: VERVAL_COLUMNS.map((c) => [...c.group, c.label]),
      rows: rows.map((r) => VERVAL_COLUMNS.map((c) => r[c.field])),
      empty: rows.length === 0,
      module: 'verval',
      moduleLabel: 'Verval KRS',
      group: 'monitoring',
      reportName: 'Monitoring',
      reportCategory: 'Monitoring',
      description: 'Monitoring Verval KRS',
      periodType: 'cumulative',
      periodKey: `${tahun}-S${periode}`,
      periodLabel: `Semester ${periode} ${tahun}`,
      fetchedAt: data.fetchedAt,
      periodStatus: 'match',
    }
  }, [data, nama.desa, periode, tahun])

  const level = kecamatanId === null ? 'kecamatan' : 'desa/kelurahan'

  /** Akhiran nama berkas agar unduhan antar wilayah/semester tidak tertukar. */
  const suffix = `-verval-${tahun}-S${periode}${nama.kec ? `-${nama.kec.toLowerCase()}` : ''}${
    nama.desa ? `-${nama.desa.toLowerCase()}` : ''
  }`

  return (
    <section aria-labelledby="judul-verval" className="min-w-0">
      <header className="mb-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1 basis-full sm:basis-0">
            <p className="eyebrow">Live monitoring</p>
            <h2
              id="judul-verval"
              className="mt-1 text-lg leading-snug font-semibold sm:text-2xl"
            >
              Monitoring Verval KRS
            </h2>
            <p className="mt-1 max-w-2xl text-sm text-muted-foreground">
              Pendataan verval Keluarga Berisiko Stunting per wilayah di Kab. Tanah Laut. Angka
              agregat, bukan data per orang.
            </p>
            <div className="mt-2 flex flex-wrap items-center gap-1.5">
              <Badge variant="success">Live</Badge>
              <Badge variant="outline">Baris: {level}</Badge>
              <Badge variant="muted" className="tabular">
                Semester {periode} {tahun}
              </Badge>
            </div>
          </div>
          <div className="no-print flex shrink-0 items-center gap-2">
            <Button
              type="button"
              variant="outline"
              disabled={!table || table.empty}
              onClick={() => table && onDownload(table, suffix)}
            >
              <Download />
              CSV
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={!table || table.empty}
              onClick={() => table && downloadExcel(table, suffix)}
            >
              <FileSpreadsheet />
              Excel
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={!table || table.empty}
              onClick={() => window.print()}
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
          <div>
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <span className="eyebrow">Periode</span>
              <span className="text-xs text-muted-foreground">
                semester wajib — tanpa semester server menjumlahkan keduanya
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Select
                value={String(tahun)}
                onValueChange={(v) => onChange({ tahun: Number(v), semester, kec: kecamatanId, desa: desaId }, 'replace')}
                disabled={loading && !data}
              >
                <SelectTrigger className="w-[7.5rem]" aria-label="Pilih tahun">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {TAHUN.map((y) => (
                    <SelectItem key={y} value={String(y)}>
                      {y}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Select
                value={String(semester)}
                onValueChange={(v) =>
                  onChange(
                    { tahun, semester: Number(v) === 1 ? 1 : 2, kec: kecamatanId, desa: desaId },
                    'replace',
                  )
                }
                disabled={loading && !data}
              >
                <SelectTrigger className="w-[11rem]" aria-label="Pilih semester">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="1">Semester 1</SelectItem>
                  <SelectItem value="2">Semester 2</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>

          <WilayahPicker
            kecamatanId={kecamatanId}
            desaId={desaId}
            onKecamatanChange={(id) => onChange({ tahun, semester, kec: id, desa: null }, 'replace')}
            onDesaChange={(id) => onChange({ tahun, semester, kec: kecamatanId, desa: id }, 'replace')}
            desaAvailable
            disabled={loading && !data}
            className="border-t border-border pt-4"
          />
        </div>
      </div>

      {loading && (
        <div aria-busy="true" aria-label="Memuat data" className="flex flex-col gap-3">
          <div className="flex items-center gap-2 text-xs text-muted-foreground" role="status">
            <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
            Mengambil data verval dari SIGA…
          </div>
          <Skeleton className="h-10 w-full" />
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="h-8 w-full" />
          ))}
        </div>
      )}

      {error && (
        <Alert variant="warning" className="mb-4">
          <AlertTriangle />
          <AlertTitle>Gagal mengambil data verval</AlertTitle>
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      {!loading && table && !error && (
        <Alert className="mb-4">
          <Radio />
          <AlertTitle>Data live</AlertTitle>
          <AlertDescription>
            Diambil langsung dari SIGA saat halaman dibuka — bukan dari snapshot statis. Angka
            dapat berubah sewaktu-waktu; tahun 2023 dan 2024 berisi data, tahun berjalan mengikuti
            pendataan yang sudah masuk.
          </AlertDescription>
        </Alert>
      )}

      {!loading && table && !error && <DataTable data={table} />}

      {!loading && table && !table.empty && (
        <p className="mt-4 text-xs text-muted-foreground">
          Semester {periode} {tahun}
          {nama.kec ? ` · Kec. ${nama.kec}` : ''}
          {nama.desa ? ` · Desa ${nama.desa}` : ''} · sumber: SIGA BKKBN — data live diambil{' '}
          {new Date(data!.fetchedAt).toLocaleString('id-ID')}. Agregat per wilayah; tidak memuat
          identitas perorangan.
        </p>
      )}
    </section>
  )
}
