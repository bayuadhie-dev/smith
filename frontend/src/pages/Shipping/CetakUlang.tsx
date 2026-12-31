import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import axiosInstance from '../../utils/axiosConfig'
import PutuskanCetakUlang, { DaftarPerubahan, type PermintaanCetak } from '../../components/Shipping/PutuskanCetakUlang'
import LoadingSpinner from '../../components/Common/LoadingSpinner'

const LABEL: Record<string, string> = { menunggu: 'Menunggu', disetujui: 'Disetujui', ditolak: 'Ditolak', dicetak: 'Sudah dicetak ulang', diterapkan: 'Disetujui' }
const LENCANA: Record<string, string> = { menunggu: 'badge-warning', disetujui: 'badge-info', ditolak: 'badge-danger', dicetak: 'badge-success', diterapkan: 'badge-success' }
const waktu = (v?: string | null) => (v ? new Date(v).toLocaleString('id-ID', { dateStyle: 'medium', timeStyle: 'short' }) : '')

/** Reprint and change requests for delivery notes, waiting ones first. */
export default function CetakUlang() {
  const [d, setD] = useState<{ permintaan: PermintaanCetak[]; saya_penyetuju: boolean; penyetuju: string[] } | null>(null)
  const [galat, setGalat] = useState('')
  const muat = useCallback(() => axiosInstance.get('/api/shipping/cetak-ulang').then((r) => setD(r.data))
    .catch((e) => setGalat(e?.response?.data?.error || 'Permintaan gagal dimuat')), [])
  useEffect(() => { muat() }, [muat])

  if (galat) return <p className="p-6 text-red-700 dark:text-red-300">{galat}</p>
  if (!d) return <LoadingSpinner />
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <div className="fn-label mb-1.5">PENGIRIMAN · PERSETUJUAN</div>
        <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-gray-900 dark:text-white">Persetujuan Surat Jalan</h1>
        <p className="text-gray-600 dark:text-gray-300">Penyetuju: {d.penyetuju.join(', ') || 'belum diatur'}</p>
      </div>
      {d.permintaan.length === 0 && <p className="card p-6 text-gray-600 dark:text-gray-300">Belum ada permintaan cetak ulang atau perubahan.</p>}
      {d.permintaan.map((p) => (
        <article key={p.id} className="card p-5 text-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Link to={`/app/shipping/orders/${p.shipping_id}`} className="text-base font-semibold text-primary-700 hover:underline dark:text-primary-300">{p.nomor}</Link>
            <span className={`badge ${LENCANA[p.status]}`}>{LABEL[p.status]}</span>
          </div>
          <p className="text-gray-600 dark:text-gray-300">{p.pelanggan}</p>
          <p className="mt-2 font-medium">{p.perubahan ? 'Perubahan isi' : 'Cetak ulang'}</p>
          <DaftarPerubahan p={p} />
          <p className="mt-2"><strong>Alasan:</strong> {p.alasan}</p>
          <p className="text-gray-600 dark:text-gray-300">Diminta {p.diminta_oleh}, {waktu(p.diminta_pada)}</p>
          {p.diputus_oleh && <p className="text-gray-600 dark:text-gray-300">Diputuskan {p.diputus_oleh}, {waktu(p.diputus_pada)}{p.catatan ? `: ${p.catatan}` : ''}</p>}
          {p.status === 'menunggu' && d.saya_penyetuju && <PutuskanCetakUlang permintaan={p} onSelesai={muat} />}
        </article>
      ))}
    </div>
  )
}
