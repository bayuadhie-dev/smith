import { useCallback, useEffect, useState } from 'react'
import toast from 'react-hot-toast'
import axiosInstance from '../../utils/axiosConfig'
import { confirmDialog } from '../ui'
import PutuskanCetakUlang, { DaftarPerubahan, type PermintaanCetak } from './PutuskanCetakUlang'
import { pesanGagal, simpanBlob } from './unduh'

export const KERTAS = [
  { nilai: '9.5x11', label: '9,5 x 11 inci, rangkap 3', ket: 'Kertas continuous NCR. Satu lembar cetakan langsung menjadi tiga rangkap.' },
  { nilai: 'a4', label: 'A4, 3 lembar', ket: 'File berisi tiga lembar, bertanda Rangkap 1, 2, dan 3.' },
]
const STATUS: Record<string, string> = { menunggu: 'Menunggu persetujuan', disetujui: 'Disetujui, belum dicetak', ditolak: 'Ditolak', dicetak: 'Dicetak', diterapkan: 'Perubahan diterapkan' }
const waktu = (v?: string | null) => (v ? new Date(v).toLocaleString('id-ID', { dateStyle: 'medium', timeStyle: 'short' }) : '')

interface Keadaan {
  sudah_dicetak: number
  boleh_cetak: boolean
  menunggu: PermintaanCetak | null
  ubah_menunggu?: PermintaanCetak | null
  penyetuju: string[]
  saya_penyetuju: boolean
  riwayat: PermintaanCetak[]
}

/** Prints the delivery note: once freely, again only after a reason and an approval. */
export default function CetakSuratJalan({ shippingId, nomor, batal, onBerubah }: { shippingId: number; nomor: string; batal: boolean; onBerubah?: () => void }) {
  const [k, setK] = useState<Keadaan | null>(null)
  const [kertas, setKertas] = useState('9.5x11')
  const [alasan, setAlasan] = useState('')
  const [sibuk, setSibuk] = useState(false)
  const [html, setHtml] = useState<string | null>(null)
  const url = `/api/shipping/orders/${shippingId}/cetak`

  const muat = useCallback(() => axiosInstance.get(url).then((r) => setK(r.data)).catch(() => toast.error('Riwayat cetak gagal dimuat')), [url])
  useEffect(() => { muat() }, [muat])

  const jalankan = async (kerja: () => Promise<void>, gagal: string) => {
    setSibuk(true)
    try { await kerja() } catch (e) { toast.error(await pesanGagal(e, gagal)) } finally { setSibuk(false); muat() }
  }
  const cetak = async () => {
    if (!(await confirmDialog(`Cetak ${nomor} sekarang? Kesempatan cetaknya hanya satu kali. Pastikan isinya sudah benar dan printer siap.`))) return
    await jalankan(async () => {
      const r = await axiosInstance.post(url, { kertas }, { responseType: 'blob' })
      simpanBlob(r.data, `${nomor}.pdf`)
      toast.success('File surat jalan sudah diunduh')
    }, 'Surat jalan gagal dicetak')
  }
  const ajukan = () => jalankan(async () => {
    await axiosInstance.post(`${url}-ulang`, { alasan })
    setAlasan('')
    toast.success('Permintaan cetak ulang terkirim')
  }, 'Permintaan gagal dikirim')
  const lihat = () => jalankan(async () => {
    setHtml((await axiosInstance.get(`${url}/pratinjau`, { params: { kertas } })).data.html)
  }, 'Pratinjau gagal dibuka')

  if (!k) return null
  return (
    <section className="card p-6" aria-label="Cetak surat jalan">
      <h2 className="text-lg font-semibold text-gray-900 dark:text-white">Cetak surat jalan</h2>
      <p className="mt-1 text-sm text-gray-600 dark:text-gray-300">
        {batal ? 'Surat jalan ini sudah dibatalkan, jadi tidak bisa dicetak.'
          : k.ubah_menunggu ? 'Belum bisa dicetak karena masih ada perubahan yang menunggu persetujuan.'
          : k.sudah_dicetak === 0 ? 'Belum pernah dicetak. Surat jalan hanya bisa dicetak satu kali.'
            : k.boleh_cetak ? 'Cetak ulang sudah disetujui. Bisa dicetak satu kali lagi.'
              : `Sudah dicetak ${k.sudah_dicetak} kali. Untuk mencetak lagi, perlu persetujuan ${k.penyetuju.join(' atau ') || 'penyetuju yang belum diatur'}.`}
      </p>

      {!batal && (
        <div className="mt-4 flex flex-wrap items-end gap-3">
          <label className="text-sm font-medium">
            <span className="mb-1 block">Ukuran kertas</span>
            <select className="input-field w-64 max-w-full" value={kertas} onChange={(e) => setKertas(e.target.value)}>
              {KERTAS.map((x) => <option key={x.nilai} value={x.nilai}>{x.label}</option>)}
            </select>
          </label>
          <button type="button" className="btn-secondary" onClick={lihat} disabled={sibuk}>Pratinjau</button>
          {k.boleh_cetak && <button type="button" className="btn-primary" onClick={cetak} disabled={sibuk}>{sibuk ? 'Menyiapkan...' : 'Cetak surat jalan'}</button>}
          <p className="w-full text-xs text-gray-500 dark:text-gray-400">{KERTAS.find((x) => x.nilai === kertas)?.ket}</p>
        </div>
      )}

      {k.ubah_menunggu && (
        <div className="mt-4 rounded-md border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-200">
          <p className="font-medium">Perubahan menunggu persetujuan {k.penyetuju.join(' atau ')}</p>
          <p className="mt-1">{k.ubah_menunggu.diminta_oleh}, {waktu(k.ubah_menunggu.diminta_pada)}: {k.ubah_menunggu.alasan}</p>
          <DaftarPerubahan p={k.ubah_menunggu} />
          {k.saya_penyetuju && <PutuskanCetakUlang permintaan={k.ubah_menunggu} onSelesai={() => { muat(); onBerubah?.() }} />}
        </div>
      )}

      {k.menunggu && (
        <div className="mt-4 rounded-md border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-200">
          <p className="font-medium">Menunggu persetujuan {k.penyetuju.join(' atau ')}</p>
          <p className="mt-1">{k.menunggu.diminta_oleh}, {waktu(k.menunggu.diminta_pada)}: {k.menunggu.alasan}</p>
          {k.saya_penyetuju && <PutuskanCetakUlang permintaan={k.menunggu} onSelesai={muat} />}
        </div>
      )}

      {!batal && !k.boleh_cetak && !k.menunggu && !k.ubah_menunggu && (
        <div className="mt-4 space-y-2 border-t border-gray-200 pt-4 dark:border-gray-700">
          <label className="block text-sm font-medium">
            <span className="mb-1 block">Alasan cetak ulang *</span>
            <textarea className="input-field" rows={2} value={alasan} onChange={(e) => setAlasan(e.target.value)} placeholder="Contoh: kertas macet, lembar ekspedisi sobek" />
          </label>
          <button type="button" className="btn-primary disabled:opacity-50" onClick={ajukan} disabled={sibuk || alasan.trim().length < 5}>Ajukan cetak ulang</button>
        </div>
      )}

      {k.riwayat.length > 0 && (
        <details className="mt-4 text-sm">
          <summary className="cursor-pointer text-primary-700 dark:text-primary-300">Riwayat cetak dan perubahan ({k.riwayat.length})</summary>
          <ul className="mt-2 divide-y divide-gray-200 dark:divide-gray-700">
            {k.riwayat.map((r) => (
              <li key={r.id} className="py-2">
                <span className="font-medium">{r.perubahan && r.status !== 'diterapkan' ? 'Perubahan: ' : ''}{STATUS[r.status]}{r.cetakan_ke ? ` ke-${r.cetakan_ke}` : ''}</span>
                {r.dicetak_pada && <> oleh {r.dicetak_oleh}, {waktu(r.dicetak_pada)} ({KERTAS.find((x) => x.nilai === r.kertas)?.label})</>}
                {r.alasan && <div className="text-gray-600 dark:text-gray-300">Diminta {r.diminta_oleh}: {r.alasan}</div>}
                <DaftarPerubahan p={r} />
                {r.diputus_oleh && <div className="text-gray-600 dark:text-gray-300">Diputuskan {r.diputus_oleh}, {waktu(r.diputus_pada)}{r.catatan ? `: ${r.catatan}` : ''}</div>}
              </li>
            ))}
          </ul>
        </details>
      )}

      {html && (
        <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/50 p-4" onClick={() => setHtml(null)}>
          <div className="my-8 w-full max-w-4xl rounded-lg bg-white shadow-xl dark:bg-gray-800" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between border-b border-gray-200 px-4 py-3 dark:border-gray-700">
              <h3 className="font-semibold">Pratinjau {nomor}</h3>
              <button type="button" className="btn-secondary" onClick={() => setHtml(null)}>Tutup</button>
            </div>
            <iframe title="Pratinjau surat jalan" srcDoc={html} className="w-full bg-white" style={{ height: '75vh', border: 'none' }} />
          </div>
        </div>
      )}
    </section>
  )
}
