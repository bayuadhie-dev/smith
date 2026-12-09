import { useEffect, useState } from 'react'
import axiosInstance from '../utils/axiosConfig'

/** Pilihan satuan dari MASTER SATUAN, bukan daftar yang ditulis mati di layar.
 *
 *  Layar Tambah/Ubah Material dulu memakai daftarnya sendiri:
 *  KG, GRAM, TON, LITER, ML, METER, CM, MM, PIECE, ROLL, SHEET - sementara
 *  pabriknya memakai PCS (252 bahan), UNIT (63), M, ROL, PCK, LTR. Jadi
 *  satuan yang paling banyak dipakai justru tidak ada di pilihannya ("saya
 *  cari gaada", Finance 2026-12-09), dan menyimpan ulang satu barang bisa
 *  diam-diam mengganti satuannya - ISOLASI BENING 2 INCH berubah dari PCS
 *  jadi PIECE hanya karena namanya diedit.
 *
 *  `nilaiSekarang` selalu ikut masuk daftar walau tidak ada di master, supaya
 *  membuka lalu menyimpan sebuah barang tidak pernah mengubah satuannya.
 */
export function useUomOptions(nilaiSekarang?: string | null) {
  const [master, setMaster] = useState<string[]>([])

  useEffect(() => {
    let hidup = true
    axiosInstance.get('/api/uom/units', { params: { active_only: true } })
      .then((r) => {
        if (!hidup) return
        const isi = r.data?.units || r.data || []
        setMaster(isi.map((u: any) => u.code).filter(Boolean))
      })
      .catch(() => undefined)
    return () => { hidup = false }
  }, [])

  const kini = (nilaiSekarang || '').trim()
  const daftar = kini && !master.includes(kini) ? [kini, ...master] : master
  return daftar
}

export default useUomOptions
