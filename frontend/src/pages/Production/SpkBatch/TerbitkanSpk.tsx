import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import axiosInstance from '../../../utils/axiosConfig'
import { PageHeader } from '../../../components/ui/PageKit'
import NumberInput from '../../../components/ui/NumberInput'
import SearchableSelect from '../../../components/SearchableSelect'
import { confirmDialog, showError, showSuccess } from '../../../components/ui'
import type { Setelan } from './SetelanProduksi'
import { API, Baris, ISI, Isi, Kosong, Kotak, TD, TH, angka, hariIni, n, pesan, useAmbil } from './kit'

interface Pilihan {
  jenis: { kode: string; nama: string }[]; bagian: string[]
  sales_orders: { id: number; nomor: string; customer: string | null; items: { product_id: number; quantity: number; uom: string }[] }[]
}
interface Hitungan {
  isi_karton: number | null; uom: string; volume_tangki: number | null; tangki: string | null; larutan_per_karton: number | null
  karton_dari_tangki: number | null; karton_per_batch: number; jumlah_spk: number; total_karton: number; total_fg: number
  selisih_pesanan: number; spk: { nomor_spk: string; karton: number; target: number; tanggal: string }[]
}
interface PilihanBom { id: number; nama: string; utama: boolean; versi: string; nomor: string; keterangan: string | null }
const NAMA_BAGIAN: Record<string, string> = { EPD: 'EPD, End Product', CVT: 'CVT, Converting' }

export default function TerbitkanSpk() {
  const buka = useNavigate()
  const { data: pilihan } = useAmbil<Pilihan>('/pilihan')
  const { data: setelan } = useAmbil<Setelan>('/setelan')
  const [f, setF] = useState({ sales_order_id: null as number | null, product_id: null as number | null, bom_id: null as number | null, quantity: '' as string | number, jenis: 'produksi', kode_bagian: 'EPD', machine_id: '' as number | string, mulai: hariIni(), karton_per_batch: '' as string | number })
  const [baris, setBaris] = useState<{ karton?: string | number; tanggal?: string }[] | null>(null)
  const [h, setH] = useState<Hitungan | null>(null)
  const [galat, setGalat] = useState('')
  const [simpan, setSimpan] = useState(false)
  const giliran = useRef(0)

  const [bom, setBom] = useState<PilihanBom[]>([])
  useEffect(() => {
    setBom([])
    setF((l) => (l.bom_id === null ? l : { ...l, bom_id: null }))
    if (!f.product_id) return
    let batal = false
    axiosInstance.get(`${API}/bom`, { params: { product_id: f.product_id } })
      .then((r) => { if (!batal) setBom(r.data.bom) })
      .catch((e) => { if (!batal) showError(pesan(e, 'Pilihan BOM gagal dimuat')) })
    return () => { batal = true }
  }, [f.product_id])
  const bomDipakai = bom.find((b) => (f.bom_id ? b.id === f.bom_id : b.utama))

  const ubah = (d: Partial<typeof f>) => { setF((l) => ({ ...l, ...d })); setBaris(null) }
  const so = pilihan?.sales_orders.find((s) => s.id === f.sales_order_id)
  const dev = f.jenis !== 'produksi'
  const produk = useMemo(() => {
    const isi = so ? new Set(so.items.map((i) => i.product_id)) : null
    return (setelan?.produk || []).filter((p) => !isi || isi.has(p.product_id)).map((p) => ({ id: p.product_id, code: p.kode, name: p.nama }))
  }, [setelan, so])

  const pilihProduk = (id: number | null, order = so) => {
    const p = setelan?.produk.find((x) => x.product_id === id)
    const jumlah = order?.items.filter((i) => i.product_id === id).reduce((t, i) => t + i.quantity, 0)
    ubah({ product_id: id, machine_id: p?.mesin[0]?.machine_id ?? f.machine_id, karton_per_batch: '', ...(jumlah ? { quantity: jumlah } : {}) })
  }

  const badan = (mode: string) => ({
    ...f, mode, karton_per_batch: f.karton_per_batch || null,
    baris: baris?.map((b) => ({ karton: b.karton === '' ? null : b.karton, tanggal: b.tanggal })),
  })
  const siap = !!f.product_id && !!f.machine_id && !!f.mulai && (dev || n(f.quantity) > 0)
  const kunci = JSON.stringify(badan('simulasi'))
  useEffect(() => {
    const ini = ++giliran.current
    setGalat('')
    if (!siap) { setH(null); return }
    const t = setTimeout(async () => {
      try {
        const r = await axiosInstance.post(API, JSON.parse(kunci), { diam: true })
        if (ini === giliran.current) setH(r.data)
      } catch (e) {
        if (ini === giliran.current) { setH(null); setGalat(pesan(e, 'Hitungan SPK gagal dimuat')) }
      }
    }, 350)
    return () => clearTimeout(t)
  }, [kunci, siap])

  // Begitu satu baris disentuh, seluruh baris dikunci ke yang tampil di layar.
  const ubahBaris = (i: number, d: { karton?: string | number; tanggal?: string }) =>
    setBaris((baris || h!.spk.map((s) => ({ karton: s.karton, tanggal: s.tanggal }))).map((b, k) => (k === i ? { ...b, ...d } : b)))

  const kirim = async (mode: 'draft' | 'terbit') => {
    if (mode === 'terbit' && !(await confirmDialog(`${h!.jumlah_spk} SPK akan terbit dan langsung bisa diisi produksi.`, { title: 'Terbitkan SPK', confirmText: 'Terbitkan', cancelText: 'Kembali', danger: false }))) return
    setSimpan(true)
    try {
      const r = await axiosInstance.post(API, badan(mode))
      showSuccess(mode === 'terbit' ? `${r.data.jumlah_spk} SPK terbit` : `${r.data.jumlah_spk} SPK tersimpan sebagai draft`)
      buka('/app/production/spk')
    } catch (e) {
      showError(pesan(e, 'SPK gagal disimpan'))
    } finally {
      setSimpan(false)
    }
  }

  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="PRODUKSI · TERBITKAN SPK" title="Terbitkan SPK" subtitle="Satu SPK untuk satu batch. Jumlah batch dihitung dari ukuran tangki."
        actions={<>
          <button type="button" className="btn-secondary disabled:opacity-50" disabled={!h || simpan} onClick={() => kirim('draft')}>Simpan draft</button>
          <button type="button" className="btn-primary disabled:opacity-50" disabled={!h || simpan} onClick={() => kirim('terbit')}>{h ? `Terbitkan ${h.jumlah_spk} SPK` : 'Terbitkan SPK'}</button>
        </>} />
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <Kotak judul="Pesanan dan produk">
            <div className="grid gap-4 p-4 sm:grid-cols-2">
              <Isi label="Sales order" bantu="Kosongkan untuk stok atau trial">
                <SearchableSelect options={(pilihan?.sales_orders || []).map((s) => ({ id: s.id, name: s.customer ? `${s.nomor} · ${s.customer}` : s.nomor }))} value={f.sales_order_id} placeholder="Pilih sales order"
                  onChange={(v) => {
                    const o = pilihan?.sales_orders.find((s) => s.id === v)
                    ubah({ sales_order_id: v ? Number(v) : null, ...(o && !o.items.some((i) => i.product_id === f.product_id) ? { product_id: null } : {}) })
                    const satu = o && new Set(o.items.map((i) => i.product_id)).size === 1 ? o.items[0].product_id : null
                    if (satu) { setF((l) => ({ ...l, sales_order_id: Number(v) })); const p = setelan?.produk.find((x) => x.product_id === satu); setF((l) => ({ ...l, product_id: satu, machine_id: p?.mesin[0]?.machine_id ?? l.machine_id, quantity: o!.items.reduce((t, i) => t + i.quantity, 0) })) }
                  }} />
              </Isi>
              <Isi label="Produk"><SearchableSelect options={produk} value={f.product_id} placeholder="Pilih produk" onChange={(v) => pilihProduk(v ? Number(v) : null)} /></Isi>
              {bom.length > 1 && <Isi label="BOM" bantu={bomDipakai?.keterangan || undefined}>
                <select aria-label="BOM" className={ISI} value={f.bom_id ?? ''} onChange={(e) => ubah({ bom_id: Number(e.target.value) || null })}>
                  {bom.map((b) => <option key={b.id} value={b.utama ? '' : b.id}>{b.nama} (v{b.versi})</option>)}
                </select>
              </Isi>}
              <Isi label="Jumlah pesanan" bantu={h ? `Dalam ${h.uom}` : undefined}><NumberInput className={ISI} min={0} decimals={2} disabled={dev} value={dev ? '' : f.quantity} onChange={(e) => ubah({ quantity: e.target.value })} /></Isi>
              <Isi label="Jenis SPK" bantu={dev ? 'Tidak menghasilkan barang jadi, biayanya ke R&D' : undefined}>
                <select className={ISI} value={f.jenis} onChange={(e) => ubah({ jenis: e.target.value })}>{(pilihan?.jenis || []).map((j) => <option key={j.kode} value={j.kode}>{j.nama}</option>)}</select>
              </Isi>
              <Isi label="Bagian"><select className={ISI} value={f.kode_bagian} onChange={(e) => ubah({ kode_bagian: e.target.value })}>{(pilihan?.bagian || []).map((b) => <option key={b} value={b}>{NAMA_BAGIAN[b] || b}</option>)}</select></Isi>
              <Isi label="Mesin"><select className={ISI} value={f.machine_id} onChange={(e) => ubah({ machine_id: Number(e.target.value) || '' })}><option value="">Pilih mesin</option>{(setelan?.mesin || []).map((m) => <option key={m.id} value={m.id}>{m.nama}</option>)}</select></Isi>
              <Isi label="Rencana mulai"><input type="date" className={ISI} value={f.mulai} onChange={(e) => ubah({ mulai: e.target.value })} /></Isi>
            </div>
          </Kotak>
        </div>
        <Kotak judul="Ukuran batch">
          <div className="p-4">
            <Baris label="Volume tangki">{h?.volume_tangki ? `${angka(h.volume_tangki)} L` : 'Belum diisi'}</Baris>
            <Baris label="Larutan per karton">{h?.larutan_per_karton ? `${angka(h.larutan_per_karton, 6)} L` : 'Belum diisi'}</Baris>
            <Isi className="my-2" label="Ukuran batch (karton)" bantu={h?.karton_dari_tangki && h.volume_tangki && h.larutan_per_karton ? `${angka(h.volume_tangki)} / ${angka(h.larutan_per_karton, 6)} = ${angka(h.volume_tangki / h.larutan_per_karton, 1)}, dibulatkan ke bawah. Boleh diubah.` : 'Terisi otomatis kalau tangki dan larutan sudah disetel.'}>
              <NumberInput className={ISI} min={0} decimals={0} disabled={dev} placeholder={h?.karton_dari_tangki ? String(h.karton_dari_tangki) : ''} value={f.karton_per_batch} onChange={(e) => ubah({ karton_per_batch: e.target.value })} />
            </Isi>
            {!dev && h && <Baris label="Setara">{angka(h.karton_per_batch)} karton x {angka(h.isi_karton)} {h.uom}</Baris>}
            <Baris label="Larutan dipakai">{h?.volume_tangki ? `${angka(h.volume_tangki)} L, satu tangki penuh` : '-'}</Baris>
          </div>
        </Kotak>
      </div>
      {galat && <p role="alert" className="rounded-md bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-900/30 dark:text-red-300">{galat}</p>}
      <Kotak judul="SPK yang akan terbit" aksi={h && !dev ? <span className="text-xs text-gray-500 dark:text-gray-400">{h.selisih_pesanan >= 0 ? 'Lebih' : 'Kurang'} {angka(Math.abs(h.selisih_pesanan))} {h.uom} dari pesanan</span> : undefined}>
        <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH}>Nomor SPK</th><th className={`${TH} text-right`}>Karton</th><th className={`${TH} text-right`}>Target FG</th><th className={TH}>Rencana mulai</th><th className={TH}>Nomor batch</th></tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {!h && <Kosong kolom={5}>{galat ? 'Belum bisa dihitung' : 'Lengkapi produk, jumlah pesanan, dan mesin untuk melihat SPK-nya'}</Kosong>}
            {h?.spk.map((s, i) => (
              <tr key={s.nomor_spk}>
                <td className={`${TD} font-medium`}>{s.nomor_spk}</td>
                <td className={`${TD} text-right`}>{dev ? '-' : <NumberInput aria-label={`Karton ${s.nomor_spk}`} className={`${ISI} ml-auto block !w-24 text-right`} min={1} decimals={0} value={baris?.[i]?.karton ?? s.karton} onChange={(e) => ubahBaris(i, { karton: e.target.value })} />}</td>
                <td className={`${TD} text-right tabular-nums`}>{angka(s.target)} {h.uom}</td>
                <td className={TD}><input type="date" aria-label={`Tanggal ${s.nomor_spk}`} className={`${ISI} !w-40`} value={baris?.[i]?.tanggal ?? s.tanggal} onChange={(e) => e.target.value && ubahBaris(i, { tanggal: e.target.value })} /></td>
                <td className={`${TD} text-gray-500`}>Diisi produksi</td>
              </tr>
            ))}
          </tbody>
          {h && <tfoot className="bg-gray-50 dark:bg-gray-900"><tr><td className={`${TD} font-semibold`}>{h.jumlah_spk} SPK</td><td className={`${TD} text-right font-semibold tabular-nums`}>{angka(h.total_karton)}</td><td className={`${TD} text-right font-semibold tabular-nums`}>{angka(h.total_fg)} {h.uom}</td><td colSpan={2} /></tr></tfoot>}
        </table></div>
      </Kotak>
    </div>
  )
}
