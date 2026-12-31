import { useState } from 'react'
import toast from 'react-hot-toast'
import axiosInstance from '../../utils/axiosConfig'

export interface PermintaanCetak {
  id: number
  shipping_id: number
  nomor: string
  pelanggan: string | null
  status: 'menunggu' | 'disetujui' | 'ditolak' | 'dicetak' | 'diterapkan'
  /** Filled in for a requested change; null for a reprint. */
  perubahan?: { nama: string; lama: string; baru: string }[] | null
  cetakan_ke: number | null
  kertas: string | null
  alasan: string | null
  diminta_oleh: string
  diminta_pada: string | null
  diputus_oleh: string
  diputus_pada: string | null
  catatan: string | null
  dicetak_oleh: string
  dicetak_pada: string | null
}

/** Old and new value of every field in a requested change. */
export const DaftarPerubahan = ({ p }: { p: PermintaanCetak }) => (p.perubahan ? (
  <ul className="mt-2 space-y-1">
    {p.perubahan.map((x) => <li key={x.nama}>{x.nama}: <span className="line-through opacity-70">{x.lama}</span> menjadi <strong>{x.baru}</strong></li>)}
  </ul>
) : null)

/** Approve or refuse one request, a reprint or a change. A refusal needs its reason. */
export default function PutuskanCetakUlang({ permintaan, onSelesai }: { permintaan: PermintaanCetak; onSelesai: () => void }) {
  const [menolak, setMenolak] = useState(false)
  const [catatan, setCatatan] = useState('')
  const [sibuk, setSibuk] = useState(false)

  const putuskan = async (setuju: boolean) => {
    setSibuk(true)
    try {
      const r = await axiosInstance.post(`/api/shipping/cetak-ulang/${permintaan.id}/putuskan`, { setuju, catatan: setuju ? undefined : catatan })
      toast.success(r.data.message)
    } catch (e: any) {
      toast.error(e?.response?.data?.error || 'Keputusan gagal disimpan')
    } finally { setSibuk(false); onSelesai() }
  }

  return (
    <div className="mt-3 space-y-2">
      {menolak && (
        <input className="input-field" aria-label="Alasan penolakan" placeholder="Alasan penolakan" value={catatan} onChange={(e) => setCatatan(e.target.value)} />
      )}
      <div className="flex flex-wrap gap-2">
        {menolak ? (
          <>
            <button type="button" className="btn-secondary" onClick={() => setMenolak(false)} disabled={sibuk}>Kembali</button>
            <button type="button" className="btn-danger disabled:opacity-50" onClick={() => putuskan(false)} disabled={sibuk || catatan.trim().length < 5}>Tolak permintaan</button>
          </>
        ) : (
          <>
            <button type="button" className="btn-primary" onClick={() => putuskan(true)} disabled={sibuk}>{permintaan.perubahan ? 'Setujui perubahan' : 'Setujui cetak ulang'}</button>
            <button type="button" className="btn-secondary" onClick={() => setMenolak(true)} disabled={sibuk}>Tolak</button>
          </>
        )}
      </div>
    </div>
  )
}
