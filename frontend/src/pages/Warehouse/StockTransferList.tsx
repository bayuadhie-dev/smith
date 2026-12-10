import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import axiosInstance from '../../utils/axiosConfig'
import { PageHeader } from '../../components/ui/PageKit'
import { showError } from '../../components/ui'
import { useListTools, type ListColumn } from '../../hooks/useListTools'
import { ListToolbar, SortTh } from '../../components/ui/ListTools'

import { Skeleton } from '../../components/ui/Skeleton'
import { useUrlFilter } from '../../hooks/useUrlState'
interface Row { id: number; transfer_number: string; source_type: string; source_number: string | null; from_label: string | null; to_label: string | null; status: string; created_at: string; line_count: number; receipt_count: number }

export const TRANSFER_STATUS: Record<string, { label: string; cls: string }> = {
  draft: { label: 'Draft', cls: 'bg-amber-50 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300' },
  shipped: { label: 'Dikirim, menunggu diterima', cls: 'bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300' },
  partial: { label: 'Diterima sebagian', cls: 'bg-purple-50 text-purple-700 dark:bg-purple-900/30 dark:text-purple-300' },
  received: { label: 'Diterima', cls: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300' },
  cancelled: { label: 'Dibatalkan', cls: 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300' },
  returned: { label: 'Dikembalikan ke asal', cls: 'bg-rose-50 text-rose-700 dark:bg-rose-900/30 dark:text-rose-300' },
}
const SOURCE: Record<string, string> = { material_issue: 'Permintaan Barang', grn: 'Penerimaan Barang', packing_list: 'Packing List', production_return: 'Pengembalian dari Produksi', manual: 'Manual' }

const sourceText = (r: Row) => `${SOURCE[r.source_type] || r.source_type}${r.source_number ? ` ${r.source_number}` : ''}`
const COLUMNS: ListColumn<Row>[] = [
  { key: 'transfer_number', label: 'Nomor', value: (r) => r.transfer_number },
  { key: 'created_at', label: 'Tanggal', value: (r) => r.created_at, type: 'date' },
  { key: 'source', label: 'Sumber', value: sourceText },
  { key: 'from_label', label: 'Dari', value: (r) => r.from_label },
  { key: 'to_label', label: 'Ke', value: (r) => r.to_label },
  { key: 'line_count', label: 'Barang (baris)', value: (r) => r.line_count, type: 'number' },
  { key: 'status', label: 'Status', value: (r) => r.status, exportValue: (r) => TRANSFER_STATUS[r.status]?.label || r.status },
]

export default function StockTransferList({ receiveMode = false }: { receiveMode?: boolean }) {
  const [rows, setRows] = useState<Row[]>([])
  const [status, setStatus] = useUrlFilter<string>('status', '')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let alive = true
    setLoading(true)
    const t = setTimeout(() => {
      axiosInstance.get('/api/stock-transfers', { params: { per_page: 1000, status: receiveMode ? undefined : (status || undefined), pending_receipt: receiveMode ? 1 : undefined } })
        .then((r) => alive && setRows(r.data.transfers || []))
        .catch(() => showError('Daftar pemindahan gagal dimuat'))
        .finally(() => alive && setLoading(false))
    }, 250)
    return () => { alive = false; clearTimeout(t) }
  }, [status, receiveMode])

  const [jalan, setJalan] = useState<any>(null)
  useEffect(() => {
    axiosInstance.get('/api/stock-transfers/in-transit')
      .then((r) => setJalan(r.data))
      .catch(() => undefined)
  }, [rows.length])

  const tools = useListTools<Row>(rows, COLUMNS, { filename: receiveMode ? 'Penerimaan_Barang' : 'Pemindahan_Barang', initialSort: { key: 'created_at', dir: 'desc' } })
  const th = 'px-4 py-2.5 text-left text-xs font-medium text-gray-500 dark:text-gray-400'
  const fmtDate = (d: string) => new Date(d).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' })
  return (
    <div className="space-y-4 p-6">
      <PageHeader
        eyebrow={receiveMode ? 'GUDANG · PENERIMAAN' : 'GUDANG · PEMINDAHAN'}
        title={receiveMode ? 'Penerimaan Barang' : 'Pemindahan Barang'}
        subtitle={receiveMode ? 'Pemindahan yang sudah dikirim dan menunggu diterima di gudang tujuan' : 'Pindah barang antar gudang, dari Permintaan Barang atau Penerimaan Barang'}
        actions={!receiveMode ? <Link to="/app/warehouse/transfers/new" className="btn-primary">Pemindahan baru</Link> : undefined}
      />
      {jalan?.total_quantity > 0 && (
        <div className="rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-900 dark:border-blue-900 dark:bg-blue-900/20 dark:text-blue-100">
          <span className="font-medium">{jalan.total_quantity.toLocaleString('id-ID', { maximumFractionDigits: 3 })}</span>{' '}
          barang dalam perjalanan dari {jalan.document_count} pengiriman — sudah keluar dari gudang asal,
          belum masuk gudang tujuan, jadi tidak terhitung di stok gudang mana pun.
          {jalan.lines?.[0]?.umur_hari > 3 && (
            <span className="ml-1">
              Yang terlama sudah {jalan.lines[0].umur_hari} hari ({jalan.lines[0].transfer_number}).
            </span>
          )}
        </div>
      )}
      <ListToolbar tools={tools} placeholder="Cari nomor pemindahan atau sumber" extra={
        !receiveMode ? (
          <select value={status} onChange={(e) => setStatus(e.target.value)} className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white">
            <option value="">Semua status</option>
            {Object.entries(TRANSFER_STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
        ) : undefined} />
      <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white dark:border-gray-700 dark:bg-gray-800">
        <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr>
            <SortTh tools={tools} col="transfer_number" className={th}>Nomor</SortTh><SortTh tools={tools} col="created_at" className={th}>Tanggal</SortTh><SortTh tools={tools} col="source" className={th}>Sumber</SortTh><SortTh tools={tools} col="from_label" className={th}>Dari</SortTh><SortTh tools={tools} col="to_label" className={th}>Ke</SortTh><SortTh tools={tools} col="line_count" className={`${th} text-right`} align="right">Barang</SortTh><SortTh tools={tools} col="status" className={th}>Status</SortTh>{receiveMode && <th className={th}>Aksi</th>}
          </tr></thead>
          <tbody key={tools.rowsKey} className="ui-rows divide-y divide-gray-100 dark:divide-gray-700">
            {loading && rows.length === 0 && Array.from({ length: 6 }).map((_, i) => <tr key={`sk${i}`}><td colSpan={8} className="px-4 py-3"><Skeleton className="h-4 w-full" /></td></tr>)}
            {!loading && tools.rows.length === 0 && <tr><td colSpan={8} className="px-4 py-10 text-center text-sm text-gray-500 dark:text-gray-400">{tools.total > 0 ? 'Tidak ada pemindahan yang cocok.' : receiveMode ? 'Tidak ada pemindahan yang menunggu diterima.' : 'Belum ada pemindahan barang.'}</td></tr>}
            {tools.rows.map((r) => {
              const st = TRANSFER_STATUS[r.status] || { label: r.status, cls: '' }
              return (
                <tr key={r.id} className="hover:bg-gray-50 dark:hover:bg-gray-700/40">
                  <td className="whitespace-nowrap px-4 py-2.5 text-sm font-medium"><Link to={`/app/warehouse/transfers/${r.id}`} className="text-emerald-700 hover:underline dark:text-emerald-400">{r.transfer_number}</Link></td>
                  <td className="whitespace-nowrap px-4 py-2.5 text-sm text-gray-600 dark:text-gray-300">{fmtDate(r.created_at)}</td>
                  <td className="px-4 py-2.5 text-sm text-gray-700 dark:text-gray-200">{SOURCE[r.source_type] || r.source_type}{r.source_number ? ` ${r.source_number}` : ''}</td>
                  <td className="px-4 py-2.5 text-sm text-gray-700 dark:text-gray-200">{r.from_label}</td>
                  <td className="px-4 py-2.5 text-sm text-gray-700 dark:text-gray-200">{r.to_label}</td>
                  <td className="px-4 py-2.5 text-right text-sm tabular-nums">{r.line_count}</td>
                  <td className="px-4 py-2.5"><span className={`rounded-full px-2 py-0.5 text-xs font-medium ${st.cls}`}>{st.label}</span></td>
                  {receiveMode && <td className="px-4 py-2.5"><Link to={`/app/warehouse/transfers/${r.id}`} className="rounded-md bg-emerald-700 px-3 py-1 text-xs font-medium text-white hover:bg-emerald-800">Ambil</Link></td>}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
