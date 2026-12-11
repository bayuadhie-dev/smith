/**
 * Rekonsiliasi Bank per bulan.
 *
 * Cara kerjanya mengikuti yang dikerjakan orang keuangan di meja: buka mutasi
 * satu rekening untuk SATU BULAN, bandingkan dengan rekening koran di tangan,
 * centang baris yang cocok. Rekening korannya diunggah satu berkas per bank
 * per bulan supaya masih bisa dibuka lagi waktu ditanya auditor.
 *
 * Layar lama (Rekonsiliasi Bank di menu Accounting) bekerja terbalik: rekening
 * koran diimpor jadi baris-baris, lalu tiap baris dicocokkan ke jurnal. Itu
 * tetap ada untuk bank yang rekening korannya bisa diekspor rapi - dan
 * keduanya memakai tanda yang SAMA, jadi mencentang di sini atau mencocokkan
 * di sana sama-sama membuat barisnya terbaca "sudah rekon".
 *
 * Diminta pemilik 2026-12-11.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowUpTrayIcon, DocumentArrowDownIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import { PageHeader } from '../../components/ui/PageKit'
import { showError, showSuccess } from '../../components/ui'
import { Skeleton } from '../../components/ui/Skeleton'
import { useUrlFilter } from '../../hooks/useUrlState'

interface Rekening { id: number; code: string; name: string }
interface Baris {
  id: number; entry_number: string; entry_date: string | null
  description: string | null; reference_number: string | null
  debit: number; credit: number; saldo: number
  reconciled: boolean; reconciled_at: string | null; reconciled_by: string | null
}
interface Ringkasan {
  saldo_awal: number; masuk: number; keluar: number; saldo_akhir: number
  sudah_rekon: number; belum_rekon: number
  jumlah_baris: number; baris_sudah_rekon: number
}
interface Koran {
  id: number; nama_berkas: string | null; ukuran: number | null
  notes: string | null; diunggah: string | null
}

const bulanIni = () => new Date().toISOString().slice(0, 7)
const rupiah = (n: number) => (n || 0).toLocaleString('id-ID', { maximumFractionDigits: 2 })
const tgl = (d: string | null) => (d ? new Date(d).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' }) : '-')
const ukuran = (b: number | null) => (!b ? '' : b > 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.round(b / 1024)} KB`)

export default function RekonsiliasiBulanan() {
  const [rekening, setRekening] = useState<Rekening[]>([])
  const [akun, setAkun] = useUrlFilter<string>('rekening', '')
  const [bulan, setBulan] = useUrlFilter<string>('bulan', bulanIni())

  const [baris, setBaris] = useState<Baris[]>([])
  const [ringkas, setRingkas] = useState<Ringkasan | null>(null)
  const [koran, setKoran] = useState<Koran | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const berkasRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    axiosInstance.get('/api/finance/bank-reconciliation/rekening')
      .then((r) => {
        const d: Rekening[] = r.data.accounts || []
        setRekening(d)
        if (d.length && !akun) setAkun(String(d[0].id))
      })
      .catch(() => showError('Daftar rekening kas/bank gagal dimuat'))
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const muat = () => {
    if (!akun || !bulan) return
    setLoading(true)
    axiosInstance.get('/api/finance/bank-reconciliation/mutasi', { params: { account_id: akun, bulan } })
      .then((r) => {
        setBaris(r.data.entries || [])
        setRingkas(r.data.ringkasan || null)
        setKoran(r.data.rekening_koran || null)
      })
      .catch((e: any) => showError(e?.response?.data?.error || 'Mutasi gagal dimuat'))
      .finally(() => setLoading(false))
  }
  useEffect(muat, [akun, bulan]) // eslint-disable-line react-hooks/exhaustive-deps

  const belum = useMemo(() => baris.filter((b) => !b.reconciled), [baris])

  const tandai = async (ids: number[], reconciled: boolean) => {
    if (!ids.length) return
    setBusy(true)
    try {
      const r = await axiosInstance.post('/api/finance/bank-reconciliation/mutasi/tandai',
        { entry_ids: ids, reconciled })
      showSuccess(r.data.message)
      muat()
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Gagal menandai')
    } finally { setBusy(false) }
  }

  const unggah = async (f: File) => {
    setBusy(true)
    try {
      const fd = new FormData()
      fd.append('file', f)
      fd.append('account_id', akun)
      fd.append('bulan', bulan)
      const r = await axiosInstance.post('/api/finance/bank-reconciliation/rekening-koran', fd,
        { headers: { 'Content-Type': 'multipart/form-data' } })
      showSuccess(r.data.message)
      muat()
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Rekening koran gagal diunggah')
    } finally { setBusy(false); if (berkasRef.current) berkasRef.current.value = '' }
  }

  const unduh = async () => {
    if (!koran) return
    try {
      const r = await axiosInstance.get(
        `/api/finance/bank-reconciliation/rekening-koran/${koran.id}/berkas`, { responseType: 'blob' })
      const url = URL.createObjectURL(new Blob([r.data]))
      const a = document.createElement('a')
      a.href = url
      a.download = koran.nama_berkas || 'rekening-koran'
      a.click()
      URL.revokeObjectURL(url)
    } catch { showError('Berkasnya gagal diunduh') }
  }

  const kotak = 'rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white'
  const th = 'px-3 py-2.5 text-left text-xs font-medium text-gray-500 dark:text-gray-400'
  const selesai = ringkas && ringkas.jumlah_baris > 0 && ringkas.baris_sudah_rekon === ringkas.jumlah_baris

  return (
    <div className="space-y-4 p-6">
      <PageHeader
        eyebrow="KEUANGAN · KAS/BANK"
        title="Rekonsiliasi Bank"
        subtitle="Mutasi satu rekening per bulan — centang yang sudah cocok dengan rekening koran"
      />

      <div className="fn-card flex flex-wrap items-end gap-3 p-4">
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400">Rekening kas/bank</span>
          <select className={`${kotak} min-w-[18rem]`} value={akun} onChange={(e) => setAkun(e.target.value)}>
            {rekening.length === 0 && <option value="">Belum ada rekening kas/bank</option>}
            {rekening.map((r) => <option key={r.id} value={r.id}>{r.code} — {r.name}</option>)}
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400">Bulan</span>
          <input type="month" className={kotak} value={bulan} max={bulanIni()}
                 onChange={(e) => setBulan(e.target.value)} />
        </label>

        <div className="ml-auto flex flex-wrap items-center gap-2">
          <input ref={berkasRef} type="file" className="hidden"
                 accept=".pdf,.jpg,.jpeg,.png,.csv,.xls,.xlsx"
                 onChange={(e) => e.target.files?.[0] && unggah(e.target.files[0])} />
          {koran ? (
            <>
              <button type="button" onClick={unduh}
                      className="inline-flex items-center gap-1.5 rounded-md border border-emerald-600 px-3 py-2 text-sm font-medium text-emerald-700 hover:bg-emerald-50 dark:border-emerald-700 dark:text-emerald-300 dark:hover:bg-emerald-900/20">
                <DocumentArrowDownIcon className="h-4 w-4" />
                {koran.nama_berkas} {ukuran(koran.ukuran) && `(${ukuran(koran.ukuran)})`}
              </button>
              <button type="button" disabled={busy} onClick={() => berkasRef.current?.click()}
                      className="rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:text-gray-200">
                Ganti
              </button>
            </>
          ) : (
            <button type="button" disabled={busy || !akun} onClick={() => berkasRef.current?.click()}
                    className="inline-flex items-center gap-1.5 rounded-md border border-blue-500 px-3 py-2 text-sm font-medium text-blue-700 hover:bg-blue-50 disabled:opacity-50 dark:border-blue-600 dark:text-blue-300 dark:hover:bg-blue-900/20">
              <ArrowUpTrayIcon className="h-4 w-4" />
              Unggah rekening koran
            </button>
          )}
        </div>
      </div>

      {ringkas && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {[
            ['Saldo awal', ringkas.saldo_awal, ''],
            ['Masuk', ringkas.masuk, 'text-emerald-700 dark:text-emerald-400'],
            ['Keluar', ringkas.keluar, 'text-rose-700 dark:text-rose-400'],
            ['Saldo akhir', ringkas.saldo_akhir, 'font-semibold'],
          ].map(([label, nilai, cls]) => (
            <div key={label as string} className="fn-card p-4">
              <p className="text-xs text-gray-500 dark:text-gray-400">{label}</p>
              <p className={`mt-1 text-xl tabular-nums ${cls}`}>{rupiah(nilai as number)}</p>
            </div>
          ))}
        </div>
      )}

      {ringkas && (
        <div className={`rounded-lg border px-4 py-3 text-sm ${selesai
          ? 'border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-900/20 dark:text-emerald-100'
          : 'border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-900/20 dark:text-amber-100'}`}>
          {selesai ? (
            <>Seluruh {ringkas.jumlah_baris} mutasi bulan ini sudah direkonsiliasi.</>
          ) : (
            <>
              <span className="font-medium">{ringkas.baris_sudah_rekon} dari {ringkas.jumlah_baris}</span> mutasi
              sudah direkonsiliasi. Selisih yang belum dicocokkan:{' '}
              <span className="font-medium tabular-nums">{rupiah(ringkas.belum_rekon)}</span>.
              {!koran && ' Rekening koran bulan ini belum diunggah.'}
            </>
          )}
        </div>
      )}

      {belum.length > 0 && (
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" disabled={busy} onClick={() => tandai(belum.map((b) => b.id), true)}
                  className="rounded-md border border-emerald-600 px-3 py-1.5 text-sm font-medium text-emerald-700 hover:bg-emerald-50 disabled:opacity-50 dark:border-emerald-700 dark:text-emerald-300 dark:hover:bg-emerald-900/20">
            Tandai semua sudah rekon ({belum.length})
          </button>
        </div>
      )}

      <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white dark:border-gray-700 dark:bg-gray-800">
        <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr>
            <th className={`${th} w-12 text-center`}>Rekon</th>
            <th className={th}>Tanggal</th>
            <th className={th}>No. Jurnal</th>
            <th className={th}>Keterangan</th>
            <th className={`${th} text-right`}>Debit</th>
            <th className={`${th} text-right`}>Kredit</th>
            <th className={`${th} text-right`}>Saldo</th>
            <th className={th}>Dicentang oleh</th>
          </tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {loading && Array.from({ length: 6 }).map((_, i) => (
              <tr key={`sk${i}`}><td colSpan={8} className="px-3 py-3"><Skeleton className="h-4 w-full" /></td></tr>
            ))}
            {!loading && baris.length === 0 && (
              <tr><td colSpan={8} className="px-4 py-10 text-center text-sm text-gray-500 dark:text-gray-400">
                Tidak ada mutasi terposting pada rekening dan bulan ini.
              </td></tr>
            )}
            {!loading && baris.map((b) => (
              <tr key={b.id} className={b.reconciled
                ? 'bg-emerald-50/40 dark:bg-emerald-900/10'
                : 'hover:bg-gray-50 dark:hover:bg-gray-700/40'}>
                <td className="px-3 py-2 text-center">
                  <input type="checkbox" checked={b.reconciled} disabled={busy}
                         onChange={(e) => tandai([b.id], e.target.checked)}
                         title={b.reconciled ? 'Sudah rekon — klik untuk melepas' : 'Tandai sudah rekon'}
                         className="h-4 w-4 rounded border-gray-300 text-emerald-600 focus:ring-emerald-500" />
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-sm text-gray-600 dark:text-gray-300">{tgl(b.entry_date)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-sm font-medium text-gray-900 dark:text-white">{b.entry_number}</td>
                <td className="px-3 py-2 text-sm text-gray-700 dark:text-gray-200">
                  {b.description || '-'}
                  {b.reference_number && <span className="ml-2 text-xs text-gray-400">{b.reference_number}</span>}
                </td>
                <td className="px-3 py-2 text-right text-sm tabular-nums text-emerald-700 dark:text-emerald-400">{b.debit ? rupiah(b.debit) : ''}</td>
                <td className="px-3 py-2 text-right text-sm tabular-nums text-rose-700 dark:text-rose-400">{b.credit ? rupiah(b.credit) : ''}</td>
                <td className="px-3 py-2 text-right text-sm tabular-nums">{rupiah(b.saldo)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-xs text-gray-500 dark:text-gray-400">
                  {b.reconciled_by || ''}
                  {b.reconciled_at && <span className="ml-1">{tgl(b.reconciled_at)}</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p className="text-xs text-gray-500 dark:text-gray-400">
        Tanda "sudah rekon" menempel di mutasi bukunya, jadi terbaca juga di Buku Besar rekening ini.
        Bank yang rekening korannya bisa diekspor rapi masih bisa dicocokkan baris per baris lewat
        Accounting › Rekonsiliasi Bank — tandanya sama.
      </p>
    </div>
  )
}
