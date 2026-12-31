import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import axiosInstance from '../../../utils/axiosConfig'
import { PageHeader } from '../../../components/ui/PageKit'
import NumberInput from '../../../components/ui/NumberInput'
import SearchableSelect from '../../../components/SearchableSelect'
import { showError, showSuccess } from '../../../components/ui'
import type { Setelan } from './SetelanProduksi'
import { namaBulan } from './RencanaBulanan'
import { PilihBom, TabelBahan, type Bahan } from './spkKit'
import { API, Baris, ISI, Isi, Kotak, angka, hariIni, n, pesan, tgl, useAmbil } from './kit'

interface Rencana { id: number; bulan: string; product_id: number; nama: string; kode: string; uom: string; mulai: string; selesai: string; jumlah: number; sisa: number; asal: string[] }
interface Pilihan { jenis: { kode: string; nama: string }[]; bagian: string[]; rencana: Rencana[] }
const NAMA_BAGIAN: Record<string, string> = { EPD: 'EPD, End Product', CVT: 'CVT, Converting' }

export default function BuatSpk() {
  const buka = useNavigate()
  const [cari] = useSearchParams()
  const { data: pilihan } = useAmbil<Pilihan>('/pilihan')
  const { data: setelan } = useAmbil<Setelan>('/setelan')
  const [f, setF] = useState({ jenis: 'produksi', rencana_id: null as number | null, product_id: null as number | null, bom_id: null as number | null, quantity: '' as string | number, kode_bagian: 'EPD', machine_id: '' as number | string, mulai: hariIni(), selesai: '', catatan: '' })
  const [bahan, setBahan] = useState<Bahan[]>([])
  const [simpan, setSimpan] = useState(false)
  const ubah = (d: Partial<typeof f>) => setF((l) => ({ ...l, ...d }))
  const dev = f.jenis !== 'produksi'
  const r = pilihan?.rencana.find((x) => x.id === f.rencana_id)
  const productId = dev ? f.product_id : r?.product_id ?? null
  const mesinUtama = (id: number | null) => setelan?.produk.find((x) => x.product_id === id)?.mesin[0]?.machine_id

  const pilihRencana = (id: number | null) => {
    const x = pilihan?.rencana.find((i) => i.id === id)
    ubah(x ? { rencana_id: id, bom_id: null, quantity: x.sisa, mulai: x.mulai < hariIni() ? hariIni() : x.mulai, selesai: x.selesai < hariIni() ? '' : x.selesai, machine_id: mesinUtama(x.product_id) ?? '' } : { rencana_id: null, bom_id: null, quantity: '' })
  }
  const dariUrl = Number(cari.get('rencana')) || null
  useEffect(() => { if (pilihan && setelan && dariUrl) pilihRencana(dariUrl) }, [pilihan, setelan, dariUrl]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!productId || dev || n(f.quantity) <= 0) { setBahan([]); return }
    let batal = false
    const t = setTimeout(() => {
      axiosInstance.get(`${API}/kebutuhan`, { params: { product_id: productId, bom_id: f.bom_id || undefined, quantity: n(f.quantity) } })
        .then((x) => { if (!batal) setBahan(x.data.bahan) }).catch((e) => { if (!batal) showError(pesan(e, 'Kebutuhan bahan gagal dihitung')) })
    }, 300)
    return () => { batal = true; clearTimeout(t) }
  }, [productId, f.bom_id, f.quantity, dev])

  const lebih = !!r && n(f.quantity) > r.sisa
  const siap = !!productId && !!f.machine_id && !!f.mulai && (dev || (n(f.quantity) > 0 && !lebih))
  const opsi = useMemo(() => (pilihan?.rencana || []).map((x) => ({ id: x.id, code: namaBulan(x.bulan), name: x.nama })), [pilihan])

  const kirim = async () => {
    setSimpan(true)
    try {
      const x = await axiosInstance.post(`${API}/spk`, { ...f, quantity: n(f.quantity), selesai: f.selesai || null })
      showSuccess(`${x.data.nomor} terbit. Lanjutkan dengan membagi ke WO.`)
      buka(`/app/production/spk/${x.data.id}/wo`)
    } catch (e) { showError(pesan(e, 'SPK gagal disimpan')); setSimpan(false) }
  }

  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="PRODUKSI · SPK" title="Buat SPK" subtitle="Ambil satu barang dari rencana bulanan, tentukan BOM, jumlah, dan jadwalnya."
        actions={<button type="button" className="btn-primary disabled:opacity-50" disabled={!siap || simpan} onClick={kirim}>{simpan ? 'Menyimpan...' : 'Terbitkan SPK'}</button>} />
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2"><Kotak judul="Perintah kerja">
          <div className="grid gap-4 p-4 sm:grid-cols-2">
            <Isi label="Jenis SPK" bantu={dev ? 'Tidak lewat rencana bulanan dan tidak menghasilkan barang jadi, biayanya ke R&D' : undefined}>
              <select className={ISI} value={f.jenis} onChange={(e) => ubah({ jenis: e.target.value, rencana_id: null, product_id: null, bom_id: null, quantity: '' })}>{(pilihan?.jenis || []).map((j) => <option key={j.kode} value={j.kode}>{j.nama}</option>)}</select>
            </Isi>
            {dev ? <Isi label="Barang"><SearchableSelect options={(setelan?.produk || []).map((p) => ({ id: p.product_id, code: p.kode, name: p.nama }))} value={f.product_id} placeholder="Pilih barang" onChange={(v) => { const id = v ? Number(v) : null; ubah({ product_id: id, bom_id: null, machine_id: mesinUtama(id) ?? f.machine_id }) }} /></Isi>
              : <Isi label="Barang dari rencana bulanan" bantu={pilihan && !pilihan.rencana.length ? 'Tidak ada sisa rencana. Tambah barang di Rencana Bulanan dulu.' : undefined}><SearchableSelect options={opsi} value={f.rencana_id} placeholder="Pilih barang" onChange={(v) => pilihRencana(v ? Number(v) : null)} /></Isi>}
            <PilihBom productId={productId} value={f.bom_id} onChange={(v) => ubah({ bom_id: v })} />
            {!dev && <Isi label={`Jumlah${r ? ` (${r.uom})` : ''}`} bantu={lebih ? <span className="text-red-600 dark:text-red-400">Sisa rencana {angka(r!.sisa)} {r!.uom}</span> : undefined}><NumberInput aria-label="Jumlah" className={ISI} min={0} decimals={2} value={f.quantity} onChange={(e) => ubah({ quantity: e.target.value })} /></Isi>}
            <Isi label="Rencana mulai"><input type="date" className={ISI} value={f.mulai} onChange={(e) => ubah({ mulai: e.target.value })} /></Isi>
            <Isi label="Target selesai"><input type="date" className={ISI} min={f.mulai} value={f.selesai} onChange={(e) => ubah({ selesai: e.target.value })} /></Isi>
            <Isi label="Bagian"><select className={ISI} value={f.kode_bagian} onChange={(e) => ubah({ kode_bagian: e.target.value })}>{(pilihan?.bagian || []).map((b) => <option key={b} value={b}>{NAMA_BAGIAN[b] || b}</option>)}</select></Isi>
            <Isi label="Mesin utama" bantu="Bisa diganti per WO"><select className={ISI} value={f.machine_id} onChange={(e) => ubah({ machine_id: Number(e.target.value) || '' })}><option value="">Pilih mesin</option>{(setelan?.mesin || []).map((m) => <option key={m.id} value={m.id}>{m.nama}</option>)}</select></Isi>
            <Isi label="Catatan" className="sm:col-span-2"><textarea rows={2} className={ISI} value={f.catatan} onChange={(e) => ubah({ catatan: e.target.value })} /></Isi>
          </div>
        </Kotak></div>
        {!dev && <Kotak judul="Rencananya">
          <div className="p-4">{r ? <>
            <Baris label="Bulan">{namaBulan(r.bulan)}</Baris>
            <Baris label="Asal">{r.asal.join(', ')}</Baris>
            <Baris label="Jadwal">{tgl(r.mulai)} sampai {tgl(r.selesai)}</Baris>
            <Baris label="Jumlah rencana">{angka(r.jumlah)} {r.uom}</Baris>
            <Baris label="Belum punya SPK">{angka(r.sisa)} {r.uom}</Baris>
            <Baris label="Sisa setelah SPK ini" merah={lebih}>{angka(r.sisa - n(f.quantity))} {r.uom}</Baris>
          </> : <p className="text-sm text-gray-500 dark:text-gray-400">Pilih barang untuk melihat rencananya</p>}</div>
        </Kotak>}
      </div>
      {!dev && <TabelBahan judul="Kebutuhan bahan menurut BOM" bahan={bahan} />}
    </div>
  )
}
