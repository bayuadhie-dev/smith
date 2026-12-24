import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { DocumentTextIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import LoadingSpinner from '../../components/Common/LoadingSpinner'
import AccessibleModal from '../../components/ui/AccessibleModal'
import { PageHeader } from '../../components/ui/PageKit'
import { ListToolbar, SortTh } from '../../components/ui/ListTools'
import { showError } from '../../components/ui'
import { usePermissions } from '../../contexts/PermissionContext'
import { useListTools, type ListColumn } from '../../hooks/useListTools'

/** Proforma dibuat dari detail SO; di sini hanya daftar, status penagihan, dan cetak ulang. */
interface Proforma {
  id: number; number: string; date: string; customer_name: string | null; customer_po_number: string | null
  sales_order_id: number | null; order_number: string | null; percent: number
  /** Tidak dikirim server untuk akun tanpa izin lihat harga. */
  billed_amount?: number
  state: keyof typeof STATUS; invoice_numbers: string[]
}

const STATUS = {
  no_invoice: { label: 'Belum ada invoice', cls: 'bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-100' },
  invoiced: { label: 'Belum dibayar', cls: 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-300' },
  partly_paid: { label: 'Dibayar sebagian', cls: 'bg-primary-100 text-primary-800 dark:bg-primary-900/30 dark:text-primary-300' },
  paid: { label: 'Sudah dibayar', cls: 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300' },
  order_cancelled: { label: 'SO dibatalkan', cls: 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-300' },
}

const COLUMNS: ListColumn<Proforma>[] = [
  { key: 'number', label: 'No. Proforma', value: (p) => p.number },
  { key: 'date', label: 'Tanggal', value: (p) => p.date, type: 'date' },
  { key: 'customer_name', label: 'Pelanggan', value: (p) => p.customer_name },
  { key: 'order_number', label: 'No. SO', value: (p) => p.order_number },
  { key: 'customer_po_number', label: 'No. PO', value: (p) => p.customer_po_number },
  { key: 'percent', label: 'Uang muka (%)', value: (p) => p.percent, type: 'number' },
  { key: 'billed_amount', label: 'Ditagihkan', value: (p) => p.billed_amount, type: 'number' },
  { key: 'state', label: 'Status', value: (p) => STATUS[p.state].label },
  { key: 'invoice_numbers', label: 'No. Invoice', value: (p) => p.invoice_numbers.join(', ') },
]

export default function ProformaList() {
  const { hasPermission, isSuperAdmin } = usePermissions()
  const bolehCetak = isSuperAdmin || hasPermission('documents.create')
  const [rows, setRows] = useState<Proforma[] | null>(null)
  const [gagal, setGagal] = useState(false)
  const [status, setStatus] = useState('')
  const [pratinjau, setPratinjau] = useState<{ id: number; judul: string; html: string } | null>(null)
  const bingkai = useRef<HTMLIFrameElement>(null)

  useEffect(() => {
    axiosInstance.get('/api/documents/proformas')
      .then((r) => setRows(r.data.proformas || [])).catch(() => setGagal(true))
  }, [])

  const tools = useListTools<Proforma>((rows || []).filter((p) => !status || p.state === status), COLUMNS,
    { filename: 'Proforma_Invoice', initialSort: { key: 'date', dir: 'desc' } })

  const lihat = async (id: number, judul: string) => {
    try {
      const r = await axiosInstance.get(`/api/documents/${id}/preview`)
      setPratinjau({ id, judul, html: r.data.document.html_content })
    } catch (e: any) { showError(e.response?.data?.error || 'Dokumen gagal dibuka') }
  }
  const kwitansi = async (p: Proforma) => {
    try {
      const r = await axiosInstance.post(`/api/documents/generate-kwitansi-from-proforma/${p.sales_order_id}`)
      await lihat(r.data.document_id, `Kwitansi ${p.number}`)
    } catch (e: any) { showError(e.response?.data?.error || 'Kwitansi gagal dibuat') }
  }
  const unduh = async (id: number, judul: string) => {
    try {
      const r = await axiosInstance.get(`/api/documents/${id}/pdf`, { responseType: 'blob' })
      const url = URL.createObjectURL(r.data)
      const a = document.createElement('a')
      a.href = url
      a.download = `${judul}.pdf`
      a.click()
      URL.revokeObjectURL(url)
    } catch { showError('PDF gagal diunduh') }
  }

  if (gagal) return <div className="p-6"><div className="card p-8 text-center text-sm text-red-600 dark:text-red-400">Daftar proforma gagal dimuat. Muat ulang halaman ini.</div></div>
  if (!rows) return <LoadingSpinner />

  const th = 'px-4 py-3 text-left text-xs font-medium uppercase text-gray-500 dark:text-gray-400'
  const aksi = 'text-primary-700 hover:underline dark:text-primary-300'
  return (
    <div className="space-y-6 p-6">
      <PageHeader eyebrow="PENJUALAN · PROFORMA" title="Proforma Invoice"
        subtitle="Tagihan awal dan uang muka dari Sales Order, tanpa jurnal. Untuk membuat yang baru, buka detail SO lalu klik Buat Proforma Invoice." />
      <ListToolbar tools={tools} placeholder="Cari nomor, pelanggan, SO, atau PO" extra={(
        <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status"
                className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white">
          <option value="">Semua status</option>
          {Object.entries(STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </select>
      )} />
      <div className="card overflow-x-auto">
        <table className="min-w-full divide-y divide-gray-200 text-sm dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr>
            <SortTh tools={tools} col="number" className={th}>No. Proforma</SortTh>
            <SortTh tools={tools} col="date" className={th}>Tanggal</SortTh>
            <SortTh tools={tools} col="customer_name" className={th}>Pelanggan</SortTh>
            <SortTh tools={tools} col="order_number" className={th}>SO / PO</SortTh>
            <SortTh tools={tools} col="billed_amount" className={th}>Ditagihkan</SortTh>
            <SortTh tools={tools} col="state" className={th}>Status</SortTh>
            <th className={th}>Aksi</th>
          </tr></thead>
          <tbody key={tools.rowsKey} className="ui-rows divide-y divide-gray-200 align-top text-gray-900 dark:divide-gray-700 dark:text-white">
            {tools.rows.map((p) => (
              <tr key={p.id} className="hover:bg-gray-50 dark:hover:bg-gray-700">
                <td className="whitespace-nowrap px-4 py-3"><button type="button" onClick={() => lihat(p.id, p.number)} className={`font-medium ${aksi}`}>{p.number}</button></td>
                <td className="whitespace-nowrap px-4 py-3">{new Date(`${p.date}T00:00:00`).toLocaleDateString('id-ID')}</td>
                <td className="px-4 py-3">{p.customer_name || '-'}</td>
                <td className="px-4 py-3">
                  {p.sales_order_id ? <Link to={`/app/sales/orders/${p.sales_order_id}`} className={aksi}>{p.order_number}</Link> : p.order_number}
                  {p.customer_po_number && <span className="block text-xs text-gray-500 dark:text-gray-400">PO {p.customer_po_number}</span>}
                </td>
                <td className="whitespace-nowrap px-4 py-3 tabular-nums">
                  {p.billed_amount === undefined ? '-' : `Rp ${p.billed_amount.toLocaleString('id-ID')}`}
                  <span className="block text-xs text-gray-500 dark:text-gray-400">{p.percent ? `Uang muka ${p.percent.toLocaleString('id-ID')}%` : 'Tagihan penuh'}</span>
                </td>
                <td className="px-4 py-3">
                  <span className={`inline-flex whitespace-nowrap rounded-full px-2 py-1 text-xs font-medium ${STATUS[p.state].cls}`}>{STATUS[p.state].label}</span>
                  {p.invoice_numbers.length > 0 && <span className="mt-1 block text-xs text-gray-500 dark:text-gray-400">{p.invoice_numbers.join(', ')}</span>}
                </td>
                <td className="whitespace-nowrap px-4 py-3"><div className="flex gap-3">
                  <button type="button" onClick={() => lihat(p.id, p.number)} className={aksi}>Lihat</button>
                  <button type="button" onClick={() => unduh(p.id, p.number)} className={aksi}>PDF</button>
                  {bolehCetak && p.sales_order_id && p.state !== 'order_cancelled' && <button type="button" onClick={() => kwitansi(p)} className={aksi}>Kwitansi</button>}
                </div></td>
              </tr>
            ))}
          </tbody>
        </table>
        {tools.rows.length === 0 && (
          <div className="px-4 py-12 text-center text-sm text-gray-500 dark:text-gray-400">
            <DocumentTextIcon className="mx-auto mb-2 h-10 w-10 text-gray-400" />
            {rows.length === 0 ? <>Belum ada proforma. Buat dari <Link to="/app/sales/orders" className={aksi}>detail Pesanan Penjualan</Link>.</> : 'Tidak ada proforma yang cocok'}
          </div>
        )}
      </div>
      {pratinjau && (
        <AccessibleModal isOpen onClose={() => setPratinjau(null)} title={pratinjau.judul} size="xl">
          <div className="mb-3 flex justify-end gap-2"><button type="button" className="btn-secondary" onClick={() => unduh(pratinjau.id, pratinjau.judul)}>Unduh PDF</button><button type="button" className="btn-primary" onClick={() => bingkai.current?.contentWindow?.print()}>Cetak</button></div>
          <iframe ref={bingkai} title={`Pratinjau ${pratinjau.judul}`} srcDoc={pratinjau.html} className="h-[70vh] w-full bg-white" />
        </AccessibleModal>
      )}
    </div>
  )
}
