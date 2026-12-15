import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import toast from 'react-hot-toast'
import axiosInstance from '../../utils/axiosConfig'
import LoadingSpinner from '../../components/Common/LoadingSpinner'

interface Ditolak {
  pengguna: string; username: string; peran: string[]; menekan_tombol: boolean; kegiatan: string; alamat: string
  jumlah: number; terakhir: string; izin: { nama: string; keterangan: string | null; peran: string[] }[]
  alasan: string | null; sudah_beres: boolean
}

/** Siapa yang ditolak, waktu melakukan apa, dan izin apa yang kurang. Dulu
 *  ketahuannya dari tangkapan layar WhatsApp (konfirmasi SO, 2026-12-15). */
export default function IzinDitolak() {
  const [hari, setHari] = useState(7)
  const [data, setData] = useState<{ ditolak: Ditolak[]; total: number } | null>(null)
  const [memuat, setMemuat] = useState(true)
  const [halamanJuga, setHalamanJuga] = useState(true)

  useEffect(() => {
    setMemuat(true)
    axiosInstance.get('/api/beranda-pemilik/izin-ditolak', { params: { hari } })
      .then((r) => setData(r.data))
      .catch(() => toast.error('Gagal memuat daftar izin ditolak'))
      .finally(() => setMemuat(false))
  }, [hari])

  const baris = (data?.ditolak || []).filter((d) => halamanJuga || d.menekan_tombol)
  const perlu = baris.filter((d) => !d.sudah_beres).length

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-gray-600 dark:text-gray-300">
          {data ? `${perlu} penolakan belum beres, dari ${baris.length} yang tercatat.` : ' '}
        </p>
        <div className="flex flex-wrap items-center gap-4">
          <label className="inline-flex items-center gap-2 text-sm text-gray-600 dark:text-gray-300">
            <input type="checkbox" checked={halamanJuga} onChange={(e) => setHalamanJuga(e.target.checked)} /> Termasuk membuka halaman
          </label>
          <select value={hari} onChange={(e) => setHari(Number(e.target.value))} aria-label="Rentang"
                  className="rounded-md border border-gray-300 bg-white px-2 py-1 text-xs dark:border-gray-600 dark:bg-gray-800 dark:text-white">
            <option value={1}>24 jam terakhir</option>
            <option value={7}>7 hari terakhir</option>
            <option value={30}>30 hari terakhir</option>
          </select>
        </div>
      </div>

      {memuat ? <LoadingSpinner /> : (
        <section className="fn-card p-4 sm:p-5">
          {baris.length === 0 ? (
            <p className="py-8 text-center text-sm text-gray-500 dark:text-gray-400">Tidak ada yang ditolak.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead className="bg-gray-50 text-xs uppercase text-gray-500 dark:bg-gray-900 dark:text-gray-400">
                  <tr>
                    <th className="px-3 py-2 text-left">Siapa</th><th className="px-3 py-2 text-left">Waktu melakukan apa</th>
                    <th className="px-3 py-2 text-left">Yang kurang</th><th className="px-3 py-2 text-right">Berapa kali</th>
                    <th className="px-3 py-2 text-left">Terakhir</th><th className="px-3 py-2 text-left">Sekarang</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 align-top dark:divide-gray-700">
                  {baris.map((d) => (
                    <tr key={`${d.username}-${d.menekan_tombol}-${d.kegiatan}-${d.alamat}`} className={d.sudah_beres ? 'text-gray-400' : ''}>
                      <td className="px-3 py-2"><span className="font-medium">{d.pengguna}</span>
                        <span className="block text-xs text-gray-500 dark:text-gray-400">{d.peran.join(', ') || 'tanpa peran'}</span></td>
                      <td className="px-3 py-2">{d.kegiatan}<span className="block break-all font-mono text-xs text-gray-400">{d.alamat.replace(/^\/api/, '')}</span></td>
                      <td className="px-3 py-2">
                        {d.alasan || d.izin.map((i) => i.nama).join(' atau ')}
                        {d.izin.length > 0 && (
                          <span className="block text-xs text-gray-500 dark:text-gray-400">
                            {[...new Set(d.izin.flatMap((i) => i.peran))].length > 0
                              ? `Dimiliki: ${[...new Set(d.izin.flatMap((i) => i.peran))].sort().join(', ')}`
                              : 'Belum ada peran yang memilikinya'}
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-2 text-right font-medium tabular-nums">{d.jumlah}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-xs">{new Date(d.terakhir).toLocaleString('id-ID', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-xs">
                        {d.sudah_beres ? 'Izinnya sudah ada' : d.izin.length > 0
                          ? <Link to="/app/settings/user-roles" className="text-primary-700 hover:underline dark:text-primary-300">Atur peran</Link>
                          : 'Bukan soal peran'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="mt-3 text-[11px] text-gray-400">
            Tidak semua penolakan perlu dibuka: sebagian memang seharusnya tertutup. Tombol yang ditolak baru direkam sejak 15 Desember 2026,
            sebelumnya hanya pembukaan halaman. Akun super admin tidak direkam.
          </p>
        </section>
      )}
    </div>
  )
}
