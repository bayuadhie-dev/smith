import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { PlusIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../../utils/axiosConfig'
import LoadingSpinner from '../../../components/Common/LoadingSpinner'
import { PageHeader } from '../../../components/ui/PageKit'
import { STATUS, SpandukUjiCoba, angka, tgl } from './umum'

interface Baris { id: number; nomor: string; pelanggan: string; tanggal_kirim: string; status: string; bentuk: string; po: string[]; karton: number }

export default function DaftarSuratJalanUji() {
  const [data, setData] = useState<Baris[] | null>(null)
  const [status, setStatus] = useState('')
  const [gagal, setGagal] = useState(false)
  useEffect(() => {
    setData(null)
    axiosInstance.get('/api/surat-jalan', { params: status ? { status } : {} })
      .then((r) => setData(r.data.surat_jalan)).catch(() => setGagal(true))
  }, [status])

  return (
    <div className="space-y-6 p-6">
      <SpandukUjiCoba />
      <PageHeader eyebrow="PENGIRIMAN · UJI COBA" title="Surat Jalan (uji coba)" subtitle="Sales menyusun dari SO, gudang mengecek dan menandai barang keluar, lalu dokumen dicetak untuk diamplopkan."
        actions={<Link to="/app/shipping/surat-jalan-uji/baru" className="btn-primary"><PlusIcon className="mr-1.5 h-5 w-5" />Susun surat jalan</Link>} />
      <select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)} className="input-field w-60">
        <option value="">Semua status</option>
        {Object.entries(STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
      </select>
      {gagal ? <p className="text-sm text-red-600 dark:text-red-400">Daftar gagal dimuat.</p> : !data ? <LoadingSpinner /> : (
        <div className="card overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 text-sm dark:divide-gray-700">
            <thead className="bg-gray-50 text-left text-xs uppercase text-gray-500 dark:bg-gray-900 dark:text-gray-400">
              <tr><th className="px-4 py-3">Nomor</th><th className="px-4 py-3">Pelanggan</th><th className="px-4 py-3">Tanggal kirim</th><th className="px-4 py-3">PO</th><th className="px-4 py-3 text-right">Karton</th><th className="px-4 py-3">Status</th></tr>
            </thead>
            <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
              {data.length === 0 && <tr><td colSpan={6} className="px-4 py-10 text-center text-gray-500 dark:text-gray-400">Belum ada surat jalan uji coba.</td></tr>}
              {data.map((s) => (
                <tr key={s.id} className="text-gray-900 dark:text-white">
                  <td className="px-4 py-3"><Link to={`/app/shipping/surat-jalan-uji/${s.id}`} className="font-medium text-primary-700 hover:underline dark:text-primary-300">{s.nomor}</Link></td>
                  <td className="px-4 py-3">{s.pelanggan}</td><td className="whitespace-nowrap px-4 py-3">{tgl(s.tanggal_kirim)}</td>
                  <td className="px-4 py-3">{s.po.slice(0, 3).join(', ')}{s.po.length > 3 && ` dan ${s.po.length - 3} lainnya`}</td>
                  <td className="px-4 py-3 text-right tabular-nums">{angka(s.karton, 2)}</td>
                  <td className="px-4 py-3"><span className={`badge ${STATUS[s.status]?.badge}`}>{STATUS[s.status]?.label || s.status}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
