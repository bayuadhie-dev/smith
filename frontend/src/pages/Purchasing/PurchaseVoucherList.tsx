import React, { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import toast from 'react-hot-toast'
import { PlusIcon, ReceiptPercentIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import LoadingSpinner from '../../components/Common/LoadingSpinner'
import { confirmDialog } from '../../components/ui/ConfirmDialog'
import { useListTools, type ListColumn } from '../../hooks/useListTools'
import { ListToolbar, SortTh } from '../../components/ui/ListTools'

interface AkunRef { id: number; code: string; name: string }
interface BonRow {
  id: number
  number: string
  voucher_date: string
  source_type: string
  supplier_name: string | null
  source_name: string | null
  payment_method: string
  bank_account: AkunRef | null
  credit_account: AkunRef | null
  reference_number: string | null
  notes: string | null
  total_amount: number
  status: string
  journal_number: string | null
  created_by_name: string | null
  cancel_reason: string | null
}

const money = (n: number) => `Rp ${Number(n || 0).toLocaleString('id-ID', { maximumFractionDigits: 2 })}`
const tanggal = (s: string) => new Date(s).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' })

const SUMBER: Record<string, string> = {
  supplier: 'Pemasok', online: 'Online / e-commerce', toko: 'Toko / pasar', lainnya: 'Lainnya',
}
const BAYAR: Record<string, string> = {
  kas_bank: 'Kas/bank', talangan_karyawan: 'Ditalangi karyawan',
  hutang_pemasok: 'Hutang pemasok', kas_kecil: 'Kas kecil',
}

const beliDi = (r: BonRow) => r.source_name || r.supplier_name || SUMBER[r.source_type] || r.source_type

const COLUMNS: ListColumn<BonRow>[] = [
  { key: 'number', label: 'No. Bon', value: (r) => r.number },
  { key: 'voucher_date', label: 'Tanggal', type: 'date', value: (r) => r.voucher_date },
  { key: 'beli_di', label: 'Beli di', value: (r) => beliDi(r) },
  { key: 'source_type', label: 'Jenis sumber', value: (r) => SUMBER[r.source_type] || r.source_type },
  { key: 'payment_method', label: 'Dibayar dengan', value: (r) => BAYAR[r.payment_method] || r.payment_method },
  { key: 'total_amount', label: 'Nilai', type: 'number', value: (r) => r.total_amount },
  { key: 'reference_number', label: 'No. Nota', value: (r) => r.reference_number || '' },
  { key: 'notes', label: 'Keterangan', value: (r) => r.notes || '' },
  { key: 'journal_number', label: 'No. Jurnal', value: (r) => r.journal_number || '' },
  { key: 'status', label: 'Status', value: (r) => r.status,
    exportValue: (r) => (r.status === 'cancelled' ? 'Dibatalkan' : 'Terjurnal') },
]

export default function PurchaseVoucherList() {
  const [rows, setRows] = useState<BonRow[]>([])
  const [loading, setLoading] = useState(true)
  const [open, setOpen] = useState<number | null>(null)
  const [detail, setDetail] = useState<Record<number, any>>({})

  const load = useCallback(() => {
    setLoading(true)
    axiosInstance.get('/api/purchase-vouchers')
      .then((r) => setRows(r.data?.vouchers || []))
      .catch(() => toast.error('Gagal memuat daftar bon pembelian'))
      .finally(() => setLoading(false))
  }, [])
  useEffect(() => { load() }, [load])

  const tools = useListTools<BonRow>(rows, COLUMNS, {
    filename: 'Bon_Pembelian_Barang',
    initialSort: { key: 'voucher_date', dir: 'desc' },
    dateColumn: 'voucher_date',
  })

  const lihat = async (id: number) => {
    setOpen(open === id ? null : id)
    if (detail[id]) return
    try {
      const r = await axiosInstance.get(`/api/purchase-vouchers/${id}`)
      setDetail((p) => ({ ...p, [id]: r.data }))
    } catch {
      toast.error('Gagal memuat rincian bon')
    }
  }

  const batalkan = async (row: BonRow) => {
    const ok = await confirmDialog(
      `Batalkan bon ${row.number} senilai ${money(row.total_amount)}? Jurnalnya dibalik dan stok yang masuk ` +
      'dari bon ini dikeluarkan kembali.',
      { title: 'Batalkan bon pembelian', confirmText: 'Batalkan bon' },
    )
    if (!ok) return
    try {
      await axiosInstance.post(`/api/purchase-vouchers/${row.id}/cancel`, {})
      toast.success(`Bon ${row.number} dibatalkan`)
      setDetail((p) => { const q = { ...p }; delete q[row.id]; return q })
      load()
    } catch (err: any) {
      toast.error(err.response?.data?.error || 'Gagal membatalkan bon')
    }
  }

  if (loading) return <LoadingSpinner />

  return (
    <div className="space-y-6 p-4 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="fn-label mb-1.5">PEMBELIAN · BON</div>
          <h1 className="flex items-center gap-2 text-xl font-semibold tracking-tight leading-tight text-gray-900 dark:text-white sm:text-[28px]">
            <ReceiptPercentIcon className="h-6 w-6" aria-hidden="true" />
            Bon Pembelian Barang
          </h1>
          <p className="mt-1 text-sm text-gray-600 dark:text-gray-300">
            Belanja kecil di luar jalur PO → Penerimaan → Faktur: barang boleh diketik bebas seperti di nota,
            atau dipilih dari daftar supaya stoknya ikut bertambah.
          </p>
        </div>
        <Link to="/app/purchasing/bon-pembelian/new" className="btn-primary shrink-0">
          <PlusIcon className="mr-1.5 h-5 w-5" aria-hidden="true" />
          Bon Baru
        </Link>
      </div>

      <div className="card space-y-4 p-4 sm:p-6">
        <ListToolbar tools={tools} placeholder="Cari nomor, toko, barang, keterangan" />
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="bg-gray-50 text-xs uppercase text-gray-500 dark:bg-gray-900 dark:text-gray-400">
              <tr>
                <SortTh tools={tools} col="number" className="px-3 py-2 text-left">No. Bon</SortTh>
                <SortTh tools={tools} col="voucher_date" className="px-3 py-2 text-left">Tanggal</SortTh>
                <SortTh tools={tools} col="beli_di" className="px-3 py-2 text-left">Beli di</SortTh>
                <SortTh tools={tools} col="payment_method" className="px-3 py-2 text-left">Dibayar dengan</SortTh>
                <SortTh tools={tools} col="total_amount" align="right" className="px-3 py-2 text-right">Nilai</SortTh>
                <SortTh tools={tools} col="status" className="px-3 py-2 text-left">Status</SortTh>
                <th className="px-3 py-2 text-right">Aksi</th>
              </tr>
            </thead>
            <tbody key={tools.rowsKey} className="ui-rows divide-y divide-gray-200 dark:divide-gray-700">
              {tools.rows.map((r) => (
                <React.Fragment key={r.id}>
                  <tr className={r.status === 'cancelled' ? 'text-gray-400 line-through dark:text-gray-500' : ''}>
                    <td className="px-3 py-2 font-medium">{r.number}</td>
                    <td className="px-3 py-2">{tanggal(r.voucher_date)}</td>
                    <td className="px-3 py-2">
                      {beliDi(r)}
                      <div className="text-xs text-gray-500 dark:text-gray-400">{SUMBER[r.source_type] || r.source_type}</div>
                    </td>
                    <td className="px-3 py-2">
                      {BAYAR[r.payment_method] || r.payment_method}
                      {r.bank_account && <div className="text-xs text-gray-500 dark:text-gray-400">{r.bank_account.code} {r.bank_account.name}</div>}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">{money(r.total_amount)}</td>
                    <td className="px-3 py-2">
                      {r.status === 'cancelled'
                        ? <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-600 dark:bg-gray-700 dark:text-gray-300">Dibatalkan</span>
                        : <span className="rounded-full bg-primary-50 px-2 py-0.5 text-xs text-primary-700 dark:bg-primary-900/30 dark:text-primary-300">Terjurnal</span>}
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex flex-wrap justify-end gap-2">
                        <button type="button" onClick={() => lihat(r.id)}
                                className="text-xs font-medium text-primary-700 hover:underline dark:text-primary-300">
                          {open === r.id ? 'Tutup rincian' : 'Lihat rincian'}
                        </button>
                        {r.status !== 'cancelled' && (
                          <button type="button" onClick={() => batalkan(r)}
                                  className="text-xs font-medium text-red-600 hover:underline dark:text-red-400">
                            Batalkan
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                  {open === r.id && (
                    <tr className="bg-gray-50 dark:bg-gray-900/50">
                      <td colSpan={7} className="px-3 py-3">
                        <p className="mb-2 text-xs text-gray-500 dark:text-gray-400">
                          Jurnal {r.journal_number || '-'}
                          {r.reference_number ? ` · nota ${r.reference_number}` : ''}
                          {r.notes ? ` · ${r.notes}` : ''}
                          {r.created_by_name ? ` · dicatat oleh ${r.created_by_name}` : ''}
                          {r.cancel_reason ? ` · alasan batal: ${r.cancel_reason}` : ''}
                        </p>
                        <div className="overflow-x-auto">
                          <table className="min-w-full text-xs">
                            <thead className="text-left uppercase text-gray-500 dark:text-gray-400">
                              <tr>
                                <th className="px-2 py-1">Barang</th>
                                <th className="px-2 py-1 text-right">Jumlah</th>
                                <th className="px-2 py-1 text-right">Harga satuan</th>
                                <th className="px-2 py-1 text-right">Jumlah harga</th>
                                <th className="px-2 py-1">Masuk stok / akun</th>
                                <th className="px-2 py-1">Keterangan</th>
                              </tr>
                            </thead>
                            <tbody>
                              {(detail[r.id]?.items || []).map((it: any) => (
                                <tr key={it.id}>
                                  <td className="px-2 py-1">
                                    {it.item_code ? `${it.item_code} - ` : ''}{it.item_name}
                                    {!it.item_code && <span className="ml-2 text-[10px] text-gray-400">ketik bebas</span>}
                                  </td>
                                  <td className="px-2 py-1 text-right tabular-nums">
                                    {Number(it.quantity).toLocaleString('id-ID')} {it.uom || ''}
                                  </td>
                                  <td className="px-2 py-1 text-right tabular-nums">{money(it.unit_price)}</td>
                                  <td className="px-2 py-1 text-right tabular-nums">{money(it.total_price)}</td>
                                  <td className="px-2 py-1">
                                    {it.masuk_stok
                                      ? <span className="rounded-full bg-primary-50 px-2 py-0.5 text-[10px] text-primary-700 dark:bg-primary-900/30 dark:text-primary-300">masuk stok</span>
                                      : (it.account_label || 'jadi biaya')}
                                  </td>
                                  <td className="px-2 py-1">{it.notes || '-'}</td>
                                </tr>
                              ))}
                              {!detail[r.id] && (
                                <tr><td colSpan={6} className="px-2 py-2 text-gray-500 dark:text-gray-400">Memuat rincian…</td></tr>
                              )}
                            </tbody>
                          </table>
                        </div>
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              ))}
              {tools.rows.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-3 py-10 text-center text-gray-500 dark:text-gray-400">
                    Belum ada bon pembelian pada periode ini.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
