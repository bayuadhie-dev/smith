import { useEffect, useState } from 'react'
import axiosInstance from '../../utils/axiosConfig'
import NumberInput from '../../components/ui/NumberInput'

interface Baris { id: number; kode: string; nama: string; jumlah: number; satuan: string; bom_number: string | null; berulang: boolean; isi: Baris[] }
interface Rincian { jumlah: number; satuan: string; baris: Baris[]; bahan_baku: { kode: string; nama: string; jumlah: number; satuan: string }[] }

const angka = (n: number) => n.toLocaleString('id-ID', { maximumFractionDigits: 4 })
const ratakan = (baris: Baris[], tingkat = 0): (Baris & { tingkat: number })[] =>
  baris.flatMap((b) => [{ ...b, tingkat }, ...ratakan(b.isi, tingkat + 1)])

/** One BOM opened through its semi-finished goods down to raw materials. */
export default function RincianBom({ bomId }: { bomId: number }) {
  const [d, setD] = useState<Rincian | null>(null)
  const [jumlah, setJumlah] = useState('')
  const [galat, setGalat] = useState('')

  useEffect(() => {
    let batal = false
    const t = setTimeout(() => {
      axiosInstance.get(`/api/boms/${bomId}/rincian`, { params: Number(jumlah) > 0 ? { jumlah: Number(jumlah) } : {} })
        .then((r) => { if (!batal) { setD(r.data); setGalat('') } })
        .catch((e) => { if (!batal) setGalat(e?.response?.data?.error || 'Rincian BOM gagal dimuat') })
    }, jumlah ? 400 : 0)
    return () => { batal = true; clearTimeout(t) }
  }, [bomId, jumlah])

  if (galat) return <p className="py-3 text-sm text-red-700 dark:text-red-300">{galat}</p>
  if (!d) return <p className="py-3 text-sm text-gray-500 dark:text-gray-400">Memuat rincian...</p>
  return (
    <div className="space-y-4 text-sm">
      <label className="flex flex-wrap items-center gap-2">
        <span>Kebutuhan untuk</span>
        <span className="w-32"><NumberInput className="input-field text-right" aria-label="Jumlah produk" value={jumlah || String(d.jumlah)} onChange={(e: any) => setJumlah(e.target.value)} /></span>
        <span>{d.satuan}</span>
      </label>
      <div className="overflow-x-auto">
        <table className="w-full">
          <thead><tr className="border-b border-gray-200 text-left text-xs text-gray-500 dark:border-gray-700 dark:text-gray-400">
            <th className="py-2 pr-3 font-medium">Barang</th><th className="py-2 pr-3 text-right font-medium">Jumlah</th><th className="py-2 font-medium">Satuan</th>
          </tr></thead>
          <tbody>
            {ratakan(d.baris).map((b, i) => (
              <tr key={`${b.id}-${i}`} className="border-b border-gray-100 dark:border-gray-700/50">
                <td className="py-1.5 pr-3" style={{ paddingLeft: b.tingkat * 24 }}>
                  <span className={b.isi.length ? 'font-semibold' : ''}>{b.nama}</span>
                  <span className="ml-2 text-xs text-gray-500 dark:text-gray-400">{b.kode}{b.bom_number ? `, BOM ${b.bom_number}` : ''}</span>
                  {b.berulang && <span className="ml-2 text-xs text-red-700 dark:text-red-300">BOM ini memakai dirinya sendiri</span>}
                </td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{angka(b.jumlah)}</td>
                <td className="py-1.5">{b.satuan}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <details>
        <summary className="cursor-pointer text-primary-700 dark:text-primary-300">Total bahan baku ({d.bahan_baku.length})</summary>
        <ul className="mt-2 divide-y divide-gray-100 dark:divide-gray-700/50">
          {d.bahan_baku.map((b) => (
            <li key={`${b.kode}-${b.satuan}`} className="flex justify-between gap-4 py-1.5"><span>{b.nama}</span><span className="whitespace-nowrap tabular-nums">{angka(b.jumlah)} {b.satuan}</span></li>
          ))}
        </ul>
      </details>
    </div>
  )
}
