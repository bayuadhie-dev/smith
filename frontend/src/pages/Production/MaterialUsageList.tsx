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
  id: number; usage_number: string; usage_date: string; wo_number: string | null
  from_label: string | null; total_cost: number; status: string; tujuan?: string
  created_by_name: string | null; journal_number: string | null
}

export const USAGE_STATUS: Record<string, { label: string; cls: string }> = {
  posted: { label: 'Tercatat', cls: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300' },
  cancelled: { label: 'Dibatalkan', cls: 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300' },
}

const COLUMNS: ListColumn<Row>[] = [
  { key: 'usage_number', label: 'Nomor', value: (r) => r.usage_number },
  { key: 'usage_date', label: 'Tanggal', value: (r) => r.usage_date, type: 'date' },
  { key: 'wo_number', label: 'SPK', value: (r) => r.wo_number },
  { key: 'from_label', label: 'Area produksi', value: (r) => r.from_label },
  { key: 'total_cost', label: 'Nilai bahan', value: (r) => r.total_cost, type: 'number' },
  { key: 'created_by_name', label: 'Dicatat oleh', value: (r) => r.created_by_name },
  { key: 'status', label: 'Status', value: (r) => r.status, exportValue: (r) => USAGE_STATUS[r.status]?.label || r.status },
]

const rupiah = (n: number) => `Rp ${(n || 0).toLocaleString('id-ID', { maximumFractionDigits: 0 })}`

export default function MaterialUsageList() {
  const [rows, setRows] = useState<Row[]>([])
  const [status, setStatus] = useUrlFilter<string>('status', '')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let alive = true
    setLoading(true)
    axiosInstance.get('/api/material-usages', { params: { status: status || undefined } })
      .then((r) => alive && setRows(r.data.usages || []))
      .catch(() => showError('Daftar pemakaian gagal dimuat'))
      .finally(() => alive && setLoading(false))
    return () => { alive = false }
  }, [status])

  const tools = useListTools<Row>(rows, COLUMNS, { filename: 'Pemakaian_Barang', initialSort: { key: 'usage_date', dir: 'desc' } })
  const th = 'px-4 py-2.5 text-left text-xs font-medium text-gray-500 dark:text-gray-400'
  const fmtDate = (d: string) => d ? new Date(d).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' }) : '-'
  // Yang dibatalkan tidak ikut dijumlah: jurnalnya sudah dibalik, nilainya nol.
  const nilai = tools.rows.filter((r) => r.status !== 'cancelled').reduce((t, r) => t + (r.total_cost || 0), 0)

  return (
    <div className="space-y-4 p-6">
      <PageHeader
        eyebrow="PRODUKSI · PEMAKAIAN BAHAN"
        title="Pemakaian Barang"
        subtitle="Bahan yang benar-benar dipakai produksi dari Area Produksi — di sinilah jurnal Barang Dalam Proses terbentuk"
        actions={<Link to="/app/production/material-usages/new" className="btn-primary">Catat pemakaian</Link>}
      />
      <ListToolbar tools={tools} placeholder="Cari nomor pemakaian, SPK atau area" extra={
        <select value={status} onChange={(e) => setStatus(e.target.value)} className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white">
          <option value="">Semua status</option>
          {Object.entries(USAGE_STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </select>} />
      <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white dark:border-gray-700 dark:bg-gray-800">
        <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr>
            <SortTh tools={tools} col="usage_number" className={th}>Nomor</SortTh>
            <SortTh tools={tools} col="usage_date" className={th}>Tanggal</SortTh>
            <SortTh tools={tools} col="wo_number" className={th}>SPK</SortTh>
            <SortTh tools={tools} col="from_label" className={th}>Area produksi</SortTh>
            <SortTh tools={tools} col="total_cost" className={`${th} text-right`} align="right">Nilai bahan</SortTh>
            <SortTh tools={tools} col="created_by_name" className={th}>Dicatat oleh</SortTh>
            <SortTh tools={tools} col="status" className={th}>Status</SortTh>
          </tr></thead>
          <tbody key={tools.rowsKey} className="ui-rows divide-y divide-gray-100 dark:divide-gray-700">
            {loading && rows.length === 0 && Array.from({ length: 6 }).map((_, i) => (
              <tr key={`sk${i}`}><td colSpan={7} className="px-4 py-3"><Skeleton className="h-4 w-full" /></td></tr>
            ))}
            {!loading && tools.rows.length === 0 && (
              <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-gray-500 dark:text-gray-400">
                {tools.total > 0 ? 'Tidak ada pemakaian yang cocok.' : 'Belum ada pemakaian barang yang dicatat.'}
              </td></tr>
            )}
            {tools.rows.map((r) => {
              const st = USAGE_STATUS[r.status] || { label: r.status, cls: '' }
              return (
                <tr key={r.id} className="hover:bg-gray-50 dark:hover:bg-gray-700/40">
                  <td className="whitespace-nowrap px-4 py-2.5 text-sm font-medium">
                    <Link to={`/app/production/material-usages/${r.id}`} className="text-emerald-700 hover:underline dark:text-emerald-400">{r.usage_number}</Link>
                    {r.tujuan === 'development' && <span className="ml-2 rounded bg-violet-100 px-1.5 py-0.5 text-xs text-violet-800 dark:bg-violet-900/40 dark:text-violet-300">development</span>}
                  </td>
                  <td className="whitespace-nowrap px-4 py-2.5 text-sm text-gray-600 dark:text-gray-300">{fmtDate(r.usage_date)}</td>
                  <td className="px-4 py-2.5 text-sm text-gray-700 dark:text-gray-200">{r.wo_number || '-'}</td>
                  <td className="px-4 py-2.5 text-sm text-gray-700 dark:text-gray-200">{r.from_label || '-'}</td>
                  <td className="px-4 py-2.5 text-right text-sm tabular-nums">{rupiah(r.total_cost)}</td>
                  <td className="px-4 py-2.5 text-sm text-gray-600 dark:text-gray-300">{r.created_by_name || '-'}</td>
                  <td className="px-4 py-2.5"><span className={`rounded-full px-2 py-0.5 text-xs font-medium ${st.cls}`}>{st.label}</span></td>
                </tr>
              )
            })}
          </tbody>
          {tools.rows.length > 0 && (
            <tfoot className="bg-gray-50 dark:bg-gray-900"><tr>
              <td colSpan={4} className="px-4 py-2.5 text-right text-xs font-medium text-gray-500 dark:text-gray-400">Nilai bahan terpakai (tanpa yang dibatalkan)</td>
              <td className="px-4 py-2.5 text-right text-sm font-semibold tabular-nums">{rupiah(nilai)}</td>
              <td colSpan={2} />
            </tr></tfoot>
          )}
        </table>
      </div>
    </div>
  )
}
