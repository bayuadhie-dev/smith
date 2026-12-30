import { n } from '../SpkBatch/kit'

export const API = '/api/laporan-harian-produksi'
export const HALAMAN = '/app/production/laporan-harian'

export type Kelompok = 'kain' | 'ingredient' | 'packaging'
export const KELOMPOK: { kode: Kelompok; label: string }[] = [
  { kode: 'kain', label: 'Kain' }, { kode: 'ingredient', label: 'Ingredient' }, { kode: 'packaging', label: 'Packaging' }]
export type Output = 'grade_a' | 'grade_b' | 'grade_c' | 'setting_pack'
export const OUTPUT: { kode: Output; label: string }[] = [
  { kode: 'grade_a', label: 'Grade A' }, { kode: 'grade_b', label: 'Grade B' }, { kode: 'grade_c', label: 'Grade C' }, { kode: 'setting_pack', label: 'Setting pack' }]

export interface Bahan { konsumsi: number | null; satuan: string; kebutuhan: number | null; waste: number | null; persen: number | null }
export interface Trouble { awal: string; akhir: string; menit?: number; issue: string; bagian: string }
export interface Laporan extends Record<Output, number> {
  id: number; tanggal: string; shift: number; machine_id: number; mesin: string; product_id: number; produk: string; uom: string
  batch_id: number | null; nomor_spk: string | null; operator: string | null; mtc: string | null
  bahan: Record<Kelompok, Bahan>; trouble: Trouble[]; trouble_menit: number; catatan: string | null
}
export interface Standar { satuan: string; per_pack: number | null; bahan: string[] }

/** Minutes between two HH:MM times; past midnight counts to the next day. Null while a time is missing. */
export const menit = (awal: string, akhir: string) => {
  if (!awal || !akhir) return null
  const m = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5))
  return (m(akhir) - m(awal) + 1440) % 1440
}

/** Same rule as the server: consumption against the BOM need for Grade A. */
export const hitungWaste = (konsumsi: string | number | null, perPack: number | null, gradeA: number) => {
  if (perPack === null) return { kebutuhan: null, waste: null, persen: null }
  const kebutuhan = perPack * gradeA
  if (konsumsi === '' || konsumsi === null) return { kebutuhan, waste: null, persen: null }
  const waste = n(konsumsi) - kebutuhan
  return { kebutuhan, waste, persen: kebutuhan > 0 ? (waste / kebutuhan) * 100 : null }
}

export const troublePerBagian = (rows: Laporan[]) => {
  const out = new Map<string, number>()
  rows.forEach((r) => r.trouble.forEach((t) => out.set(t.bagian, (out.get(t.bagian) || 0) + (t.menit || 0))))
  return [...out.entries()].sort((a, b) => b[1] - a[1])
}
