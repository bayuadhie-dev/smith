import React, { useState, useEffect } from 'react'
import { useParams, useNavigate, Link } from 'react-router-dom'
import {
  PencilSquareIcon,
  ArrowLeftIcon,
  CheckCircleIcon,
  XCircleIcon,
  ClockIcon,
  ArrowPathIcon,
  DocumentTextIcon,
  CubeIcon
} from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import DocumentGenerateButton from '../../components/DocumentGenerateButton'
import { confirmDialog, showError } from '../../components/ui'
import NumberInput from '../../components/ui/NumberInput'
import { kembali } from '../../utils/kembali'

interface MaterialIssueItem {
  id: number
  line_number: number
  material_id: number
  material_code: string
  material_name: string
  description: string
  required_quantity: number
  /** Satuan yang dipilih saat mengisi (mis. ROL); required_quantity tetap satuan dasar. */
  entered_qty?: number | null
  entered_uom?: string | null
  required_date?: string | null
  specification?: string | null
  opening_balance?: number | null
  closing_balance?: number | null
  belum_diberikan?: number
  issued_quantity: number
  returned_quantity: number
  pending_quantity: number
  received_quantity: number | null
  receive_note: string | null
  reservation_status: string
  uom: string
  warehouse_location_id: number
  location_code: string
  batch_number: string
  status: string
  unit_cost: number
  total_cost: number
}

interface MaterialIssue {
  id: number
  issue_number: string
  work_order_id: number
  wo_number: string
  from_zone_name?: string | null
  to_zone_name?: string | null
  sales_order_id: number | null
  so_number: string | null
  production_plan_id: number | null
  plan_number: string | null
  trigger_source: string
  product_name: string
  issue_date: string
  required_date: string
  status: string
  priority: string
  issue_type: string
  department: string
  notes: string
  special_instructions: string
  requested_by: string
  approved_by: string
  issued_by: string
  approved_date: string
  issued_date: string
  /** Nomor Kirim Barang yang mengeluarkan barangnya (sejak tombol Keluarkan diganti). */
  issued_via?: string | null
  issued_via_date?: string | null
  received_confirmed_by: string | null
  received_confirmed_at: string | null
  /** Nomor Terima Barang yang menjadi konfirmasinya, bila lewat dokumen itu. */
  received_confirmed_via?: string | null
  items: MaterialIssueItem[]
}

const triggerSourceLabels: Record<string, string> = {
  manual: 'Manual',
  auto_reserve: 'Auto-Reserve',
}

const reservationStatusBadge = (status: string) => {
  switch (status) {
    case 'full':
      return <span className="px-2 py-0.5 rounded text-xs font-medium bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300">Full</span>
    case 'partial':
      return <span className="px-2 py-0.5 rounded text-xs font-medium bg-orange-100 text-orange-800 dark:bg-orange-900/30 dark:text-orange-300">Partial</span>
    case 'insufficient':
      return <span className="px-2 py-0.5 rounded text-xs font-medium bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-300">Insufficient</span>
    case 'none':
      return <span className="px-2 py-0.5 rounded text-xs font-medium bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300">-</span>
    default:
      return <span className="px-2 py-0.5 rounded text-xs font-medium bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300">{status || '-'}</span>
  }
}

const MaterialIssueDetail: React.FC = () => {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const [issue, setIssue] = useState<MaterialIssue | null>(null)
  const [loading, setLoading] = useState(true)
  const [actionLoading, setActionLoading] = useState(false)
  const [showReceiptModal, setShowReceiptModal] = useState(false)
  const [receiptQuantities, setReceiptQuantities] = useState<Record<number, string>>({})
  const [receiptNotes, setReceiptNotes] = useState<Record<number, string>>({})

  useEffect(() => {
    fetchIssue()
  }, [id])

  const fetchIssue = async () => {
    try {
      setLoading(true)
      const response = await axiosInstance.get(`/api/production/material-issues/${id}`)
      setIssue(response.data.material_issue)
    } catch (error) {
      console.error('Error fetching material issue:', error)
    } finally {
      setLoading(false)
    }
  }

  const handleApprove = async () => {
    if (!(await confirmDialog('Setujui pengeluaran material ini? Material akan di-reserve dari inventory.'))) return

    try {
      setActionLoading(true)
      await axiosInstance.put(`/api/production/material-issues/${id}/approve`)
      fetchIssue()
    } catch (error: any) {
      showError(error.response?.data?.message || 'Gagal menyetujui')
    } finally {
      setActionLoading(false)
    }
  }

  const handleCancel = async () => {
    if (!(await confirmDialog('Batalkan pengeluaran material ini?'))) return

    try {
      setActionLoading(true)
      await axiosInstance.put(`/api/production/material-issues/${id}/cancel`)
      fetchIssue()
    } catch (error: any) {
      showError(error.response?.data?.message || 'Gagal membatalkan')
    } finally {
      setActionLoading(false)
    }
  }

  const openReceiptModal = () => {
    if (!issue) return
    const qtys: Record<number, string> = {}
    const notes: Record<number, string> = {}
    issue.items.forEach((item) => {
      qtys[item.id] = item.received_quantity !== null ? String(item.received_quantity) : String(item.issued_quantity)
      notes[item.id] = item.receive_note || ''
    })
    setReceiptQuantities(qtys)
    setReceiptNotes(notes)
    setShowReceiptModal(true)
  }

  const handleConfirmReceipt = async () => {
    if (!issue) return
    try {
      setActionLoading(true)
      const items = issue.items.map((item) => ({
        item_id: item.id,
        received_quantity: Number(receiptQuantities[item.id] ?? item.issued_quantity),
        receive_note: receiptNotes[item.id] || undefined,
      }))
      await axiosInstance.put(`/api/production/material-issues/${id}/confirm-receipt`, { items })
      setShowReceiptModal(false)
      fetchIssue()
    } catch (error: any) {
      showError(error.response?.data?.message || 'Gagal konfirmasi penerimaan')
    } finally {
      setActionLoading(false)
    }
  }

  const getStatusBadge = (status: string) => {
    switch (status) {
      case 'pending':
        return (
          <span className="inline-flex items-center gap-1 px-3 py-1 rounded-full text-sm font-medium bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-300">
            <ClockIcon className="h-4 w-4" />
            Menunggu Persetujuan
          </span>
        )
      case 'approved':
        return (
          <span className="inline-flex items-center gap-1 px-3 py-1 rounded-full text-sm font-medium bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-300">
            <CheckCircleIcon className="h-4 w-4" />
            Disetujui - Siap Dikeluarkan
          </span>
        )
      case 'issued':
        return (
          <span className="inline-flex items-center gap-1 px-3 py-1 rounded-full text-sm font-medium bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300">
            <CheckCircleIcon className="h-4 w-4" />
            Sudah Dikeluarkan
          </span>
        )
      case 'partial':
        return (
          <span className="inline-flex items-center gap-1 px-3 py-1 rounded-full text-sm font-medium bg-orange-100 text-orange-800 dark:bg-orange-900/30 dark:text-orange-300">
            <ArrowPathIcon className="h-4 w-4" />
            Sebagian Dikeluarkan
          </span>
        )
      case 'cancelled':
        return (
          <span className="inline-flex items-center gap-1 px-3 py-1 rounded-full text-sm font-medium bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-300">
            <XCircleIcon className="h-4 w-4" />
            Dibatalkan
          </span>
        )
      default:
        return <span className="px-3 py-1 rounded-full text-sm font-medium bg-gray-100 dark:bg-gray-800 text-gray-800 dark:text-gray-100">{status}</span>
    }
  }

  const getItemStatusBadge = (status: string) => {
    switch (status) {
      case 'pending':
        return <span className="px-2 py-1 rounded text-xs font-medium bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-300">Pending</span>
      case 'issued':
        return <span className="px-2 py-1 rounded text-xs font-medium bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300">Issued</span>
      case 'partial':
        return <span className="px-2 py-1 rounded text-xs font-medium bg-orange-100 text-orange-800 dark:bg-orange-900/30 dark:text-orange-300">Partial</span>
      case 'returned':
        return <span className="px-2 py-1 rounded text-xs font-medium bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-300">Returned</span>
      default:
        return <span className="px-2 py-1 rounded text-xs font-medium bg-gray-100 dark:bg-gray-800 text-gray-800 dark:text-gray-100">{status}</span>
    }
  }

  if (loading) {
    return (
      <div className="p-6 flex items-center justify-center min-h-screen">
        <ArrowPathIcon className="h-8 w-8 animate-spin text-gray-400" />
      </div>
    )
  }

  if (!issue) {
    return (
      <div className="p-6">
        <div className="text-center py-12">
          <DocumentTextIcon className="h-12 w-12 mx-auto text-gray-300" />
          <p className="mt-2 text-gray-500 dark:text-gray-400">Data tidak ditemukan</p>
          <button onClick={() => kembali(navigate)} className="mt-4 btn btn-primary">
            Kembali
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="p-6">
      {/* Header */}
      <div className="flex items-center flex-wrap justify-between mb-6 gap-3">
        <div className="flex items-center gap-4 flex-wrap">
          <button onClick={() => kembali(navigate)} className="p-2 hover:bg-gray-100 dark:hover:bg-gray-700 dark:bg-gray-800 rounded-lg">
            <ArrowLeftIcon className="h-5 w-5" />
          </button>
          <div>
            <div className="fn-label mb-1.5">PRODUKSI · PERMINTAAN BARANG</div>
            <h1 className="text-[28px] font-semibold text-gray-900 dark:text-white tracking-tight leading-tight">{issue.issue_number}</h1>
            <p className="text-gray-600 dark:text-gray-300 flex items-center gap-2">
              Detail Pengeluaran Material
              <span className="px-2 py-0.5 rounded text-xs font-medium bg-indigo-100 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-300">
                {triggerSourceLabels[issue.trigger_source] || issue.trigger_source || 'Manual'}
              </span>
            </p>
            {(issue.so_number || issue.plan_number) && (
              <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
                {issue.so_number && (
                  <>Dari Sales Order: <Link to={`/app/sales/orders/${issue.sales_order_id}`} className="text-blue-600 hover:underline dark:text-blue-400">{issue.so_number}</Link></>
                )}
                {issue.plan_number && (
                  <>Dari Production Plan: <span className="font-medium">{issue.plan_number}</span></>
                )}
              </p>
            )}
          </div>
        </div>
        <div className="flex items-center gap-3">
          {getStatusBadge(issue.status)}
          {/* Di kepala, bukan di kartu Aksi: kartu itu hilang begitu
              statusnya 'issued'/'cancelled', padahal justru bon yang sudah
              selesai itu yang dicetak untuk diarsipkan. */}
          <DocumentGenerateButton transactionType="material_issue" transactionId={issue.id}
                                  transactionNumber={issue.issue_number} label="Cetak" />
        </div>
      </div>

      {/* Receipt confirmation banner */}
      {issue.status === 'issued' && (
        <div className={`card p-4 mb-6 ${issue.received_confirmed_at ? 'bg-green-50 border-green-200 dark:bg-green-900/20 dark:border-green-800' : 'bg-amber-50 border-amber-200 dark:bg-amber-900/20 dark:border-amber-800'}`}>
          <div className="flex items-center justify-between">
            <div>
              <h3 className={`font-medium ${issue.received_confirmed_at ? 'text-green-900 dark:text-green-200' : 'text-amber-900 dark:text-amber-200'}`}>
                {issue.received_confirmed_at ? 'Penerimaan Terkonfirmasi' : 'Menunggu Konfirmasi Diterima'}
              </h3>
              <p className={`text-sm ${issue.received_confirmed_at ? 'text-green-700 dark:text-green-300' : 'text-amber-700 dark:text-amber-300'}`}>
                {issue.received_confirmed_at
                  ? `${issue.received_confirmed_via ? `Diterima lewat ${issue.received_confirmed_via}` : 'Dikonfirmasi'} oleh ${issue.received_confirmed_by} pada ${new Date(issue.received_confirmed_at).toLocaleString('id-ID')}`
                  : 'Produksi belum melakukan checklist penerimaan fisik material ini.'}
              </p>
            </div>
            {!issue.received_confirmed_at && (
              <button onClick={openReceiptModal} className="btn btn-primary flex items-center gap-2">
                <CheckCircleIcon className="h-5 w-5" />
                Konfirmasi Diterima
              </button>
            )}
          </div>
        </div>
      )}

      {/* Bon harian: selama masih bertanggal hari ini, permintaan berikutnya
          dari mesin mana pun di area ini ditambahkan ke bon yang sama. */}
      {issue.status !== 'cancelled' && issue.issue_date
        && issue.issue_date.slice(0, 10) === new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10) && (
        <div className="card mb-4 flex flex-wrap items-center justify-between gap-3 p-4">
          <p className="text-sm text-gray-600 dark:text-gray-300">
            Bon hari ini masih terbuka. Permintaan berikutnya ditambahkan ke bon ini; besok otomatis bon baru.
          </p>
          <Link to={`/app/production/material-issues/new?tambah=${issue.id}`}
                className="btn btn-primary flex items-center gap-2">
            <PencilSquareIcon className="h-5 w-5" />
            Tambah permintaan
          </Link>
        </div>
      )}

      {/* Action Buttons */}
      {issue.status !== 'issued' && issue.status !== 'cancelled' && (
        <div className="card p-4 mb-6 bg-blue-50 border-blue-200 dark:bg-blue-900/20 dark:border-blue-800">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="font-medium text-blue-900 dark:text-blue-200">Aksi</h3>
              <p className="text-sm text-blue-700 dark:text-blue-300">
                {issue.status === 'pending' && 'Setujui untuk me-reserve material dari inventory'}
                {issue.status === 'approved' && 'Gudang menyerahkan bahannya lewat Kirim Barang ke Area Produksi; stok berkurang saat dikirim, bukan saat permintaan ini disetujui'}
                {issue.status === 'partial' && 'Sisa yang belum diserahkan dikirim gudang lewat Kirim Barang berikutnya'}
              </p>
            </div>
            <div className="flex gap-2 flex-wrap">
              {issue.status === 'pending' && (
                <>
                  <Link
                    to={`/app/production/material-issues/${issue.id}/edit`}
                    className="btn btn-secondary flex items-center gap-2"
                  >
                    <PencilSquareIcon className="h-5 w-5" />
                    Ubah
                  </Link>
                  <button
                    onClick={handleApprove}
                    disabled={actionLoading}
                    className="btn btn-primary flex items-center gap-2"
                  >
                    <CheckCircleIcon className="h-5 w-5" />
                    Setujui
                  </button>
                  <button
                    onClick={handleCancel}
                    disabled={actionLoading}
                    className="btn btn-danger flex items-center gap-2"
                  >
                    <XCircleIcon className="h-5 w-5" />
                    Batalkan
                  </button>
                </>
              )}
              {(issue.status === 'approved' || issue.status === 'partial') && (
                <>
                  <Link
                    to={`/app/warehouse/transfers/new?material_issue=${issue.id}`}
                    className="btn btn-primary flex items-center gap-2"
                  >
                    <CubeIcon className="h-5 w-5" />
                    Kirim Barang ke Area Produksi
                  </Link>
                  <button
                    onClick={handleCancel}
                    disabled={actionLoading}
                    className="btn btn-danger flex items-center gap-2"
                  >
                    <XCircleIcon className="h-5 w-5" />
                    Batalkan
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Info Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mb-6">
        {/* Issue Info */}
        <div className="card p-6">
          <h3 className="text-lg font-semibold mb-4">Informasi Issue</h3>
          <div className="space-y-3">
            <div className="flex justify-between">
              <span className="text-gray-600 dark:text-gray-300">No. Issue</span>
              <span className="font-medium">{issue.issue_number}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-gray-600 dark:text-gray-300">Gudang pengirim</span>
              <span className="font-medium">{issue.from_zone_name || '-'}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-gray-600 dark:text-gray-300">Gudang tujuan</span>
              <span className="font-medium">{issue.to_zone_name || '-'}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-gray-600 dark:text-gray-300">SPK</span>
              {issue.work_order_id ? (
                <Link to={`/app/production/work-orders/${issue.work_order_id}`} className="font-medium text-blue-600 hover:underline dark:text-blue-400">
                  {issue.wo_number}
                </Link>
              ) : (
                <span className="font-medium text-gray-400">tanpa SPK</span>
              )}
            </div>
            <div className="flex justify-between">
              <span className="text-gray-600 dark:text-gray-300">Produk</span>
              <span className="font-medium">{issue.product_name || '-'}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-gray-600 dark:text-gray-300">Tipe</span>
              <span className="font-medium capitalize">{issue.issue_type}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-gray-600 dark:text-gray-300">Prioritas</span>
              <span className="font-medium capitalize">{issue.priority}</span>
            </div>
          </div>
        </div>

        {/* Dates & Users */}
        <div className="card p-6">
          <h3 className="text-lg font-semibold mb-4">Tanggal & Pengguna</h3>
          <div className="space-y-3">
            <div className="flex justify-between">
              <span className="text-gray-600 dark:text-gray-300">Tanggal Issue</span>
              <span className="font-medium">
                {issue.issue_date ? new Date(issue.issue_date).toLocaleDateString('id-ID') : '-'}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-gray-600 dark:text-gray-300">Diminta oleh</span>
              <span className="font-medium">{issue.requested_by || '-'}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-gray-600 dark:text-gray-300">Disetujui oleh</span>
              <span className="font-medium">{issue.approved_by || '-'}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-gray-600 dark:text-gray-300">Tanggal Disetujui</span>
              <span className="font-medium">
                {issue.approved_date ? new Date(issue.approved_date).toLocaleDateString('id-ID') : '-'}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-gray-600 dark:text-gray-300">Dikeluarkan oleh</span>
              <span className="font-medium text-right">{issue.issued_by || issue.issued_via || '-'}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-gray-600 dark:text-gray-300">Tanggal Dikeluarkan</span>
              <span className="font-medium">
                {(issue.issued_date || issue.issued_via_date)
                  ? new Date((issue.issued_date || issue.issued_via_date) as string).toLocaleDateString('id-ID') : '-'}
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* Notes */}
      {(issue.notes || issue.special_instructions) && (
        <div className="card p-6 mb-6">
          <h3 className="text-lg font-semibold mb-4">Catatan</h3>
          {issue.notes && (
            <div className="mb-3">
              <p className="text-sm text-gray-600 dark:text-gray-300">Catatan:</p>
              <p className="text-gray-900 dark:text-white">{issue.notes}</p>
            </div>
          )}
          {issue.special_instructions && (
            <div>
              <p className="text-sm text-gray-600 dark:text-gray-300">Instruksi Khusus:</p>
              <p className="text-gray-900 dark:text-white">{issue.special_instructions}</p>
            </div>
          )}
        </div>
      )}

      {/* Items Table */}
      <div className="card overflow-hidden">
        <div className="px-6 py-4 border-b border-gray-200 dark:border-gray-700">
          <h3 className="text-lg font-semibold">Daftar Material ({issue.items.length} item)</h3>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
            <thead className="bg-gray-50 dark:bg-gray-900">
              <tr>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">#</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Material</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Spesifikasi</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Tgl Diminta</th>
                <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Jumlah Diminta</th>
                <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 dark:text-gray-400 uppercase" title="Stok gudang pengirim saat permintaan ini dibuat">Opening Balance</th>
                <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Jumlah Yang Dikeluarkan</th>
                <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Closing Balance</th>
                <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Jumlah Yang Belum Diberikan</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Reservasi</th>
                <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Diterima</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Status</th>
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {issue.items.map((item) => (
                <tr key={item.id} className="hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900">
                  <td className="px-4 py-3 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                    {item.line_number}
                  </td>
                  <td className="px-4 py-3">
                    <div>
                      <p className="font-medium text-gray-900 dark:text-white">{item.material_name}</p>
                      <p className="text-sm text-gray-500 dark:text-gray-400">{item.material_code}</p>
                      {item.batch_number && (
                        <p className="text-xs text-gray-400">Batch: {item.batch_number}</p>
                      )}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-sm text-gray-600 dark:text-gray-300">
                    {item.specification || <span className="text-gray-400">-</span>}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap text-sm text-gray-600 dark:text-gray-300">
                    {item.required_date
                      ? new Date(item.required_date).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' })
                      : <span className="text-gray-400">-</span>}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap text-right font-medium tabular-nums">
                    {item.entered_uom && item.entered_qty != null ? (<>
                      {item.entered_qty.toLocaleString('id-ID')} {item.entered_uom}
                      <span className="block text-[11px] font-normal text-gray-500 dark:text-gray-400">
                        = {item.required_quantity.toLocaleString('id-ID')} {item.uom}
                      </span>
                    </>) : <>{item.required_quantity.toLocaleString('id-ID')} {item.uom}</>}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap text-right tabular-nums text-gray-600 dark:text-gray-300">
                    {item.opening_balance === null || item.opening_balance === undefined
                      ? <span className="text-gray-400" title="Permintaan ini dibuat sebelum stok gudangnya ikut dicatat">-</span>
                      : item.opening_balance.toLocaleString('id-ID')}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap text-right font-medium tabular-nums text-green-600 dark:text-green-400">
                    {item.issued_quantity.toLocaleString('id-ID')} {item.uom}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap text-right tabular-nums text-gray-600 dark:text-gray-300">
                    {item.closing_balance === null || item.closing_balance === undefined
                      ? <span className="text-gray-400">-</span>
                      : item.closing_balance.toLocaleString('id-ID')}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap text-right font-medium tabular-nums text-orange-600 dark:text-orange-400">
                    {(item.belum_diberikan ?? item.pending_quantity).toLocaleString('id-ID')} {item.uom}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    {reservationStatusBadge(item.reservation_status)}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap text-right text-gray-700 dark:text-gray-300">
                    {item.received_quantity !== null ? `${item.received_quantity.toLocaleString()} ${item.uom}` : '-'}
                    {item.receive_note && (
                      <p className="text-xs text-gray-400">{item.receive_note}</p>
                    )}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    {getItemStatusBadge(item.status)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Receipt Confirmation Modal */}
      {showReceiptModal && issue && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4">
          <div className="bg-white dark:bg-gray-800 rounded-lg shadow-xl max-w-2xl w-full max-h-[85vh] overflow-y-auto">
            <div className="px-6 py-4 border-b border-gray-200 dark:border-gray-700">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Konfirmasi Diterima</h3>
              <p className="text-sm text-gray-500 dark:text-gray-400">Isi jumlah yang benar-benar diterima per item, dan catatan kalau ada selisih.</p>
            </div>
            <div className="p-6 space-y-4">
              {issue.items.map((item) => (
                <div key={item.id} className="border border-gray-200 dark:border-gray-700 rounded-lg p-3">
                  <div className="flex items-center justify-between mb-2">
                    <span className="font-medium text-gray-900 dark:text-white">{item.material_name}</span>
                    <span className="text-sm text-gray-500 dark:text-gray-400">Dikeluarkan: {item.issued_quantity} {item.uom}</span>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs text-gray-500 mb-1 dark:text-gray-400">Jumlah Diterima</label>
                      <NumberInput
                        step="0.01"
                        value={receiptQuantities[item.id] ?? ''}
                        onChange={(e) => setReceiptQuantities((prev) => ({ ...prev, [item.id]: e.target.value }))}
                        className="w-full px-2 py-1 border border-gray-300 dark:border-gray-600 rounded text-sm"
                      />
                    </div>
                    <div>
                      <label className="block text-xs text-gray-500 mb-1 dark:text-gray-400">Catatan (kalau beda)</label>
                      <input
                        type="text"
                        value={receiptNotes[item.id] ?? ''}
                        onChange={(e) => setReceiptNotes((prev) => ({ ...prev, [item.id]: e.target.value }))}
                        className="w-full px-2 py-1 border border-gray-300 dark:border-gray-600 rounded text-sm"
                        placeholder="mis. 2 pcs rusak"
                      />
                    </div>
                  </div>
                </div>
              ))}
            </div>
            <div className="px-6 py-4 border-t border-gray-200 dark:border-gray-700 flex justify-end gap-3 flex-wrap">
              <button onClick={() => setShowReceiptModal(false)} className="btn btn-secondary">Batal</button>
              <button onClick={handleConfirmReceipt} disabled={actionLoading} className="btn btn-primary">
                {actionLoading ? 'Menyimpan...' : 'Simpan Konfirmasi'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default MaterialIssueDetail
