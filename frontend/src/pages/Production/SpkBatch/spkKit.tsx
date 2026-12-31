import { useEffect, useState } from 'react'
import axiosInstance from '../../../utils/axiosConfig'
import { showError } from '../../../components/ui'
import { API, ISI, Isi, Kosong, Kotak, TD, TH, angka, pesan, type Spk } from './kit'

/** SPK = one product of the monthly plan; its WO are the `Spk` rows of kit.tsx (one per batch). */
export interface SpkInduk {
  id: number; nomor: string; jenis: string; jenis_nama: string; bagian: string; product_id: number; product_name: string; product_code: string
  uom: string; quantity: number; machine_id: number | null; mesin: string | null; mulai: string | null; selesai: string | null; catatan: string | null
  status: 'terbit' | 'berjalan' | 'selesai' | 'dibatalkan'; asal: string[]; rencana_id: number | null; rencana_bulan: string | null
  bom_id: number | null; bom: string; jumlah_wo: number; wo_tutup: number; dibagi: number; sisa_wo: number; hasil: number
}
export interface Bahan { nama: string; kode: string; uom: string; per_satuan: number; butuh: number; stok: number }
export interface SpkIndukDetail extends SpkInduk { wo: Spk[]; bahan: Bahan[] }

export const STATUS_SPK: Record<SpkInduk['status'], { label: string; cls: string }> = {
  terbit: { label: 'Terbit', cls: 'bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300' },
  berjalan: { label: 'Berjalan', cls: 'bg-amber-50 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300' },
  selesai: { label: 'Selesai', cls: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200' },
  dibatalkan: { label: 'Dibatalkan', cls: 'bg-gray-100 text-gray-500 line-through dark:bg-gray-700 dark:text-gray-400' },
}
export const LencanaSpk = ({ s }: { s: SpkInduk['status'] }) => <span className={`whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_SPK[s].cls}`}>{STATUS_SPK[s].label}</span>

export interface PilihanBom { id: number; nama: string; utama: boolean; versi: string; nomor: string; keterangan: string | null }

/** Main BOM plus alternates of one product. Value null = the main BOM. */
export function PilihBom({ productId, value, onChange, disabled }: { productId: number | null; value: number | null; onChange: (id: number | null) => void; disabled?: boolean }) {
  const [bom, setBom] = useState<PilihanBom[]>([])
  useEffect(() => {
    setBom([])
    if (!productId) return
    let batal = false
    axiosInstance.get(`${API}/bom`, { params: { product_id: productId } })
      .then((r) => { if (!batal) setBom(r.data.bom) })
      .catch((e) => { if (!batal) showError(pesan(e, 'Pilihan BOM gagal dimuat')) })
    return () => { batal = true }
  }, [productId])
  const dipakai = bom.find((b) => (value ? b.id === value : b.utama))
  return (
    <Isi label="BOM" bantu={dipakai?.keterangan || (dipakai ? dipakai.nomor : undefined)}>
      <select aria-label="BOM" className={ISI} disabled={disabled || !bom.length} value={value ?? ''} onChange={(e) => onChange(Number(e.target.value) || null)}>
        {!bom.length && <option value="">{productId ? 'Belum punya BOM aktif' : 'Pilih barang dulu'}</option>}
        {bom.map((b) => <option key={b.id} value={b.utama ? '' : b.id}>{b.nama} (v{b.versi})</option>)}
      </select>
    </Isi>
  )
}

export const TabelBahan = ({ bahan, judul }: { bahan: Bahan[]; judul: string }) => (
  <Kotak judul={judul}>
    <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
      <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH}>Bahan</th><th className={`${TH} text-right`}>Kebutuhan</th><th className={`${TH} text-right`}>Stok bisa dipakai</th><th className={`${TH} text-right`}>Kurang</th></tr></thead>
      <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
        {!bahan.length && <Kosong kolom={4}>Belum ada bahan untuk ditampilkan</Kosong>}
        {bahan.map((b) => (
          <tr key={b.kode + b.nama}><td className={`${TD} min-w-[200px]`}>{b.nama}<div className="text-xs text-gray-500">{b.kode}</div></td>
            <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(b.butuh, 2)} {b.uom}</td>
            <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(b.stok, 2)} {b.uom}</td>
            <td className={`${TD} whitespace-nowrap text-right tabular-nums ${b.butuh > b.stok ? 'font-medium text-red-600 dark:text-red-400' : 'text-gray-400'}`}>{b.butuh > b.stok ? angka(b.butuh - b.stok, 2) : '-'}</td></tr>))}
      </tbody></table></div>
  </Kotak>
)
