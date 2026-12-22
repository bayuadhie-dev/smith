import { useEffect, useState } from 'react'
import NumberInput from '../../../components/ui/NumberInput'
import { AccessibleModal } from '../../../components/ui'
import { ISI, Kosong, TD, TH, angka, bulat4, n, tgl, useAmbil } from './kit'

export interface Lot { location_id: number; lot: string; qty: number }
export interface StokLot { location_id: number; lokasi: string; lot: string | null; tersedia: number; masuk: string | null; kedaluwarsa: string | null }
export interface InfoLot { nama: string; uom: string; satuan: { uom: string; faktor: number }[]; lots: StokLot[] }

/** Lot terlama dulu sampai kebutuhannya terpenuhi. */
export function isiTerlama(lots: StokLot[], butuh: number): Lot[] {
  let sisa = bulat4(butuh)
  const out: Lot[] = []
  for (const l of lots) {
    if (sisa <= 0) break
    if (!l.lot) continue
    const qty = bulat4(Math.min(sisa, l.tersedia))
    out.push({ location_id: l.location_id, lot: l.lot, qty })
    sisa = bulat4(sisa - qty)
  }
  return out
}
const kunci = (l: { location_id: number; lot: string | null }) => `${l.location_id}|${l.lot ?? ''}`

export default function PilihLot({ barang, nama, butuh, awal, onPakai, onTutup }: {
  barang: { material_id: number | null; product_id: number | null }; nama: string; butuh: number; awal: Lot[]
  onPakai: (lots: Lot[]) => void; onTutup: () => void
}) {
  const { data } = useAmbil<InfoLot>('/lot', { material_id: barang.material_id || undefined, product_id: barang.product_id || undefined })
  const [faktor, setFaktor] = useState(1)
  const [isi, setIsi] = useState<Record<string, string | number>>({})
  useEffect(() => {
    if (!data) return
    setIsi(Object.fromEntries((awal.length ? awal : isiTerlama(data.lots, butuh)).map((l) => [kunci(l), l.qty])))
    // eslint-disable-next-line react-hooks/exhaustive-deps -- hanya saat data lot datang
  }, [data])

  const lots: Lot[] = (data?.lots || []).filter((l) => l.lot && n(isi[kunci(l)]) > 0).map((l) => ({ location_id: l.location_id, lot: l.lot!, qty: bulat4(n(isi[kunci(l)]) * faktor) }))
  const jumlah = bulat4(lots.reduce((t, l) => t + l.qty, 0))
  const lebih = (l: StokLot) => bulat4(n(isi[kunci(l)]) * faktor) > l.tersedia
  const salah = (data?.lots || []).some(lebih)
  const satuan = data?.satuan.find((s) => s.faktor === faktor)?.uom || data?.uom || ''
  const ganti = (baru: number) => { setIsi((l) => Object.fromEntries(Object.entries(l).map(([k, v]) => [k, v === '' ? '' : bulat4((n(v) * faktor) / baru)]))); setFaktor(baru) }

  return (
    <AccessibleModal isOpen onClose={onTutup} size="full" title={`Pilih lot: ${nama}`} footer={
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="text-sm text-gray-600 dark:text-gray-300">Terpilih <b className="tabular-nums">{angka(jumlah)} {data?.uom}</b>{jumlah !== bulat4(butuh) && `, sebelumnya ${angka(butuh)} ${data?.uom || ''}`}</span>
        <div className="flex gap-2"><button type="button" className="btn-secondary" onClick={onTutup}>Kembali</button>
          <button type="button" className="btn-primary disabled:opacity-50" disabled={salah || !jumlah} onClick={() => onPakai(lots)}>Pakai lot ini</button></div>
      </div>}>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-gray-600 dark:text-gray-300">Yang paling lama masuk di urutan atas. Boleh mengambil dari beberapa lot.</p>
        {data && data.satuan.length > 1 && <select aria-label="Satuan isian" className={`${ISI} !w-auto`} value={faktor} onChange={(e) => ganti(Number(e.target.value))}>{data.satuan.map((s) => <option key={s.uom} value={s.faktor}>{s.uom}{s.faktor !== 1 ? ` (1 = ${angka(s.faktor)} ${data.uom})` : ''}</option>)}</select>}
      </div>
      <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
        <thead><tr><th className={TH}>Nomor lot</th><th className={TH}>Lokasi</th><th className={TH}>Masuk</th><th className={TH}>Kedaluwarsa</th><th className={`${TH} text-right`}>Tersedia</th><th className={`${TH} text-right`}>Dipakai ({satuan})</th></tr></thead>
        <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
          {!data && <Kosong kolom={6}>Memuat lot...</Kosong>}
          {data?.lots.length === 0 && <Kosong kolom={6}>Tidak ada stok di Area Produksi. Minta gudang mengirim bahannya dulu.</Kosong>}
          {data?.lots.map((l) => (
            <tr key={kunci(l)}>
              <td className={`${TD} font-medium`}>{l.lot || <span className="font-normal text-red-600 dark:text-red-400">Belum bernomor lot</span>}</td><td className={TD}>{l.lokasi}</td><td className={TD}>{tgl(l.masuk)}</td><td className={TD}>{tgl(l.kedaluwarsa)}</td>
              <td className={`${TD} text-right tabular-nums`}>{angka(l.tersedia)} {data.uom}</td>
              <td className={`${TD} text-right`}><NumberInput aria-label={`Dipakai dari ${l.lot || 'stok tanpa lot'}`} disabled={!l.lot} className={`${ISI} ml-auto block !w-32 text-right ${lebih(l) ? '!border-red-500' : ''}`} min={0} decimals={4} value={isi[kunci(l)] ?? ''} onChange={(e) => { const v = e.target.value; setIsi((x) => ({ ...x, [kunci(l)]: v })) }} />{lebih(l) && <span className="text-xs text-red-600 dark:text-red-400">Melebihi stok</span>}</td>
            </tr>
          ))}
        </tbody></table></div>
    </AccessibleModal>
  )
}
