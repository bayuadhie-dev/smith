import { useContext, useEffect, useRef, useState } from 'react'
import axiosInstance from '../utils/axiosConfig'
import { TabActiveContext } from '../components/ui/BreadcrumbTrail'

/** Data yang menyegarkan dirinya sendiri tiap `detik`.
 *
 *  - Panggilan berikutnya baru dijadwalkan setelah yang sekarang selesai, jadi
 *    server yang lambat tidak ditumpuki permintaan.
 *  - Berhenti selama tidak dilihat (tab browser lain, atau tab aplikasi lain
 *    yang tetap terpasang), dan langsung menyegarkan begitu dilihat lagi.
 *  - Gagal tidak menghapus data lama: `gagal` menyala dan `terakhir` berhenti,
 *    supaya layar bisa bilang datanya sudah basi.
 *  - Ditolak (401/403/404) tidak dicoba terus.
 */
export function useDataHidup<T>(alamat: string, params: Record<string, string | number> = {}, detik = 10) {
  const kunci = JSON.stringify([alamat, params])
  const [hasil, setHasil] = useState<{ kunci: string; data: T | null; terakhir: number | null; gagal: boolean; status: number | null }>(
    { kunci, data: null, terakhir: null, gagal: false, status: null })
  const tabAktif = useContext(TabActiveContext)?.active ?? true
  const [terlihat, setTerlihat] = useState(() => !document.hidden)
  const pernah = useRef<string | null>(null)

  useEffect(() => {
    const ubah = () => setTerlihat(!document.hidden)
    document.addEventListener('visibilitychange', ubah)
    return () => document.removeEventListener('visibilitychange', ubah)
  }, [])

  const jalan = tabAktif && terlihat
  useEffect(() => {
    if (!jalan) return
    const [url, isi] = JSON.parse(kunci)
    const batal = new AbortController()
    let jadwal: ReturnType<typeof setTimeout> | undefined
    const ambil = async () => {
      let lanjut = true
      // Bilah kemajuan di atas layar hanya untuk pemuatan pertama.
      const diam = pernah.current === kunci
      try {
        const r = await axiosInstance.get<T>(url, { params: isi, signal: batal.signal, diam })
        if (batal.signal.aborted) return
        pernah.current = kunci
        setHasil({ kunci, data: r.data, terakhir: Date.now(), gagal: false, status: r.status })
      } catch (e: any) {
        if (batal.signal.aborted) return
        const status = e?.response?.status ?? null
        lanjut = ![401, 403, 404].includes(status)
        setHasil((h) => h.kunci === kunci
          ? { ...h, gagal: true, status }
          : { kunci, data: null, terakhir: null, gagal: true, status })
      }
      if (lanjut) jadwal = setTimeout(ambil, detik * 1000)
    }
    ambil()
    return () => { batal.abort(); clearTimeout(jadwal) }
  }, [kunci, detik, jalan])

  // Hasil milik pertanyaan lama (mis. rentang hari sebelumnya) tidak dipakai.
  const cocok = hasil.kunci === kunci
  const data = cocok ? hasil.data : null
  const gagal = cocok && hasil.gagal
  return { data, gagal, memuat: !data && !gagal, terakhir: cocok ? hasil.terakhir : null, status: cocok ? hasil.status : null }
}
