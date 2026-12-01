import { useState } from 'react'
import toast from 'react-hot-toast'
import { ArrowDownTrayIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'

/** Unduh berkas Excel yang dibentuk di server.
 *
 *  Beda dengan tombol "Ekspor Excel" di ListToolbar yang menyalin baris yang
 *  tampil di layar (tingkat dokumen). Yang ini mengambil RINCIANNYA - satu
 *  baris per barang - yang hanya bisa disusun di server karena daftar di layar
 *  memang tidak memuat barangnya.
 */
export default function TombolEksporRincian({ url, namaBerkas, params, label = 'Ekspor Rincian', judul }: {
  url: string
  namaBerkas: string
  params?: Record<string, string | number | undefined | null>
  label?: string
  judul?: string
}) {
  const [mengunduh, setMengunduh] = useState(false)

  const unduh = async () => {
    setMengunduh(true)
    try {
      const bersih = Object.fromEntries(
        Object.entries(params || {}).filter(([, v]) => v !== undefined && v !== null && v !== ''),
      )
      const res = await axiosInstance.get(url, { params: bersih, responseType: 'blob' })
      const tautan = document.createElement('a')
      tautan.href = URL.createObjectURL(res.data as Blob)
      tautan.download = `${namaBerkas}-${new Date().toISOString().slice(0, 10)}.xlsx`
      document.body.appendChild(tautan)
      tautan.click()
      tautan.remove()
      URL.revokeObjectURL(tautan.href)
    } catch {
      toast.error('Gagal mengunduh berkas Excel')
    } finally {
      setMengunduh(false)
    }
  }

  return (
    <button type="button" onClick={unduh} disabled={mengunduh} className="btn-secondary disabled:opacity-50"
            title={judul || 'Unduh Excel rincian per barang'}>
      <ArrowDownTrayIcon className="mr-1.5 h-4 w-4" aria-hidden="true" />
      {mengunduh ? 'Menyiapkan...' : label}
    </button>
  )
}
