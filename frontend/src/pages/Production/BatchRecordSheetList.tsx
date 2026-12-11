/**
 * Daftar kopian batch record - satu baris satu bets.
 *
 * Istilah pabriknya (pemilik 2026-12-11):
 *   MBR - Master Batch Record : cetakan terkendali, punya Revision No.
 *                               MBR-IDM-01 (mixing) dan PBR-MBF-01 (kemasan)
 *                               dua-duanya cetakan semacam ini.
 *   kopian batch record       : satu lembar terisi untuk satu bets (layar INI)
 *
 * "setiap kopian batch record identitas nyambung ke nomor batch" - jadi nomor
 * batch dipakai menyandingkan lembar mixing dengan lembar kemasan bets yang
 * sama, dan ditampilkan di kolomnya sendiri.
 *
 * Catatan proses, bukan transaksi stok - lihat routes/batch_record.py.
 */
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import axiosInstance from '../../utils/axiosConfig'
import { PageHeader } from '../../components/ui/PageKit'
import { showError } from '../../components/ui'
import { useListTools, type ListColumn } from '../../hooks/useListTools'
import { ListToolbar, SortTh } from '../../components/ui/ListTools'
import { Skeleton } from '../../components/ui/Skeleton'
import { useUrlFilter } from '../../hooks/useUrlState'

interface Row {
  id: number; record_number: string; mbr_code: string | null; title: string | null
  made_on: string | null; batch_number: string | null; mixer_number: string | null
  batch_size: number; batch_uom: string; status: string; created_by_name: string | null
}

export const STATUS_LEMBAR: Record<string, { label: string; cls: string }> = {
  draft: { label: 'Draft', cls: 'bg-amber-50 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300' },
  selesai: { label: 'Selesai', cls: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300' },
  dibatalkan: { label: 'Dibatalkan', cls: 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300' },
}

const COLUMNS: ListColumn<Row>[] = [
  { key: 'record_number', label: 'Nomor', value: (r) => r.record_number },
  { key: 'made_on', label: 'Tanggal', value: (r) => r.made_on, type: 'date' },
  { key: 'title', label: 'Produk', value: (r) => r.title },
  { key: 'batch_number', label: 'No. Batch', value: (r) => r.batch_number },
  { key: 'mixer_number', label: 'No. Mixer', value: (r) => r.mixer_number },
  { key: 'batch_size', label: 'Jumlah', value: (r) => r.batch_size, type: 'number' },
  { key: 'status', label: 'Status', value: (r) => r.status, exportValue: (r) => STATUS_LEMBAR[r.status]?.label || r.status },
]

export default function BatchRecordSheetList() {
  const [rows, setRows] = useState<Row[]>([])
  const [status, setStatus] = useUrlFilter<string>('status', '')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let alive = true
    setLoading(true)
    axiosInstance.get('/api/batch-records', { params: { status: status || undefined } })
      .then((r) => alive && setRows(r.data.records || []))
      .catch(() => showError('Daftar lembar batch gagal dimuat'))
      .finally(() => alive && setLoading(false))
    return () => { alive = false }
  }, [status])

  const tools = useListTools<Row>(rows, COLUMNS, {
    filename: 'Production_Batch_Record', initialSort: { key: 'made_on', dir: 'desc' } })
  const th = 'px-4 py-2.5 text-left text-xs font-medium text-gray-500 dark:text-gray-400'
  const fmt = (d: string | null) => (d ? new Date(d).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' }) : '-')

  return (
    <div className="space-y-4 p-6">
      <PageHeader
        eyebrow="PRODUKSI · BATCH RECORD"
        title="Lembar Batch Record"
        subtitle="Satu lembar per bets, dikenali dari nomor batch-nya. Catatan proses — yang menggerakkan stok hanya pemakaian kimianya."
        actions={<>
          <Link to="/app/production/batch-records/master"
                className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-gray-600 dark:text-gray-200">
            Master Batch Record
          </Link>
          <Link to="/app/production/batch-records/lembar/baru" className="btn-primary">Lembar baru</Link>
        </>}
      />
      <ListToolbar tools={tools} placeholder="Cari nomor, produk, atau batch" extra={
        <select value={status} onChange={(e) => setStatus(e.target.value)}
                className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white">
          <option value="">Semua status</option>
          {Object.entries(STATUS_LEMBAR).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </select>} />

      <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white dark:border-gray-700 dark:bg-gray-800">
        <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr>
            <SortTh tools={tools} col="record_number" className={th}>Nomor</SortTh>
            <SortTh tools={tools} col="made_on" className={th}>Tanggal</SortTh>
            <SortTh tools={tools} col="title" className={th}>Produk</SortTh>
            <SortTh tools={tools} col="batch_number" className={th}>No. Batch</SortTh>
            <SortTh tools={tools} col="mixer_number" className={th}>No. Mixer</SortTh>
            <SortTh tools={tools} col="batch_size" className={`${th} text-right`} align="right">Jumlah</SortTh>
            <SortTh tools={tools} col="status" className={th}>Status</SortTh>
          </tr></thead>
          <tbody key={tools.rowsKey} className="ui-rows divide-y divide-gray-100 dark:divide-gray-700">
            {loading && rows.length === 0 && Array.from({ length: 5 }).map((_, i) => (
              <tr key={`sk${i}`}><td colSpan={7} className="px-4 py-3"><Skeleton className="h-4 w-full" /></td></tr>
            ))}
            {!loading && tools.rows.length === 0 && (
              <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-gray-500 dark:text-gray-400">
                {tools.total > 0 ? 'Tidak ada yang cocok.' : 'Belum ada lembar batch. Buat master formulanya dulu, lalu terbitkan lembarnya.'}
              </td></tr>
            )}
            {tools.rows.map((r) => {
              const st = STATUS_LEMBAR[r.status] || { label: r.status, cls: '' }
              return (
                <tr key={r.id} className="hover:bg-gray-50 dark:hover:bg-gray-700/40">
                  <td className="whitespace-nowrap px-4 py-2.5 text-sm font-medium">
                    <Link to={`/app/production/batch-records/lembar/${r.id}`}
                          className="text-emerald-700 hover:underline dark:text-emerald-400">{r.record_number}</Link>
                  </td>
                  <td className="whitespace-nowrap px-4 py-2.5 text-sm text-gray-600 dark:text-gray-300">{fmt(r.made_on)}</td>
                  <td className="px-4 py-2.5 text-sm text-gray-700 dark:text-gray-200">
                    {r.title || '-'}
                    {r.mbr_code && <span className="ml-2 text-xs text-gray-400">{r.mbr_code}</span>}
                  </td>
                  <td className="px-4 py-2.5 text-sm text-gray-700 dark:text-gray-200">{r.batch_number || '-'}</td>
                  <td className="px-4 py-2.5 text-sm text-gray-600 dark:text-gray-300">{r.mixer_number || '-'}</td>
                  <td className="px-4 py-2.5 text-right text-sm tabular-nums">
                    {r.batch_size.toLocaleString('id-ID')} {r.batch_uom}
                  </td>
                  <td className="px-4 py-2.5"><span className={`rounded-full px-2 py-0.5 text-xs font-medium ${st.cls}`}>{st.label}</span></td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
