import { useCallback, useEffect, useState, type ReactNode } from 'react'
import axiosInstance from '../../../utils/axiosConfig'
import { AccessibleModal, showError } from '../../../components/ui'

export const API = '/api/spk-batch'

/** One WO: one batch. The API still calls its number nomor_spk. */
export interface Spk {
  id: number; nomor_spk: string; batch_number: string | null; jenis: string; jenis_nama: string; spk?: string
  product_id: number; product_name: string; product_code: string; uom: string
  machine_id: number; mesin: string | null; sales_order: string | null; tanggal: string | null
  isi_karton: number | null; karton: number | null; target: number; fg: number; expiry_date: string | null
  larutan: number | null; larutan_per_karton: number | null; status: StatusSpk; work_order_id: number
  perlu_koreksi?: boolean; bom_alternatif?: string | null
}
export interface Downtime { kategori: string; keterangan: string; frekuensi: number | string; menit: number | string; no_wo: string }
export interface Isian {
  id: number; tanggal: string; shift: number; karton: number; fg: number; output_mesin: number | null
  speed: number | null; jam_shift: number | null; kapasitas: number | null; efisiensi: number | null
  downtime: Downtime[]; downtime_menit: number; shift_leader: string | null; operator: string | null
  jumlah_orang: number | null; catatan: string | null
  to: { id: number; nomor: string; status: string; karton: number; fisik_karton: number | null; catatan: string | null } | null
}
export interface BahanTutup {
  nama: string; uom: string; tambahan: boolean; teoritis: number; aktual: number; waste: number
  persen: number | null; lots: string[]; nilai?: number; nilai_waste?: number
}
export interface SpkDetail extends Spk {
  toleransi: number; batas_waste: number; kapasitas: number | null; kategori_downtime: string[]
  isian: Isian[]; efisiensi: number | null; output_mesin: number; bahan: BahanTutup[]; umur_simpan_bulan: number | null
  tutup: { tanggal: string; nilai_fg?: number; nilai_waste?: number; nilai_development?: number } | null
}

export type StatusSpk = 'draft' | 'terbit' | 'berjalan' | 'siap_ditutup' | 'trial' | 'tutup' | 'dibatalkan'
export const STATUS: Record<StatusSpk, { label: string; cls: string }> = {
  draft: { label: 'Draft', cls: 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300' },
  terbit: { label: 'Terbit', cls: 'bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300' },
  berjalan: { label: 'Berjalan', cls: 'bg-amber-50 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300' },
  siap_ditutup: { label: 'Siap ditutup', cls: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300' },
  trial: { label: 'Trial', cls: 'bg-violet-50 text-violet-700 dark:bg-violet-900/30 dark:text-violet-300' },
  tutup: { label: 'Tutup', cls: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200' },
  dibatalkan: { label: 'Dibatalkan', cls: 'bg-gray-100 text-gray-500 line-through dark:bg-gray-700 dark:text-gray-400' },
}
export const Lencana = ({ s }: { s: StatusSpk }) => (
  <span className={`whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ${STATUS[s].cls}`}>{STATUS[s].label}</span>
)

export const angka = (n: number | null | undefined, desimal = 4) =>
  n === null || n === undefined || Number.isNaN(n) ? '-' : n.toLocaleString('id-ID', { maximumFractionDigits: desimal })
export const persen = (n: number | null | undefined) => (n === null || n === undefined ? '-' : `${angka(n, 1)}%`)
export const rupiah = (n: number) => `Rp ${angka(n, 0)}`
export const tgl = (iso: string | null | undefined) => (iso ? iso.slice(0, 10).split('-').reverse().join('/') : '-')
export const hariIni = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
/** Isian teks NumberInput ("1234.5") menjadi angka; kosong = 0. */
export const n = (v: string | number | null | undefined) => (v === '' || v === null || v === undefined ? 0 : Number(v) || 0)
export const bulat4 = (v: number) => Math.round(v * 10000) / 10000
export const pesan = (e: any, bawaan: string) => e?.response?.data?.error || bawaan

export const TH = 'px-3 py-2.5 text-left text-xs font-medium text-gray-500 dark:text-gray-400'
export const TD = 'px-3 py-2.5 text-sm text-gray-800 dark:text-gray-200'
export const ISI = 'w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm text-gray-900 focus:border-primary-600 focus:outline-none focus:ring-1 focus:ring-primary-600 disabled:bg-gray-100 disabled:text-gray-500 dark:border-gray-600 dark:bg-gray-800 dark:text-white dark:disabled:bg-gray-900'

export const Kotak = ({ judul, aksi, children }: { judul: ReactNode; aksi?: ReactNode; children: ReactNode }) => (
  <section className="fn-card overflow-hidden">
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-gray-200/70 px-4 py-3 dark:border-gray-700/70">
      <h2 className="text-sm font-semibold text-gray-900 dark:text-white">{judul}</h2>
      {aksi}
    </div>
    {children}
  </section>
)

export const Isi = ({ label, bantu, children, className = '' }: { label: string; bantu?: ReactNode; children: ReactNode; className?: string }) => (
  <label className={`block ${className}`}>
    <span className="mb-1 block text-xs font-medium text-gray-600 dark:text-gray-300">{label}</span>
    {children}
    {bantu && <span className="mt-1 block text-xs text-gray-500 dark:text-gray-400">{bantu}</span>}
  </label>
)

export const Baris = ({ label, children, merah }: { label: string; children: ReactNode; merah?: boolean }) => (
  <div className="flex items-baseline justify-between gap-4 py-1.5 text-sm">
    <span className="text-gray-500 dark:text-gray-400">{label}</span>
    <span className={`text-right font-medium tabular-nums ${merah ? 'text-red-600 dark:text-red-400' : 'text-gray-900 dark:text-white'}`}>{children}</span>
  </div>
)

export const Kosong = ({ kolom, children }: { kolom: number; children: ReactNode }) => (
  <tr><td colSpan={kolom} className="px-4 py-10 text-center text-sm text-gray-500 dark:text-gray-400">{children}</td></tr>
)

export function useAmbil<T>(url: string | null, params?: Record<string, unknown>) {
  const [data, setData] = useState<T | null>(null)
  const [memuat, setMemuat] = useState(true)
  const kunci = JSON.stringify(params || {})
  const muat = useCallback(async () => {
    if (url === null) return
    setMemuat(true)
    try {
      setData((await axiosInstance.get(url.startsWith('/api/') ? url : API + url, { params: JSON.parse(kunci) })).data)
    } catch (e) {
      showError(pesan(e, 'Data gagal dimuat'))
    } finally {
      setMemuat(false)
    }
  }, [url, kunci])
  useEffect(() => { muat() }, [muat])
  return { data, setData, memuat, muat }
}

/** Dialog satu isian teks, pengganti window.prompt. */
export function DialogAlasan({ judul, keterangan, tombol, onKirim, onTutup }: {
  judul: string; keterangan: string; tombol: string; onKirim: (alasan: string) => Promise<void>; onTutup: () => void
}) {
  const [teks, setTeks] = useState('')
  const [kirim, setKirim] = useState(false)
  return (
    <AccessibleModal isOpen onClose={onTutup} title={judul} footer={
      <div className="flex justify-end gap-2">
        <button type="button" className="btn-secondary" onClick={onTutup}>Kembali</button>
        <button type="button" className="btn-primary disabled:opacity-50" disabled={!teks.trim() || kirim}
          onClick={async () => { setKirim(true); try { await onKirim(teks.trim()) } finally { setKirim(false) } }}>{tombol}</button>
      </div>}>
      <p className="mb-3 text-sm text-gray-600 dark:text-gray-300">{keterangan}</p>
      <Isi label="Alasan"><textarea rows={3} className={ISI} value={teks} onChange={(e) => setTeks(e.target.value)} /></Isi>
    </AccessibleModal>
  )
}
