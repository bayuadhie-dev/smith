import { Link } from 'react-router-dom'
import { ArrowsRightLeftIcon, CheckCircleIcon, ClockIcon, DocumentTextIcon, PlusIcon } from '@heroicons/react/24/outline'
import { useState, useEffect, useCallback } from 'react'
import axiosInstance from '../../utils/axiosConfig'
import LoadingSpinner from '../../components/Common/LoadingSpinner'
import QuotationDetailModal from './QuotationDetailModal'
import { showError } from '../../components/ui'
import { useListTools, type ListColumn } from '../../hooks/useListTools'
import { ListToolbar, SortTh } from '../../components/ui/ListTools'

interface Quotation {
  id: number
  quote_number: string
  customer_name: string | null
  attention: string | null
  quote_date: string
  items: string[]
  status: string
  created_by_name?: string | null
}

const STATUS_LABEL: Record<string, string> = { draft: 'Draft', sent: 'Terkirim', accepted: 'Diterima', rejected: 'Ditolak', converted: 'Jadi SO' }

const COLUMNS: ListColumn<Quotation>[] = [
  { key: 'quote_number', label: 'No. Penawaran', value: (q) => q.quote_number },
  { key: 'customer_name', label: 'Pelanggan', value: (q) => q.customer_name },
  { key: 'attention', label: 'Attn', value: (q) => q.attention },
  { key: 'quote_date', label: 'Tanggal', value: (q) => q.quote_date, type: 'date' },
  { key: 'items', label: 'Barang', value: (q) => q.items.join(', ') },
  { key: 'status', label: 'Status', value: (q) => q.status, exportValue: (q) => STATUS_LABEL[q.status] || q.status },
  { key: 'created_by_name', label: 'Dibuat oleh', value: (q) => q.created_by_name },
]

const fmtDate = (v?: string) => (v ? new Date(v).toLocaleDateString('id-ID') : '-')
const getStatusColor = (status: string) => {
  switch (status) {
    case 'draft': return 'bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-100'
    case 'sent': return 'bg-primary-100 text-primary-800 dark:bg-primary-900/30 dark:text-primary-300'
    case 'accepted': return 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300'
    case 'rejected': return 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-300'
    case 'converted': return 'bg-purple-100 text-purple-800 dark:bg-purple-900/30 dark:text-purple-300'
    default: return 'bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-100'
  }
}

const QuotationList = () => {
  const [quotations, setQuotations] = useState<Quotation[]>([])
  const [loading, setLoading] = useState(true)
  const [selectedQuotationId, setSelectedQuotationId] = useState<number | null>(null)
  const [filters, setFilters] = useState({ status: '' })
  const tools = useListTools<Quotation>(quotations, COLUMNS, { filename: 'Penawaran_Penjualan', initialSort: { key: 'quote_date', dir: 'desc' } })

  const loadQuotations = useCallback(async () => {
    try {
      setLoading(true)
      const params = new URLSearchParams({
        page: '1',
        per_page: '1000',
        ...(filters.status && { status: filters.status }),
      })
      const response = await axiosInstance.get(`/api/sales/quotations?${params}`)
      setQuotations(response.data.quotations || [])
    } catch (error) {
      showError('Gagal memuat penawaran')
    } finally {
      setLoading(false)
    }
  }, [filters])

  useEffect(() => { loadQuotations() }, [loadQuotations])

  if (loading && quotations.length === 0) return <LoadingSpinner />

  const th = 'px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider'
  const inputCls = 'rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white'

  return (
    <div className="space-y-6 p-6">
      <div className="flex items-center flex-wrap justify-between gap-3">
        <div>
          <div className="fn-label mb-1.5">PENJUALAN · PENAWARAN</div>
          <h1 className="text-[28px] font-semibold text-gray-900 dark:text-white tracking-tight leading-tight">Penawaran Penjualan</h1>
          <p className="mt-1 text-gray-600 dark:text-gray-300">Penawaran harga satuan ke pelanggan</p>
        </div>
        <Link to="/app/sales/quotations/new" className="btn-primary">
          <PlusIcon className="mr-1.5 h-5 w-5" />
          Penawaran Baru
        </Link>
      </div>

      <div className="grid grid-cols-1 gap-6 md:grid-cols-4">
        {[
          { icon: DocumentTextIcon, tone: 'bg-primary-600', label: 'Total penawaran', value: String(quotations.length) },
          { icon: ClockIcon, tone: 'bg-yellow-500', label: 'Menunggu jawaban', value: String(quotations.filter((q) => q.status === 'sent').length) },
          { icon: CheckCircleIcon, tone: 'bg-green-600', label: 'Diterima', value: String(quotations.filter((q) => q.status === 'accepted').length) },
          { icon: ArrowsRightLeftIcon, tone: 'bg-purple-600', label: 'Jadi SO', value: String(quotations.filter((q) => q.status === 'converted').length) },
        ].map((c) => (
          <div key={c.label} className="card p-6">
            <div className="flex items-center">
              <div className={`${c.tone} rounded-lg p-3`}><c.icon className="h-6 w-6 text-white" /></div>
              <div className="ml-4">
                <p className="text-sm font-medium text-gray-600 dark:text-gray-300">{c.label}</p>
                <p className="text-2xl font-bold text-gray-900 dark:text-white">{c.value}</p>
              </div>
            </div>
          </div>
        ))}
      </div>

      <ListToolbar tools={tools} placeholder="Cari nomor, pelanggan, atau barang" extra={(
        <>
          <select value={filters.status} onChange={(e) => setFilters({ status: e.target.value })} aria-label="Status" className={inputCls}>
            <option value="">Semua status</option>
            {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </>
      )} />

      <div className="card">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
            <thead className="bg-gray-50 dark:bg-gray-900">
              <tr>
                <SortTh tools={tools} col="quote_number" className={th}>No. Penawaran</SortTh>
                <SortTh tools={tools} col="customer_name" className={th}>Pelanggan</SortTh>
                <SortTh tools={tools} col="quote_date" className={th}>Tanggal</SortTh>
                <SortTh tools={tools} col="items" className={th}>Barang</SortTh>
                <SortTh tools={tools} col="status" className={th}>Status</SortTh>
                <th className={th}>Aksi</th>
              </tr>
            </thead>
            <tbody key={tools.rowsKey} className="ui-rows divide-y divide-gray-200 bg-white dark:divide-gray-700 dark:bg-gray-800">
              {tools.rows.map((q) => (
                <tr key={q.id} className="hover:bg-gray-50 dark:hover:bg-gray-700">
                  <td className="whitespace-nowrap px-6 py-4">
                    <button type="button" onClick={() => setSelectedQuotationId(q.id)} className="text-sm font-medium text-primary-700 hover:underline dark:text-primary-300">{q.quote_number}</button>
                    {q.created_by_name && <div className="text-xs text-gray-500 dark:text-gray-400">oleh {q.created_by_name}</div>}
                  </td>
                  <td className="px-6 py-4">
                    <div className="text-sm font-medium text-gray-900 dark:text-white">{q.customer_name}</div>
                    {q.attention && <div className="text-xs text-gray-500 dark:text-gray-400">{q.attention}</div>}
                  </td>
                  <td className="whitespace-nowrap px-6 py-4 text-sm text-gray-900 dark:text-white">{fmtDate(q.quote_date)}</td>
                  <td className="px-6 py-4 text-sm text-gray-700 dark:text-gray-300">
                    {q.items.slice(0, 2).map((n, i) => <div key={i}>{n}</div>)}
                    {q.items.length > 2 && <div className="text-xs text-gray-500 dark:text-gray-400">dan {q.items.length - 2} barang lainnya</div>}
                  </td>
                  <td className="whitespace-nowrap px-6 py-4">
                    <span className={`inline-flex items-center rounded-full px-2 py-1 text-xs font-medium ${getStatusColor(q.status)}`}>{STATUS_LABEL[q.status] || q.status}</span>
                  </td>
                  <td className="whitespace-nowrap px-6 py-4 text-sm font-medium">
                    <div className="flex items-center gap-3">
                      <button type="button" onClick={() => setSelectedQuotationId(q.id)} className="text-primary-700 hover:underline dark:text-primary-300">Buka / cetak</button>
                      {q.status !== 'converted' && <Link to={`/app/sales/quotations/${q.id}/edit`} className="text-gray-700 hover:underline dark:text-gray-300">Ubah</Link>}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {tools.rows.length === 0 && !loading && (
          <div className="py-12 text-center">
            <DocumentTextIcon className="mx-auto h-12 w-12 text-gray-400" />
            <h3 className="mt-2 text-sm font-medium text-gray-900 dark:text-white">{tools.total === 0 ? 'Belum ada penawaran' : 'Tidak ada penawaran yang cocok'}</h3>
            {tools.total === 0 && (
              <div className="mt-6">
                <Link to="/app/sales/quotations/new" className="btn-primary">
                  <PlusIcon className="mr-1.5 h-5 w-5" />
                  Penawaran Baru
                </Link>
              </div>
            )}
          </div>
        )}
      </div>

      {selectedQuotationId && (
        <QuotationDetailModal
          quotationId={selectedQuotationId}
          onClose={() => setSelectedQuotationId(null)}
          onChanged={loadQuotations}
          getStatusColor={getStatusColor}
        />
      )}
    </div>
  )
}

export default QuotationList
