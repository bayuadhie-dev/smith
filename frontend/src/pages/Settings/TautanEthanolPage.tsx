/**
 * Tautan Kartu Pengawasan Ethanol untuk Bea Cukai - bagikan dan ganti.
 *
 * Backend-nya (GET/POST /api/pengawasan/ethanol/tautan) sudah ada sejak
 * 2026-11-26, tapi tidak satu layar pun memanggilnya: tautannya hanya bisa
 * diambil lewat database, dan menggantinya hanya lewat API. Ditanyakan
 * 2026-12-14: "cara share ethanol gimana, cara refresh tokennya gimana".
 *
 * Tautan ini tanpa login - siapa pun yang memegangnya bisa membuka kartu.
 * Karena itu riwayat pembukaannya ikut ditampilkan, dan menggantinya
 * langsung mematikan tautan lama.
 */
import { useEffect, useState } from 'react'
import { ClipboardDocumentIcon, ArrowPathIcon, ArrowTopRightOnSquareIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import { PageHeader, Panel } from '../../components/ui/PageKit'
import { confirmDialog, showError, showSuccess } from '../../components/ui'
import { Skeleton } from '../../components/ui/Skeleton'

interface Akses { waktu: string | null; ip: string | null; hasil: string | null }

export default function TautanEthanolPage() {
  const [token, setToken] = useState('')
  const [riwayat, setRiwayat] = useState<Akses[]>([])
  const [memuat, setMemuat] = useState(true)
  const [busy, setBusy] = useState(false)

  const muat = () => {
    setMemuat(true)
    axiosInstance.get('/api/pengawasan/ethanol/tautan')
      .then((r) => { setToken(r.data.token || ''); setRiwayat(r.data.riwayat_akses || []) })
      .catch((e) => showError(e?.response?.data?.error || 'Tautan gagal dimuat'))
      .finally(() => setMemuat(false))
  }
  useEffect(muat, [])

  // Tautannya menunjuk alamat aplikasi ini sendiri, jadi selalu ikut domain
  // yang sedang dipakai (Fengsheng atau Falmaco).
  const tautan = token ? `${window.location.origin}/public/pengawasan-ethanol/${token}` : ''

  const salin = async () => {
    try {
      await navigator.clipboard.writeText(tautan)
      showSuccess('Tautan tersalin - tempel di WhatsApp atau email ke Bea Cukai')
    } catch {
      showError('Tidak bisa menyalin otomatis - pilih teks tautannya lalu salin manual')
    }
  }

  const ganti = async () => {
    if (!(await confirmDialog(
      'Ganti tautan? Tautan lama langsung tidak bisa dibuka lagi - siapa pun yang menyimpannya, '
      + 'termasuk Bea Cukai, harus dikirimi tautan baru.'))) return
    setBusy(true)
    try {
      const r = await axiosInstance.post('/api/pengawasan/ethanol/tautan/ganti')
      setToken(r.data.token)
      showSuccess(r.data.pesan || 'Tautan baru terbit')
      muat()
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Gagal mengganti tautan')
    } finally { setBusy(false) }
  }

  const waktu = (w: string | null) => (w ? new Date(w).toLocaleString('id-ID') : '-')

  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="PENGATURAN" title="Tautan Pengawasan Ethanol"
                  subtitle="Kartu pengawasan untuk Bea Cukai - dibuka tanpa login lewat tautan ini" />

      <Panel title="Tautan saat ini">
        {memuat ? <Skeleton className="h-10 w-full" /> : (
          <>
            <div className="break-all rounded-md border border-gray-200 bg-gray-50 p-3 font-mono text-sm text-gray-800 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200">
              {tautan || '-'}
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              <button type="button" onClick={salin} disabled={!tautan} className="btn-primary inline-flex items-center gap-2">
                <ClipboardDocumentIcon className="h-4 w-4" /> Salin tautan
              </button>
              <a href={tautan} target="_blank" rel="noreferrer"
                 className="btn-secondary inline-flex items-center gap-2">
                <ArrowTopRightOnSquareIcon className="h-4 w-4" /> Buka
              </a>
              <button type="button" onClick={ganti} disabled={busy}
                      className="inline-flex items-center gap-2 rounded-md border border-rose-300 px-3 py-2 text-sm text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-800 dark:text-rose-300">
                <ArrowPathIcon className="h-4 w-4" /> {busy ? 'Mengganti...' : 'Ganti tautan'}
              </button>
            </div>
            <p className="mt-3 text-xs text-gray-500 dark:text-gray-400">
              Siapa pun yang memegang tautan ini bisa membuka kartunya tanpa login - isinya hanya
              kuantitas liter, tanpa rupiah. Ganti tautan kalau pernah terkirim ke orang yang salah
              atau setelah pemeriksaan selesai; tautan lama langsung mati.
            </p>
          </>
        )}
      </Panel>

      <Panel title="Riwayat dibuka (20 terakhir)">
        {riwayat.length === 0 ? (
          <p className="text-sm text-gray-500 dark:text-gray-400">Belum pernah dibuka.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead><tr className="text-left text-xs uppercase text-gray-500 dark:text-gray-400">
                <th className="py-2 pr-4">Waktu</th><th className="py-2 pr-4">Alamat IP</th><th className="py-2">Hasil</th>
              </tr></thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {riwayat.map((a, i) => (
                  <tr key={i}>
                    <td className="whitespace-nowrap py-2 pr-4 text-gray-700 dark:text-gray-300">{waktu(a.waktu)}</td>
                    <td className="py-2 pr-4 font-mono text-xs text-gray-600 dark:text-gray-400">{a.ip || '-'}</td>
                    <td className="py-2">
                      <span className={`rounded px-2 py-0.5 text-xs font-medium ${a.hasil === 'success'
                        ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300'
                        : 'bg-rose-100 text-rose-700 dark:bg-rose-900/30 dark:text-rose-300'}`}>
                        {a.hasil === 'success' ? 'Dibuka' : 'Ditolak (tautan salah/lama)'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  )
}
