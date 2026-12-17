import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { TrashIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../../utils/axiosConfig'
import LoadingSpinner from '../../../components/Common/LoadingSpinner'
import SearchableSelect from '../../../components/SearchableSelect'
import NumberInput from '../../../components/ui/NumberInput'
import { PageHeader } from '../../../components/ui/PageKit'
import { showError, showSuccess } from '../../../components/ui'
import { SpandukUjiCoba, angka } from './umum'

/** Sales menyusun surat jalan dari barang SO yang belum dikirim, satu baris
 *  per PO. Untuk private label satu barang bisa dipecah per batch (rentang
 *  karton). Tidak ada harga di layar ini. */

interface Sumber {
  sales_order_item_id: number; so_number: string; po_number: string | null; qty_po: number; sisa_barang: number; uom: string
  kode: string; barang: string; isi_karton: number | null; kg_karton: number | null; m3_karton: number | null
}
interface Baris {
  kunci: number; sales_order_item_id: number; po_number: string; barang: string; uom: string; so_number: string
  qty: string; karton: string; berat_kg: string; kubikasi_m3: string; batch: string; karton_dari: string; karton_sampai: string; exp: string
}

let urut = 0
const bulat = (n: number, d = 2) => String(Math.round(n * 10 ** d) / 10 ** d)
const hariIni = () => new Date().toLocaleDateString('en-CA')
const LABEL = 'mb-1 block text-sm font-medium text-gray-700 dark:text-gray-200'
const SEL = 'w-full rounded-md border border-gray-300 bg-white px-2 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white'

export default function FormSuratJalanUji() {
  const navigate = useNavigate()
  const { id } = useParams()
  const [pelanggan, setPelanggan] = useState<{ id: number; name: string }[]>([])
  const [customerId, setCustomerId] = useState<number | null>(null)
  const [sumber, setSumber] = useState<Sumber[]>([])
  const [alamatPelanggan, setAlamatPelanggan] = useState('')
  const [kepala, setKepala] = useState({ tanggal_kirim: hariIni(), bentuk: 'ringkas', ekspedisi: '', alamat_tujuan: '', catatan: '' })
  const [lampiran, setLampiran] = useState({ po: true, invoice: true, packing_list: false })
  const [baris, setBaris] = useState<Baris[]>([])
  const [memuat, setMemuat] = useState(!!id)
  const [menyimpan, setMenyimpan] = useState(false)
  const [alasanKembali, setAlasanKembali] = useState<string | null>(null)

  useEffect(() => {
    axiosInstance.get('/api/sales/customers?per_page=1000')
      .then((r) => setPelanggan((r.data.customers || []).map((c: any) => ({ id: c.id, name: `${c.company_name} (${c.code})` }))))
      .catch(() => showError('Daftar pelanggan gagal dimuat'))
    if (!id) return
    axiosInstance.get(`/api/surat-jalan/${id}`).then((r) => {
      const s = r.data
      if (s.status !== 'draft') { navigate(`/app/shipping/surat-jalan-uji/${id}`, { replace: true }); return }
      setCustomerId(s.customer_id)
      setKepala({ tanggal_kirim: s.tanggal_kirim, bentuk: s.bentuk, ekspedisi: s.ekspedisi || '', alamat_tujuan: s.alamat_tujuan || '', catatan: s.catatan || '' })
      setLampiran({ po: !!s.lampiran.po, invoice: !!s.lampiran.invoice, packing_list: !!s.lampiran.packing_list })
      setAlasanKembali(s.alasan_kembali)
      setBaris(s.baris.map((b: any) => ({
        kunci: ++urut, sales_order_item_id: b.sales_order_item_id, po_number: b.po_number || '', barang: b.barang, uom: b.uom, so_number: b.so_number,
        qty: String(b.qty), karton: b.karton == null ? '' : String(b.karton), berat_kg: b.berat_kg == null ? '' : String(b.berat_kg),
        kubikasi_m3: b.kubikasi_m3 == null ? '' : String(b.kubikasi_m3), batch: b.batch || '', karton_dari: b.karton_dari ? String(b.karton_dari) : '',
        karton_sampai: b.karton_sampai ? String(b.karton_sampai) : '', exp: b.exp || '',
      })))
    }).catch(() => showError('Surat jalan gagal dimuat')).finally(() => setMemuat(false))
  }, [id, navigate])

  useEffect(() => {
    if (!customerId) { setSumber([]); return }
    axiosInstance.get('/api/surat-jalan/sumber', { params: { customer_id: customerId, ...(id ? { kecuali: id } : {}) } }).then((r) => {
      setSumber(r.data.barang)
      setAlamatPelanggan(r.data.alamat)
      if (!id) {
        const b = r.data.bawaan
        setKepala((k) => ({ ...k, bentuk: b.bentuk, ekspedisi: b.ekspedisi, alamat_tujuan: r.data.alamat }))
        setLampiran(b.lampiran)
        setBaris([])
      }
    }).catch(() => showError('Barang SO pelanggan ini gagal dimuat'))
  }, [customerId, id])

  const infoSumber = (b: { sales_order_item_id: number }) => sumber.find((s) => s.sales_order_item_id === b.sales_order_item_id)

  /** Karton, berat, dan kubikasi dihitung dari kemasan; tetap bisa diketik sendiri. */
  const hitung = (b: Baris, ubah: Partial<Baris>): Baris => {
    const n = { ...b, ...ubah }
    const s = infoSumber(n)
    if (('karton_dari' in ubah || 'karton_sampai' in ubah) && Number(n.karton_dari) && Number(n.karton_sampai) >= Number(n.karton_dari)) {
      n.karton = String(Number(n.karton_sampai) - Number(n.karton_dari) + 1)
    } else if ('qty' in ubah && s?.isi_karton) {
      n.karton = bulat(Number(n.qty || 0) / s.isi_karton)
    }
    if (('qty' in ubah || 'karton' in ubah || 'karton_dari' in ubah || 'karton_sampai' in ubah) && s) {
      if (s.kg_karton) n.berat_kg = bulat(Number(n.karton || 0) * s.kg_karton)
      if (s.m3_karton) n.kubikasi_m3 = bulat(Number(n.karton || 0) * s.m3_karton, 3)
    }
    return n
  }
  const ubahBaris = (kunci: number, ubah: Partial<Baris>) => setBaris((xs) => xs.map((b) => (b.kunci === kunci ? hitung(b, ubah) : b)))
  const sudahDipakai = (s: Sumber) => baris.filter((b) => b.sales_order_item_id === s.sales_order_item_id).reduce((a, b) => a + Number(b.qty || 0), 0)

  const tambah = (s: Sumber) => {
    const sisa = Math.max(0, Math.min(s.qty_po, s.sisa_barang - sudahDipakai(s)))
    const b: Baris = {
      kunci: ++urut, sales_order_item_id: s.sales_order_item_id, po_number: s.po_number || '', barang: s.barang, uom: s.uom, so_number: s.so_number,
      qty: '', karton: '', berat_kg: '', kubikasi_m3: '', batch: '', karton_dari: '', karton_sampai: '', exp: '',
    }
    setBaris((xs) => [...xs, hitung(b, { qty: bulat(sisa) })])
  }

  const simpan = async (keGudang: boolean) => {
    if (!customerId) { showError('Pilih pelanggan dulu'); return }
    setMenyimpan(true)
    try {
      const isi = {
        customer_id: customerId, ...kepala, lampiran, kirim_ke_gudang: keGudang,
        baris: baris.map(({ kunci: _k, barang: _b, uom: _u, so_number: _s, ...b }) => b),
      }
      const r = id ? await axiosInstance.put(`/api/surat-jalan/${id}`, isi) : await axiosInstance.post('/api/surat-jalan', isi)
      showSuccess(keGudang ? `${r.data.nomor} dikirim ke gudang` : `${r.data.nomor} tersimpan sebagai draft`)
      navigate(`/app/shipping/surat-jalan-uji/${r.data.id}`)
    } catch (e: any) {
      showError(e.response?.data?.error || 'Surat jalan gagal disimpan')
    } finally {
      setMenyimpan(false)
    }
  }

  if (memuat) return <LoadingSpinner />
  const rinci = kepala.bentuk === 'rinci'
  const total = baris.reduce((a, b) => ({ karton: a.karton + Number(b.karton || 0), kg: a.kg + Number(b.berat_kg || 0), m3: a.m3 + Number(b.kubikasi_m3 || 0) }), { karton: 0, kg: 0, m3: 0 })

  return (
    <div className="space-y-6 p-6">
      <SpandukUjiCoba />
      <PageHeader eyebrow="PENGIRIMAN · UJI COBA" title={id ? 'Ubah surat jalan' : 'Susun surat jalan'} subtitle="Pilih barang SO yang dikirim. Gudang yang mengecek dan menandai barang keluar." />
      {alasanKembali && <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-800 dark:bg-red-900/20 dark:text-red-200"><b>Dikembalikan gudang:</b> {alasanKembali}</div>}

      <div className="card grid grid-cols-1 gap-4 p-6 md:grid-cols-3">
        <div><span className={LABEL}>Pelanggan *</span><SearchableSelect options={pelanggan} value={customerId} onChange={(v) => setCustomerId(v ? Number(v) : null)} placeholder="Pilih pelanggan" className="w-full" disabled={!!id} /></div>
        <div><label htmlFor="tgl" className={LABEL}>Tanggal kirim *</label><input id="tgl" type="date" className="input-field" value={kepala.tanggal_kirim} onChange={(e) => setKepala({ ...kepala, tanggal_kirim: e.target.value })} /></div>
        <div><label htmlFor="bentuk" className={LABEL}>Bentuk surat jalan</label>
          <select id="bentuk" className="input-field" value={kepala.bentuk} onChange={(e) => setKepala({ ...kepala, bentuk: e.target.value })}>
            <option value="ringkas">Ringkas: kode, berat, kubikasi (mis. Indomaret)</option>
            <option value="rinci">Rinci per batch dan nomor karton (private label)</option>
          </select></div>
        <div><label htmlFor="eks" className={LABEL}>Dikirim lewat ekspedisi</label><input id="eks" className="input-field" value={kepala.ekspedisi} onChange={(e) => setKepala({ ...kepala, ekspedisi: e.target.value })} placeholder="Kosongkan kalau langsung ke pelanggan" /></div>
        <div className="md:col-span-2"><label htmlFor="alamat" className={LABEL}>Alamat tujuan</label><textarea id="alamat" rows={2} className="input-field" value={kepala.alamat_tujuan} onChange={(e) => setKepala({ ...kepala, alamat_tujuan: e.target.value })} placeholder={alamatPelanggan || 'Alamat kirim'} /></div>
      </div>

      {customerId && (
        <div className="card p-6">
          <h2 className="mb-1 font-semibold text-gray-900 dark:text-white">Barang SO yang belum dikirim</h2>
          <p className="mb-3 text-sm text-gray-500 dark:text-gray-400">Satu baris per PO. Tekan Tambah untuk memasukkan ke surat jalan; untuk beberapa batch, tekan lagi.</p>
          {sumber.length === 0 ? <p className="text-sm text-gray-500 dark:text-gray-400">Tidak ada barang SO pelanggan ini yang menunggu dikirim.</p> : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead className="text-left text-xs uppercase text-gray-500 dark:text-gray-400"><tr><th className="p-2">PO</th><th className="p-2">SO</th><th className="p-2">Barang</th><th className="p-2 text-right">Qty PO</th><th className="p-2 text-right">Sisa belum dikirim</th><th className="p-2" /></tr></thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {sumber.map((s, i) => (
                    <tr key={`${s.sales_order_item_id}-${s.po_number}-${i}`} className="text-gray-900 dark:text-white">
                      <td className="p-2 font-medium">{s.po_number || '-'}</td><td className="p-2">{s.so_number}</td><td className="p-2">{s.barang}</td>
                      <td className="p-2 text-right tabular-nums">{angka(s.qty_po, 2)} {s.uom}</td>
                      <td className="p-2 text-right tabular-nums">{angka(s.sisa_barang - sudahDipakai(s), 2)} {s.uom}</td>
                      <td className="p-2 text-right"><button type="button" className="text-primary-700 hover:underline disabled:text-gray-400 dark:text-primary-300" disabled={s.sisa_barang - sudahDipakai(s) <= 0} onClick={() => tambah(s)}>Tambah</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {baris.length > 0 && (
        <div className="card p-6">
          <h2 className="mb-3 font-semibold text-gray-900 dark:text-white">Isi surat jalan</h2>
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="text-left text-xs uppercase text-gray-500 dark:text-gray-400">
                <tr><th className="p-2">PO / Barang</th><th className="p-2">Qty</th>{rinci && <><th className="p-2">Batch</th><th className="p-2">Karton dari</th><th className="p-2">s/d</th><th className="p-2">Exp</th></>}<th className="p-2">Karton</th><th className="p-2">Berat (kg)</th><th className="p-2">Kubikasi (m³)</th><th className="p-2" /></tr>
              </thead>
              <tbody className="divide-y divide-gray-100 align-top dark:divide-gray-700">
                {baris.map((b) => (
                  <tr key={b.kunci} className="text-gray-900 dark:text-white">
                    <td className="p-2"><span className="font-medium">{b.po_number || '-'}</span><span className="block text-xs text-gray-500 dark:text-gray-400">{b.barang} · {b.so_number}</span></td>
                    <td className="w-32 p-2"><NumberInput aria-label="Qty" decimals={2} className={SEL} value={b.qty} onChange={(e) => ubahBaris(b.kunci, { qty: e.target.value })} /><span className="text-xs text-gray-500">{b.uom}</span></td>
                    {rinci && <>
                      <td className="w-32 p-2"><input aria-label="Batch" className={SEL} value={b.batch} onChange={(e) => ubahBaris(b.kunci, { batch: e.target.value })} placeholder="1112 13H 26" /></td>
                      <td className="w-24 p-2"><input aria-label="Karton dari" inputMode="numeric" className={SEL} value={b.karton_dari} onChange={(e) => ubahBaris(b.kunci, { karton_dari: e.target.value.replace(/\D/g, '') })} /></td>
                      <td className="w-24 p-2"><input aria-label="Karton sampai" inputMode="numeric" className={SEL} value={b.karton_sampai} onChange={(e) => ubahBaris(b.kunci, { karton_sampai: e.target.value.replace(/\D/g, '') })} /></td>
                      <td className="w-32 p-2"><input aria-label="Exp" className={SEL} value={b.exp} onChange={(e) => ubahBaris(b.kunci, { exp: e.target.value })} placeholder="Agustus 2028" /></td>
                    </>}
                    <td className="w-24 p-2"><NumberInput aria-label="Karton" decimals={2} className={SEL} value={b.karton} onChange={(e) => ubahBaris(b.kunci, { karton: e.target.value })} /></td>
                    <td className="w-24 p-2"><NumberInput aria-label="Berat" decimals={3} className={SEL} value={b.berat_kg} onChange={(e) => setBaris((xs) => xs.map((x) => (x.kunci === b.kunci ? { ...x, berat_kg: e.target.value } : x)))} /></td>
                    <td className="w-24 p-2"><NumberInput aria-label="Kubikasi" decimals={4} className={SEL} value={b.kubikasi_m3} onChange={(e) => setBaris((xs) => xs.map((x) => (x.kunci === b.kunci ? { ...x, kubikasi_m3: e.target.value } : x)))} /></td>
                    <td className="p-2"><button type="button" aria-label="Hapus baris" className="text-red-600 dark:text-red-400" onClick={() => setBaris((xs) => xs.filter((x) => x.kunci !== b.kunci))}><TrashIcon className="h-4 w-4" /></button></td>
                  </tr>
                ))}
                <tr className="font-semibold text-gray-900 dark:text-white"><td className="p-2" colSpan={rinci ? 6 : 2}>Total {new Set(baris.map((b) => b.po_number)).size} PO</td><td className="p-2 tabular-nums">{angka(total.karton, 2)}</td><td className="p-2 tabular-nums">{angka(total.kg, 2)}</td><td className="p-2 tabular-nums">{angka(total.m3, 3)}</td><td /></tr>
              </tbody>
            </table>
          </div>
          {rinci && <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">Jumlah karton terisi dari rentang nomor karton. Karton terakhir yang tidak penuh: ketik sendiri, mis. 129,23.</p>}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        <div className="card space-y-2 p-6 text-sm text-gray-700 dark:text-gray-200">
          <p className="font-semibold text-gray-900 dark:text-white">Isi amplop</p>
          <p className="text-gray-500 dark:text-gray-400">Diingat untuk pelanggan ini. Surat jalan selalu ikut.</p>
          {([['po', 'PO pelanggan, satu per PO'], ['invoice', 'Invoice, satu per PO'], ['packing_list', 'Packing list per rentang karton']] as const).map(([k, t]) => (
            <label key={k} className="flex items-center gap-2"><input type="checkbox" checked={lampiran[k]} onChange={(e) => setLampiran({ ...lampiran, [k]: e.target.checked })} />{t}</label>
          ))}
        </div>
        <div className="card p-6"><label htmlFor="cat" className={LABEL}>Catatan di surat jalan</label><textarea id="cat" rows={4} className="input-field" value={kepala.catatan} onChange={(e) => setKepala({ ...kepala, catatan: e.target.value })} /></div>
      </div>

      <div className="flex justify-end gap-3">
        <button type="button" className="btn-secondary" disabled={menyimpan} onClick={() => navigate('/app/shipping/surat-jalan-uji')}>Batal</button>
        <button type="button" className="btn-secondary disabled:opacity-50" disabled={menyimpan || !baris.length} onClick={() => simpan(false)}>Simpan draft</button>
        <button type="button" className="btn-primary disabled:opacity-50" disabled={menyimpan || !baris.length} onClick={() => simpan(true)}>{menyimpan ? 'Menyimpan...' : 'Kirim ke gudang'}</button>
      </div>
    </div>
  )
}
