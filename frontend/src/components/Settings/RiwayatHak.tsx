/** Riwayat satu grup: siapa mengubah apa, dan versi lama yang bisa dipakai lagi. */
import { useEffect, useState } from 'react'
import axiosInstance from '../../utils/axiosConfig'
import { showError } from '../ui'
import { Skeleton } from '../ui/Skeleton'

type Hak = [string, string][]
interface Versi {
  id: number; waktu: string; oleh: string | null; awal: boolean; hak: Hak; jumlah_hak: number
  ditambah: Hak; dicabut: Hak; masuk: string[]; keluar: string[]; lain: string[]
}
const NAMA: Record<string, string> = { lihat: 'Lihat', buat: 'Buat', ubah: 'Ubah', hapus: 'Hapus', setujui: 'Menyetujui', proses: 'Memproses', cetak: 'Mencetak' }

export default function RiwayatHak({ id, versi, nama, onPakai }: { id: number; versi: number; nama: (kunci: string) => string; onPakai: (hak: Hak) => void }) {
  const [data, setData] = useState<Versi[] | null>(null)
  useEffect(() => {
    let hidup = true
    axiosInstance.get(`/api/akses-grup/${id}/riwayat`).then((r) => { if (hidup) setData(r.data.riwayat) },
      (e) => { if (hidup) { setData([]); showError(e?.response?.data?.error || 'Riwayat gagal dimuat') } })
    return () => { hidup = false }
  }, [id, versi])

  const daftar = (label: string, hak: Hak, warna: string) => {
    if (!hak.length) return null
    const per = new Map<string, string[]>()
    hak.forEach(([k, h]) => { const n = k === 'khusus' ? nama(h) : nama(k); per.set(n, [...(per.get(n) || []), ...(k === 'khusus' ? [] : [NAMA[h] || h])]) })
    const isi = [...per].map(([n, h]) => (h.length ? `${n} (${h.join(', ')})` : n))
    return <p className="text-gray-700 dark:text-gray-200"><span className={`font-medium ${warna}`}>{label} {hak.length} hak:</span> {isi.slice(0, 8).join('; ')}{isi.length > 8 && `; dan ${isi.length - 8} submenu lain`}</p>
  }
  if (!data) return <div className="p-4"><Skeleton className="h-5 w-full" /></div>
  if (!data.length) return <p className="p-4 text-sm text-gray-500">Belum ada perubahan yang tercatat.</p>
  return (
    <ol className="mt-2 divide-y divide-gray-100 text-sm dark:divide-gray-700">
      {data.map((v, i) => (
        <li key={v.id} className="flex flex-wrap items-start gap-3 px-5 py-4">
          <div className="w-44 shrink-0"><p className="font-medium text-gray-900 dark:text-white">{new Date(v.waktu).toLocaleString('id-ID', { dateStyle: 'medium', timeStyle: 'short' })}</p>
            <p className="text-gray-500 dark:text-gray-400">{v.awal ? 'Keadaan awal' : v.oleh || 'Pemilik sistem'}</p></div>
          <div className="min-w-0 flex-1 space-y-1">
            {v.awal && <p className="text-gray-700 dark:text-gray-200">{v.jumlah_hak} hak tercentang.</p>}
            {v.lain.map((x) => <p key={x} className="text-gray-700 dark:text-gray-200">{x}</p>)}
            {v.masuk.length > 0 && <p className="text-gray-700 dark:text-gray-200">Pengguna masuk: {v.masuk.join(', ')}</p>}
            {v.keluar.length > 0 && <p className="text-gray-700 dark:text-gray-200">Pengguna keluar: {v.keluar.join(', ')}</p>}
            {daftar('Ditambah', v.ditambah, 'text-emerald-700 dark:text-emerald-300')}
            {daftar('Dicabut', v.dicabut, 'text-red-700 dark:text-red-300')}
          </div>
          {i > 0 && v.hak.length > 0 && <button type="button" onClick={() => onPakai(v.hak)} className="btn-secondary">Pakai centang versi ini</button>}
        </li>
      ))}
    </ol>
  )
}
