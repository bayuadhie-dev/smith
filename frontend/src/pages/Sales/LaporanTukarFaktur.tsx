import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowDownTrayIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import LoadingSpinner from '../../components/Common/LoadingSpinner'
import { PageHeader } from '../../components/ui/PageKit'
import { showError } from '../../components/ui'

/** Invoice penjualan yang sudah dan belum ditukar faktur. Aturannya di
 *  backend/utils/tukar_faktur.py. */

interface Baris {
  invoice_id: number; invoice_number: string; is_down_payment: boolean; invoice_date: string; customer_name: string; customer_po_number: string
  exchanged: boolean; days_waiting: number | null; customer_received_date: string | null; bpb_number: string | null; bpb_date: string | null
  due_date: string | null; due_date_received: string | null; total_amount?: number; balance_amount?: number
}
interface Jumlah { invoices: number; total_amount?: number; balance_amount?: number }
interface Data { rows: Baris[]; summary: { belum: Jumlah; sudah: Jumlah } }

const rp = (n?: number) => (n === undefined ? '-' : `Rp ${n.toLocaleString('id-ID', { maximumFractionDigits: 0 })}`)
const tgl = (s: string | null) => (s ? new Date(`${s}T00:00:00`).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' }) : '-')
const TH = 'px-3 py-2 text-xs font-medium uppercase text-gray-500 dark:text-gray-400'
const LABEL = 'mb-1 block text-sm text-gray-600 dark:text-gray-300'

export default function LaporanTukarFaktur() {
  const [status, setStatus] = useState('belum')
  const [dari, setDari] = useState('')
  const [sampai, setSampai] = useState('')
  const [data, setData] = useState<Data | null>(null)
  const [memuat, setMemuat] = useState(true)
  const [mengunduh, setMengunduh] = useState(false)
  const params = { status, dari: dari || undefined, sampai: sampai || undefined }

  useEffect(() => {
    let batal = false
    setMemuat(true)
    axiosInstance.get('/api/finance/laporan-tukar-faktur', { params: { status, dari: dari || undefined, sampai: sampai || undefined } })
      .then((r) => { if (!batal) setData(r.data) })
      .catch((e) => { if (!batal) { setData(null); showError(e.response?.data?.error || 'Laporan gagal dimuat') } })
      .finally(() => { if (!batal) setMemuat(false) })
    return () => { batal = true }
  }, [status, dari, sampai])

  const unduh = async () => {
    setMengunduh(true)
    try {
      const r = await axiosInstance.get('/api/finance/laporan-tukar-faktur', { params: { ...params, format: 'xlsx' }, responseType: 'blob', timeout: 60000 })
      const url = URL.createObjectURL(r.data)
      const a = document.createElement('a')
      a.href = url
      a.download = `tukar-faktur-${status}.xlsx`
      a.click()
      URL.revokeObjectURL(url)
    } catch {
      showError('Excel gagal diunduh')
    } finally {
      setMengunduh(false)
    }
  }

  return (
    <div className="space-y-6 p-6">
      <PageHeader eyebrow="PENJUALAN · FAKTUR" title="Tukar Faktur"
        subtitle="Invoice yang sudah dan belum ditukar faktur, dalam Rupiah. Tanggalnya diisi dari halaman detail invoice."
        actions={<button type="button" className="btn-secondary disabled:opacity-50" disabled={mengunduh || !data} onClick={unduh}><ArrowDownTrayIcon className="mr-1.5 h-4 w-4" />{mengunduh ? 'Mengunduh...' : 'Unduh Excel'}</button>} />

      <div className="flex flex-wrap items-end gap-3">
        <div>
          <label htmlFor="status" className={LABEL}>Status</label>
          <select id="status" className="input-field" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="belum">Belum tukar faktur</option><option value="sudah">Sudah tukar faktur</option><option value="semua">Semua</option>
          </select>
        </div>
        <div><label htmlFor="dari" className={LABEL}>Tanggal invoice dari</label><input id="dari" type="date" className="input-field" value={dari} onChange={(e) => setDari(e.target.value)} /></div>
        <div><label htmlFor="sampai" className={LABEL}>Sampai</label><input id="sampai" type="date" className="input-field" value={sampai} onChange={(e) => setSampai(e.target.value)} /></div>
      </div>

      {memuat && !data ? <LoadingSpinner /> : data && (
        <>
          <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {([['Belum tukar faktur', data.summary.belum], ['Sudah tukar faktur', data.summary.sudah]] as [string, Jumlah][]).map(([l, j]) => (
              <div key={l} className="card p-4">
                <dt className="text-sm text-gray-500 dark:text-gray-400">{l}</dt>
                <dd className="mt-1 text-xl font-semibold tabular-nums text-gray-900 dark:text-white">{j.invoices} invoice</dd>
                <dd className="text-sm tabular-nums text-gray-600 dark:text-gray-300">Sisa tagihan {rp(j.balance_amount)}</dd>
              </div>
            ))}
          </dl>
          <div className={`card overflow-x-auto ${memuat ? 'opacity-60' : ''}`}>
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 dark:bg-gray-900">
                <tr>
                  <th className={`${TH} text-left`}>Invoice</th><th className={`${TH} text-left`}>Pelanggan</th><th className={`${TH} text-left`}>Tukar Faktur</th>
                  <th className={`${TH} text-left`}>BPB</th><th className={`${TH} text-left`}>Jatuh Tempo (tgl invoice)</th><th className={`${TH} text-left`}>Jatuh Tempo (tgl terima)</th>
                  <th className={`${TH} text-right`}>Total</th><th className={`${TH} text-right`}>Sisa</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                {data.rows.length === 0 && <tr><td colSpan={8} className="px-3 py-6 text-center text-gray-500 dark:text-gray-400">Tidak ada invoice untuk pilihan ini.</td></tr>}
                {data.rows.map((b) => (
                  <tr key={b.invoice_id} className="text-gray-800 dark:text-gray-200">
                    <td className="whitespace-nowrap px-3 py-2">
                      <Link className="text-primary-700 hover:underline dark:text-primary-300" to={`/app/sales/invoices/${b.invoice_id}`}>{b.invoice_number}</Link>
                      <span className="block text-xs text-gray-500 dark:text-gray-400">{tgl(b.invoice_date)}{b.is_down_payment ? ' · uang muka' : ''}</span>
                    </td>
                    <td className="px-3 py-2">{b.customer_name || '-'}{b.customer_po_number && <span className="block text-xs text-gray-500 dark:text-gray-400">PO {b.customer_po_number}</span>}</td>
                    <td className="whitespace-nowrap px-3 py-2">{b.exchanged ? tgl(b.customer_received_date) : <span className="text-amber-700 dark:text-amber-300">Belum, {b.days_waiting} hari</span>}</td>
                    <td className="px-3 py-2">{b.bpb_number || '-'}{b.bpb_date && <span className="block text-xs text-gray-500 dark:text-gray-400">{tgl(b.bpb_date)}</span>}</td>
                    <td className="whitespace-nowrap px-3 py-2">{tgl(b.due_date)}</td>
                    <td className="whitespace-nowrap px-3 py-2">{tgl(b.due_date_received)}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{rp(b.total_amount)}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{rp(b.balance_amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}
