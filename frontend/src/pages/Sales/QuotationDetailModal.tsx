import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { PencilIcon, XMarkIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import DocumentGenerateButton from '../../components/DocumentGenerateButton'
import NumberInput from '../../components/ui/NumberInput'
import { showError, showSuccess } from '../../components/ui'

interface Barang { id: number; product_id: number | null; product_name: string | null; description: string | null; composition: string | null; uom: string; unit_price: number }
interface Penawaran {
  id: number; quote_number: string; customer_name: string | null; attention: string | null; quote_date: string | null; status: string; notes: string | null
  signer_name: string | null; signer_title: string | null; approver_name: string | null; approver_title: string | null
  converted_to_order_id: number | null; converted_to_order_number: string | null; items: Barang[]
}

interface Props { quotationId: number; onClose: () => void; onChanged: () => void; getStatusColor: (s: string) => string; langsungSO?: boolean }

const STATUS: Record<string, string> = { draft: 'Draft', sent: 'Terkirim', accepted: 'Diterima', rejected: 'Ditolak', converted: 'Jadi SO' }
const rupiah = (n: number) => `Rp ${n.toLocaleString('id-ID', { maximumFractionDigits: 2 })}`

export default function QuotationDetailModal({ quotationId, onClose, onChanged, getStatusColor, langsungSO }: Props) {
  const navigate = useNavigate()
  const [q, setQ] = useState<Penawaran | null>(null)
  const [gagal, setGagal] = useState(false)
  const [sibuk, setSibuk] = useState(false)
  const [qty, setQty] = useState<Record<number, string> | null>(langsungSO ? {} : null)      // terisi = sedang menjadikan SO

  const muat = useCallback(() =>
    axiosInstance.get(`/api/sales/quotations/${quotationId}`).then((r) => setQ(r.data.quotation)).catch(() => setGagal(true)), [quotationId])
  useEffect(() => { muat() }, [muat])

  const ubahStatus = async (status: string) => {
    setSibuk(true)
    try {
      await axiosInstance.put(`/api/sales/quotations/${quotationId}`, { status })
      await muat()
      onChanged()
    } catch (e: any) {
      showError(e.response?.data?.error || 'Status gagal diubah')
    } finally {
      setSibuk(false)
    }
  }

  const jadikanSO = async () => {
    setSibuk(true)
    try {
      const r = await axiosInstance.post(`/api/sales/quotations/${quotationId}/convert`, {
        items: Object.entries(qty || {}).map(([id, n]) => ({ id: Number(id), quantity: n || 0 })),
      })
      showSuccess(`${r.data.order_number} dibuat sebagai draft. Periksa qty, satuan, dan tanggalnya.`)
      onChanged()
      onClose()
      navigate(`/app/sales/orders/${r.data.order_id}`)
    } catch (e: any) {
      showError(e.response?.data?.error || 'SO gagal dibuat')
    } finally {
      setSibuk(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black bg-opacity-50 p-4" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-label="Detail penawaran" className="max-h-[85vh] w-full max-w-3xl overflow-y-auto rounded-lg bg-white shadow-xl dark:bg-gray-800" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-gray-700">
          <div className="flex items-center gap-3">
            <h2 className="text-lg font-semibold text-gray-900 dark:text-white">{q?.quote_number || 'Penawaran'}</h2>
            {q && <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${getStatusColor(q.status)}`}>{STATUS[q.status] || q.status}</span>}
          </div>
          <button type="button" onClick={onClose} aria-label="Tutup" className="p-1 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"><XMarkIcon className="h-5 w-5" /></button>
        </div>

        {!q ? (
          <p className={`p-10 text-center text-sm ${gagal ? 'text-red-600 dark:text-red-400' : 'text-gray-500'}`}>{gagal ? 'Penawaran gagal dimuat.' : 'Memuat...'}</p>
        ) : (
          <div className="space-y-5 p-6 text-sm text-gray-900 dark:text-white">
            <dl className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div><dt className="text-gray-500 dark:text-gray-400">Pelanggan</dt><dd className="font-medium">{q.customer_name || '-'}</dd></div>
              <div><dt className="text-gray-500 dark:text-gray-400">Attn</dt><dd className="font-medium">{q.attention || '-'}</dd></div>
              <div><dt className="text-gray-500 dark:text-gray-400">Tanggal</dt><dd className="font-medium">{q.quote_date ? new Date(q.quote_date).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' }) : '-'}</dd></div>
            </dl>

            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
                <thead className="bg-gray-50 text-left text-xs uppercase text-gray-500 dark:bg-gray-900 dark:text-gray-400">
                  <tr><th className="px-3 py-2">Barang</th><th className="px-3 py-2">Komposisi</th><th className="px-3 py-2 text-right">Harga</th>{qty && <th className="px-3 py-2">Qty dipesan</th>}</tr>
                </thead>
                <tbody className="divide-y divide-gray-200 align-top dark:divide-gray-700">
                  {q.items.map((i) => (
                    <tr key={i.id}>
                      <td className="px-3 py-2">{i.description || i.product_name}{!i.product_id && <span className="block text-xs text-amber-700 dark:text-amber-300">Belum ada di ERP</span>}</td>
                      <td className="whitespace-pre-line px-3 py-2 text-gray-600 dark:text-gray-300">{i.composition || '-'}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{rupiah(i.unit_price)} / {i.uom.toLowerCase()}</td>
                      {qty && (
                        <td className="px-3 py-2">
                          {i.product_id
                            ? <NumberInput min="0" decimals={2} aria-label={`Qty ${i.description}`} value={qty[i.id] || ''} onChange={(e) => setQty((s) => ({ ...s, [i.id]: e.target.value }))} className="input w-32" placeholder={i.uom} />
                            : '-'}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {q.notes && <div><p className="text-gray-500 dark:text-gray-400">Note</p><p className="whitespace-pre-line">{q.notes}</p></div>}
            <p className="text-gray-500 dark:text-gray-400">Tanda tangan: {[q.signer_name, q.approver_name].filter(Boolean).join(' dan ') || 'belum diisi'}</p>
            {q.converted_to_order_id && (
              <p>Sudah jadi <button type="button" className="text-primary-700 hover:underline dark:text-primary-300" onClick={() => { onClose(); navigate(`/app/sales/orders/${q.converted_to_order_id}`) }}>{q.converted_to_order_number}</button></p>
            )}

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-gray-200 pt-4 dark:border-gray-700">
              <DocumentGenerateButton transactionType="quotation" transactionId={q.id} transactionNumber={q.quote_number} label="Cetak Penawaran" />
              {q.status !== 'converted' && (
                <div className="flex flex-wrap items-center gap-3">
                  {qty ? (
                    <>
                      <button type="button" onClick={() => setQty(null)} disabled={sibuk} className="btn-secondary">Batal</button>
                      <button type="button" onClick={jadikanSO} disabled={sibuk} className="btn-primary disabled:opacity-50">{sibuk ? 'Membuat...' : 'Buat SO draft'}</button>
                    </>
                  ) : (
                    <>
                      <select aria-label="Status penawaran" value={q.status} disabled={sibuk} onChange={(e) => ubahStatus(e.target.value)} className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800">
                        {['draft', 'sent', 'accepted', 'rejected'].map((s) => <option key={s} value={s}>{STATUS[s]}</option>)}
                      </select>
                      <button type="button" onClick={() => navigate(`/app/sales/quotations/${q.id}/edit`)} className="btn-secondary"><PencilIcon className="mr-1.5 h-4 w-4" /> Ubah</button>
                      {q.status === 'accepted' && <button type="button" onClick={() => setQty({})} className="btn-primary">Jadikan SO</button>}
                    </>
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
