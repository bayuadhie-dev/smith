import { Fragment, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowDownTrayIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import LoadingSpinner from '../../components/Common/LoadingSpinner'
import { PageHeader } from '../../components/ui/PageKit'
import { showError } from '../../components/ui'

/** PPN Keluaran dan Masukan per faktur, dipecah per tarif (Pak Giwa, 2026-12-17).
 *  Aturan tanggal & angkanya di backend/utils/faktur_pajak.py. */

interface Baris {
  invoice_id: number; jenis: 'sales' | 'purchase'; keterangan_pajak: string; tanggal: string; nomor_transaksi: string
  pihak: string; npwp: string; nomor_faktur_pajak: string; tanggal_faktur_pajak: string | null; tarif: number
  subtotal: number; dpp: number; ppn: number; total: number; status: string
}
interface Kelompok { keterangan_pajak: string; baris: Baris[]; jumlah: { subtotal: number; dpp: number; ppn: number; total: number }; belum_bernomor: number }
interface Data { kelompok: Kelompok[]; ppn_keluaran: number; ppn_masukan: number; selisih: number }

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const rp = (n: number) => n.toLocaleString('id-ID', { maximumFractionDigits: 0 })
const tgl = (s: string | null) => (s ? new Date(`${s}T00:00:00`).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' }) : '-')
const TH = 'px-3 py-2 text-xs font-medium uppercase text-gray-500 dark:text-gray-400'

export default function LaporanPPN() {
  const kini = new Date()
  const [dari, setDari] = useState(iso(new Date(kini.getFullYear(), kini.getMonth(), 1)))
  const [sampai, setSampai] = useState(iso(new Date(kini.getFullYear(), kini.getMonth() + 1, 0)))
  const [data, setData] = useState<Data | null>(null)
  const [memuat, setMemuat] = useState(true)
  const [mengunduh, setMengunduh] = useState(false)

  useEffect(() => {
    if (!dari || !sampai) return
    let batal = false
    setMemuat(true)
    axiosInstance.get('/api/finance/laporan-ppn', { params: { dari, sampai } })
      .then((r) => { if (!batal) setData(r.data) })
      .catch((e) => { if (!batal) { setData(null); showError(e.response?.data?.error || 'Laporan gagal dimuat') } })
      .finally(() => { if (!batal) setMemuat(false) })
    return () => { batal = true }
  }, [dari, sampai])

  const unduh = async () => {
    setMengunduh(true)
    try {
      const r = await axiosInstance.get('/api/finance/laporan-ppn', { params: { dari, sampai, format: 'xlsx' }, responseType: 'blob', timeout: 60000 })
      const url = URL.createObjectURL(r.data)
      const a = document.createElement('a')
      a.href = url
      a.download = `laporan-ppn-${dari}-${sampai}.xlsx`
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
      <PageHeader eyebrow="AKUNTANSI · PAJAK" title="Laporan PPN Masukan dan Keluaran"
        subtitle="Per faktur, dalam Rupiah. Tanggalnya tanggal faktur pajak, atau tanggal transaksi kalau nomor faktur pajaknya belum diisi."
        actions={<button type="button" className="btn-secondary disabled:opacity-50" disabled={mengunduh || !data} onClick={unduh}><ArrowDownTrayIcon className="mr-1.5 h-4 w-4" />{mengunduh ? 'Mengunduh...' : 'Unduh Excel'}</button>} />

      <div className="flex flex-wrap items-end gap-3">
        <div><label htmlFor="dari" className="mb-1 block text-sm text-gray-600 dark:text-gray-300">Dari</label><input id="dari" type="date" className="input-field" value={dari} onChange={(e) => setDari(e.target.value)} /></div>
        <div><label htmlFor="sampai" className="mb-1 block text-sm text-gray-600 dark:text-gray-300">Sampai</label><input id="sampai" type="date" className="input-field" value={sampai} onChange={(e) => setSampai(e.target.value)} /></div>
      </div>

      {memuat && !data ? <LoadingSpinner /> : data && (
        <>
          <dl className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            {[['PPN Keluaran', data.ppn_keluaran], ['PPN Masukan', data.ppn_masukan], [data.selisih >= 0 ? 'Kurang bayar (Keluaran − Masukan)' : 'Lebih bayar (Keluaran − Masukan)', data.selisih]].map(([l, v]) => (
              <div key={l as string} className="card p-4"><dt className="text-sm text-gray-500 dark:text-gray-400">{l}</dt><dd className="mt-1 text-xl font-semibold tabular-nums text-gray-900 dark:text-white">Rp {rp(v as number)}</dd></div>
            ))}
          </dl>

          <div className={`card overflow-x-auto ${memuat ? 'opacity-60' : ''}`}>
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 dark:bg-gray-900">
                <tr>
                  <th className={`${TH} text-left`}>Tanggal</th><th className={`${TH} text-left`}>Nomor Transaksi</th><th className={`${TH} text-left`}>Pelanggan / Pemasok</th>
                  <th className={`${TH} text-left`}>No. Faktur Pajak</th><th className={`${TH} text-right`}>Tarif</th><th className={`${TH} text-right`}>DPP</th>
                  <th className={`${TH} text-right`}>PPN</th><th className={`${TH} text-right`}>Total</th><th className={`${TH} text-left`}>Keterangan</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                {data.kelompok.map((g) => (
                  <Fragment key={g.keterangan_pajak}>
                    <tr className="bg-gray-100/70 dark:bg-gray-900/60">
                      <td colSpan={9} className="px-3 py-2 font-semibold text-gray-900 dark:text-white">{g.keterangan_pajak} <span className="font-normal text-gray-500 dark:text-gray-400">({g.baris.length} baris{g.belum_bernomor ? `, ${g.belum_bernomor} belum ada faktur pajak` : ''})</span></td>
                    </tr>
                    {g.baris.length === 0 && <tr><td colSpan={9} className="px-3 py-3 text-gray-500 dark:text-gray-400">Tidak ada faktur di periode ini.</td></tr>}
                    {g.baris.map((b, i) => (
                      <tr key={`${b.invoice_id}-${i}`} className="text-gray-800 dark:text-gray-200">
                        <td className="whitespace-nowrap px-3 py-2">{tgl(b.tanggal)}</td>
                        <td className="whitespace-nowrap px-3 py-2"><Link className="text-primary-700 hover:underline dark:text-primary-300" to={b.jenis === 'sales' ? `/app/sales/invoices/${b.invoice_id}` : `/app/purchasing/invoices/${b.invoice_id}`}>{b.nomor_transaksi}</Link></td>
                        <td className="px-3 py-2">{b.pihak}{b.npwp && <span className="block text-xs text-gray-500 dark:text-gray-400">NPWP {b.npwp}</span>}</td>
                        <td className="whitespace-nowrap px-3 py-2">{b.nomor_faktur_pajak || '-'}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{b.tarif ? `${b.tarif.toLocaleString('id-ID')}%` : '-'}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{rp(b.dpp)}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{rp(b.ppn)}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{rp(b.total)}</td>
                        <td className={`whitespace-nowrap px-3 py-2 ${b.status === 'Belum ada faktur pajak' ? 'text-amber-700 dark:text-amber-300' : 'text-gray-500 dark:text-gray-400'}`}>{b.status || b.keterangan_pajak}</td>
                      </tr>
                    ))}
                    <tr className="border-t-2 border-gray-300 font-semibold dark:border-gray-600">
                      <td colSpan={5} className="px-3 py-2">Jumlah {g.keterangan_pajak}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{rp(g.jumlah.dpp)}</td><td className="px-3 py-2 text-right tabular-nums">{rp(g.jumlah.ppn)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{rp(g.jumlah.total)}</td><td />
                    </tr>
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}
