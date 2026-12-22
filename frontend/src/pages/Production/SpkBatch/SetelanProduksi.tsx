import { useMemo, useState, useEffect } from 'react'
import axiosInstance from '../../../utils/axiosConfig'
import { PageHeader } from '../../../components/ui/PageKit'
import NumberInput from '../../../components/ui/NumberInput'
import { Skeleton } from '../../../components/ui/Skeleton'
import { showError, showSuccess } from '../../../components/ui'
import { API, ISI, Isi, Kosong, Kotak, TD, TH, pesan, useAmbil } from './kit'

type Teks = string | number | null
interface Tangki { id?: number; nama: string; volume: Teks; hapus?: boolean }
interface Produk {
  product_id: number; kode: string; nama: string; uom: string; isi_karton: Teks; larutan_per_karton: Teks
  tank_id: number | null; umur_simpan_bulan: Teks; mesin: { machine_id: number | null; kapasitas: Teks; utama?: boolean }[]
}
export interface Setelan {
  toleransi: Teks; batas_waste: Teks; tangki: Tangki[]; produk: Produk[]
  mesin: { id: number; nama: string; kode: string; nomor: string | null }[]
}

const lengkap = (p: Produk) => !!(p.isi_karton && p.larutan_per_karton && p.tank_id && p.umur_simpan_bulan && p.mesin.some((m) => Number(m.kapasitas) > 0))

export default function SetelanProduksi() {
  const { data, setData, memuat } = useAmbil<Setelan>('/setelan')
  const [ubah, setUbah] = useState<Set<number>>(new Set())
  const [kotor, setKotor] = useState(false)
  const [cari, setCari] = useState('')
  const [simpan, setSimpan] = useState(false)

  useEffect(() => {
    if (!kotor) return
    const tahan = (e: BeforeUnloadEvent) => { e.preventDefault() }
    window.addEventListener('beforeunload', tahan)
    return () => window.removeEventListener('beforeunload', tahan)
  }, [kotor])

  const setel = (d: Partial<Setelan>) => { setKotor(true); setData((l) => (l ? { ...l, ...d } : l)) }
  const produk = (id: number, d: Partial<Produk>) => {
    setUbah((u) => new Set(u).add(id))
    setel({ produk: data!.produk.map((p) => (p.product_id === id ? { ...p, ...d } : p)) })
  }
  const tangki = (i: number, d: Partial<Tangki>) => setel({ tangki: data!.tangki.map((t, k) => (k === i ? { ...t, ...d } : t)) })

  const tampil = useMemo(() => {
    const q = cari.trim().toLowerCase()
    return (data?.produk || []).filter((p) => !q || p.nama.toLowerCase().includes(q) || p.kode.toLowerCase().includes(q))
  }, [data, cari])

  const kirim = async () => {
    setSimpan(true)
    try {
      const r = await axiosInstance.put(`${API}/setelan`, {
        toleransi: data!.toleransi, batas_waste: data!.batas_waste, tangki: data!.tangki.filter((t) => t.id || !t.hapus),
        produk: data!.produk.filter((p) => ubah.has(p.product_id)),
      })
      setData(r.data)
      setUbah(new Set())
      setKotor(false)
      showSuccess('Setelan produksi tersimpan')
    } catch (e) {
      showError(pesan(e, 'Setelan gagal disimpan'))
    } finally {
      setSimpan(false)
    }
  }

  if (memuat || !data) return <div className="space-y-4 p-6"><Skeleton className="h-10 w-72" /><Skeleton className="h-64 w-full" /></div>
  const jumlahLengkap = data.produk.filter(lengkap).length

  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="PRODUKSI · SETELAN" title="Setelan produksi"
        subtitle="Diisi sekali sebelum SPK dibuat, lalu dipakai otomatis di semua layar."
        actions={<button type="button" className="btn-primary disabled:opacity-50" disabled={!kotor || simpan} onClick={kirim}>{simpan ? 'Menyimpan...' : 'Simpan setelan'}</button>} />

      <div className="grid gap-4 lg:grid-cols-2">
        <Kotak judul="Aturan umum">
          <div className="grid gap-4 p-4 sm:grid-cols-2">
            <Isi label="Toleransi tutup SPK (%)" bantu="Di luar batas muncul peringatan, tetap boleh dilanjutkan.">
              <NumberInput className={ISI} min={0} decimals={2} value={data.toleransi} onChange={(e) => setel({ toleransi: e.target.value })} />
            </Isi>
            <Isi label="Batas waste per bahan (%)" bantu="Di atas batas, angkanya merah di layar dan laporan.">
              <NumberInput className={ISI} min={0} decimals={2} value={data.batas_waste} onChange={(e) => setel({ batas_waste: e.target.value })} />
            </Isi>
          </div>
        </Kotak>
        <Kotak judul="Tangki mixing" aksi={<button type="button" className="btn-secondary" onClick={() => setel({ tangki: [...data.tangki, { nama: `Tangki mixing ${data.tangki.length + 1}`, volume: null }] })}>Tambah tangki</button>}>
          <div className="space-y-2 p-4">
            {data.tangki.filter((t) => !t.hapus).length === 0 && <p className="py-3 text-center text-sm text-gray-500 dark:text-gray-400">Belum ada tangki. Tambahkan dulu, ukuran batch dihitung dari volumenya.</p>}
            {data.tangki.map((t, i) => !t.hapus && (
              <div key={t.id ?? `b${i}`} className="flex items-center gap-2">
                <input aria-label="Nama tangki" className={ISI} value={t.nama} onChange={(e) => tangki(i, { nama: e.target.value })} />
                <div className="relative w-40 flex-none">
                  <NumberInput aria-label="Volume kerja" placeholder="Volume" className={`${ISI} pr-8 text-right`} min={0} decimals={2} value={t.volume} onChange={(e) => tangki(i, { volume: e.target.value })} />
                  <span className="pointer-events-none absolute right-3 top-2 text-sm text-gray-400">L</span>
                </div>
                <button type="button" className="px-2 text-sm text-red-600 hover:underline dark:text-red-400" onClick={() => tangki(i, { hapus: true })}>Hapus</button>
              </div>
            ))}
          </div>
        </Kotak>
      </div>

      <Kotak judul={`Larutan dan kecepatan per produk (${jumlahLengkap} dari ${data.produk.length} lengkap)`}
        aksi={<input type="search" className={`${ISI} max-w-xs`} placeholder="Cari produk" value={cari} onChange={(e) => setCari(e.target.value)} />}>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
            <thead className="bg-gray-50 dark:bg-gray-900"><tr>
              <th className={TH}>Produk</th><th className={TH}>Isi karton</th><th className={TH}>Larutan per karton (L)</th><th className={TH}>Tangki</th>
              <th className={TH}>Umur simpan (bulan)</th><th className={TH}>Mesin dan kapasitas per jam</th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {tampil.length === 0 && <Kosong kolom={6}>Tidak ada produk yang cocok</Kosong>}
              {tampil.map((p) => (
                <tr key={p.product_id} className="align-top">
                  <td className={`${TD} min-w-[220px]`}><div className="font-medium">{p.nama}</div><div className="text-xs text-gray-500">{p.kode}{lengkap(p) ? '' : ' · belum lengkap'}</div></td>
                  <td className={TD}><NumberInput aria-label="Isi karton" className={`${ISI} !w-24 text-right`} min={0} decimals={0} value={p.isi_karton} onChange={(e) => produk(p.product_id, { isi_karton: e.target.value })} /></td>
                  <td className={TD}><NumberInput aria-label="Larutan per karton" className={`${ISI} !w-28 text-right`} min={0} decimals={6} value={p.larutan_per_karton} onChange={(e) => produk(p.product_id, { larutan_per_karton: e.target.value })} /></td>
                  <td className={TD}>
                    <select aria-label="Tangki" className={`${ISI} !w-40`} value={p.tank_id ?? ''} onChange={(e) => produk(p.product_id, { tank_id: e.target.value ? Number(e.target.value) : null })}>
                      <option value="">Pilih tangki</option>
                      {data.tangki.filter((t) => t.id && !t.hapus).map((t) => <option key={t.id} value={t.id}>{t.nama}</option>)}
                    </select>
                  </td>
                  <td className={TD}><NumberInput aria-label="Umur simpan" className={`${ISI} !w-24 text-right`} min={0} decimals={0} value={p.umur_simpan_bulan} onChange={(e) => produk(p.product_id, { umur_simpan_bulan: e.target.value })} /></td>
                  <td className={`${TD} min-w-[320px] space-y-1.5`}>
                    {p.mesin.map((m, i) => (
                      <div key={i} className="flex items-center gap-2">
                        <select aria-label="Mesin" className={ISI} value={m.machine_id ?? ''} onChange={(e) => produk(p.product_id, { mesin: p.mesin.map((x, k) => (k === i ? { ...x, machine_id: Number(e.target.value) || null } : x)) })}>
                          <option value="">Pilih mesin</option>
                          {data.mesin.map((x) => <option key={x.id} value={x.id} disabled={p.mesin.some((y, k) => k !== i && y.machine_id === x.id)}>{x.nama}</option>)}
                        </select>
                        <NumberInput aria-label="Kapasitas per jam" placeholder={`${p.uom}/jam`} className={`${ISI} !w-28 flex-none text-right`} min={0} decimals={2} value={Number(m.kapasitas) === 0 && typeof m.kapasitas === 'number' ? '' : m.kapasitas} onChange={(e) => produk(p.product_id, { mesin: p.mesin.map((x, k) => (k === i ? { ...x, kapasitas: e.target.value } : x)) })} />
                        <button type="button" className="text-sm text-red-600 hover:underline dark:text-red-400" onClick={() => produk(p.product_id, { mesin: p.mesin.filter((_, k) => k !== i) })}>Hapus</button>
                      </div>
                    ))}
                    <button type="button" className="text-sm font-medium text-primary-700 hover:underline dark:text-primary-400" onClick={() => produk(p.product_id, { mesin: [...p.mesin, { machine_id: null, kapasitas: null }] })}>Tambah mesin</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Kotak>
    </div>
  )
}
