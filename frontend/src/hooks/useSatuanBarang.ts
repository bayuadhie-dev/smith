import { useEffect, useState } from 'react'
import axiosInstance from '../utils/axiosConfig'

/** Satuan yang boleh dipilih untuk satu barang, beserta faktornya ke satuan dasar. */
export interface OpsiSatuan { code: string; factor: number }

interface Barang { material_id?: number | null; product_id?: number | null }

/** Kunci cache satu barang: bahan dan produk bisa ber-id sama. */
export const kunciSatuan = (b: Barang) =>
  b.material_id ? `m:${b.material_id}` : b.product_id ? `p:${b.product_id}` : ''

/** Faktor `code` ke satuan dasar; 1 bila tidak diketahui (= satuan dasar). */
export const faktorSatuan = (opsi: OpsiSatuan[] | undefined, code: string | null | undefined) =>
  opsi?.find((o) => o.code.toLowerCase() === (code || '').toLowerCase())?.factor ?? 1

// Dibagi antar-layar: satuan barang jarang berubah dalam satu sesi.
const cache: Record<string, OpsiSatuan[]> = {}

/**
 * Pilihan satuan per barang - hanya yang ada di master barangnya (satuan
 * utama, satuan kedua, dan konversi khusus barang itu). Temuan UAT
 * 2026-12-14: "di master dipilih Pcs dan Roll maka yang muncul hanya Pcs dan
 * Roll". Server menolak satuan di luar daftar ini.
 */
export function useSatuanBarang(barang: Barang[]) {
  const [peta, setPeta] = useState<Record<string, OpsiSatuan[]>>({})
  const kunci = Array.from(new Set(barang.map(kunciSatuan).filter(Boolean)))
  const sidik = kunci.join(',')

  useEffect(() => {
    for (const k of kunci) {
      if (peta[k]) continue
      if (cache[k]) { setPeta((p) => ({ ...p, [k]: cache[k] })); continue }
      const [jenis, id] = k.split(':')
      axiosInstance.get('/api/production/material-issues/satuan', {
        params: jenis === 'm' ? { material_id: id } : { product_id: id },
      })
        .then((r) => { cache[k] = r.data.options || []; setPeta((p) => ({ ...p, [k]: cache[k] })) })
        .catch(() => setPeta((p) => ({ ...p, [k]: [] })))
    }
  }, [sidik]) // eslint-disable-line react-hooks/exhaustive-deps

  return peta
}
