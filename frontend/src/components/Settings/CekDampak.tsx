/** Jendela "ini akan menghentikan pekerjaan ...", tampil sebelum perubahan hak disimpan. */
import { useCallback, useRef, useState } from 'react'
import axiosInstance from '../../utils/axiosConfig'
import { showError } from '../ui'
import { barisTabel, isiTabel, kepalaTabel } from './BukuData'

interface Dampak {
  berhenti: { pengguna: string; fungsi: string[]; kali: number; hari: number; terakhir: string }[]
  tanpa_riwayat: string[]; rentang_hari: number
}

export function useCekDampak() {
  const [data, setData] = useState<Dampak | null>(null)
  const jawab = useRef<(ya: boolean) => void>(() => undefined)

  /** true = boleh lanjut menyimpan. Hanya bertanya kalau ada pekerjaan yang berhenti. */
  const cek = useCallback(async (isi: object) => {
    try {
      const r = await axiosInstance.post('/api/akses-grup/dampak', isi)
      if (!r.data.berhenti.length) return true
      return await new Promise<boolean>((selesai) => { jawab.current = selesai; setData(r.data) })
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Dampaknya gagal diperiksa, jadi belum disimpan')
      return false
    }
  }, [])
  const tutup = (ya: boolean) => { setData(null); jawab.current(ya) }

  const jendela = data && (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" role="dialog" aria-modal="true" aria-label="Pekerjaan yang akan berhenti">
      <div className="flex max-h-[85vh] w-full max-w-3xl flex-col rounded-2xl bg-white shadow-xl dark:bg-gray-800">
        <div className="border-b border-gray-200/70 px-5 py-4 dark:border-gray-700/70">
          <h2 className="text-lg font-semibold text-gray-900 dark:text-white">Perubahan ini menghentikan pekerjaan yang biasa dilakukan</h2>
          <p className="mt-1 text-sm text-gray-600 dark:text-gray-300">Dihitung dari yang benar-benar dilakukan dalam {data.rentang_hari} hari terakhir. Belum ada yang disimpan.</p>
        </div>
        <div className="overflow-auto p-5">
          <table className="w-full text-sm">
            <thead className={kepalaTabel}><tr><th className="px-3 py-2 font-medium">Pengguna</th><th className="px-3 font-medium">Yang tidak bisa lagi</th><th className="px-3 text-right font-medium">Kali</th><th className="px-3 text-right font-medium">Hari</th><th className="px-3 text-right font-medium">Terakhir</th></tr></thead>
            <tbody className={isiTabel}>{data.berhenti.map((b, i) => (
              <tr key={i} className={`align-top ${barisTabel}`}><td className="px-3 py-1.5">{b.pengguna}</td><td className="px-3 py-1.5">{b.fungsi.join(', ')}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{b.kali}</td><td className="px-3 py-1.5 text-right tabular-nums">{b.hari}</td>
                <td className="whitespace-nowrap px-3 py-1.5 text-right tabular-nums">{new Date(b.terakhir).toLocaleDateString('id-ID', { dateStyle: 'medium' })}</td></tr>
            ))}</tbody>
          </table>
          {data.tanpa_riwayat.length > 0 && <p className="mt-3 text-sm text-amber-800 dark:text-amber-200">Tidak bisa dinilai karena belum ada riwayat pemakaian: {data.tanpa_riwayat.join(', ')}.</p>}
        </div>
        <div className="flex justify-end gap-2 border-t border-gray-200/70 px-5 py-4 dark:border-gray-700/70">
          <button type="button" autoFocus onClick={() => tutup(false)} className="btn-secondary">Periksa lagi</button>
          <button type="button" onClick={() => tutup(true)} className="btn-danger">Tetap simpan</button>
        </div>
      </div>
    </div>
  )
  return { cek, jendela }
}
