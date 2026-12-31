import React, { useEffect, useMemo, useState } from 'react'
import { reloadList, useItemsChanged } from '../../utils/itemsChanged';
import { Link, useNavigate, useParams } from 'react-router-dom'
import toast from 'react-hot-toast'
import axiosInstance from '../../utils/axiosConfig'
import SearchableSelect from '../../components/SearchableSelect'
import NumberInput from '../../components/ui/NumberInput'
import { useGetLogisticsProvidersQuery } from '../../services/shippingApi'
import { CARA_KIRIM } from './caraKirim'

interface Line {
  so_item_id: number
  product_id: number
  code: string
  name: string
  description: string
  ordered: number
  shipped: number
  uom: string
  ship: string
}

interface ManualLine {
  key: number
  kind: 'product' | 'service'
  /** Nilai pilihan: 'p:<id>' untuk produk jadi, 'm:<id>' untuk material (waste,
   *  drum bekas, sisa packaging) - dua master berbeda dalam satu daftar pilihan. */
  product_id: number | string | null
  description: string
  qty: string
  uom: string
  zone_id: string
  batch: string
}

const SHIPPABLE_EXCLUDED = ['draft', 'cancelled', 'shipped', 'completed', 'closed']
const fmt = (n: number) => Number(n).toLocaleString('id-ID', { maximumFractionDigits: 2 })

export default function ShippingOrderForm() {
  const navigate = useNavigate()
  const { id } = useParams<{ id: string }>()
  const { data: providersData } = useGetLogisticsProvidersQuery({})
  const [f, setF] = useState({
    shipping_date: new Date().toISOString().split('T')[0],
    shipping_address: '',
    driver_name: '',
    driver_phone: '',
    vehicle_number: '',
    vehicle_type: '',
    delivery_method: 'expedition',
    logistics_provider_id: '',
    tracking_number: '',
    total_weight: '',
    total_volume: '',
    notes: '',
  })
  const providers: any[] = (providersData?.logistics_providers || []).filter((p: any) => p.is_active || String(p.id) === f.logistics_provider_id)
  // Weight and volume follow the item master until someone types their own figure.
  const [hitungan, setHitungan] = useState<{ total_weight: number; total_volume: number; belum_lengkap: string[] } | null>(null)
  const [diketik, setDiketik] = useState({ total_weight: false, total_volume: false })
  const [lama, setLama] = useState<any>(null)
  const [alasan, setAlasan] = useState('')

  const [orders, setOrders] = useState<any[]>([])
  const [soId, setSoId] = useState<number | string | null>(null)
  const [so, setSo] = useState<any>(null)
  const [lines, setLines] = useState<Line[]>([])
  const [saving, setSaving] = useState(false)
  const [mode, setMode] = useState<'so' | 'manual'>('so')
  const [customers, setCustomers] = useState<any[]>([])
  const [products, setProducts] = useState<any[]>([])
  const [materials, setMaterials] = useState<any[]>([])
  const [services, setServices] = useState<any[]>([])
  const [customerId, setCustomerId] = useState<number | string | null>(null)
  const [manual, setManual] = useState<ManualLine[]>([])
  const [uoms, setUoms] = useState<string[]>([])
  const [stockOpts, setStockOpts] = useState<Record<string, any[]>>({})
  useEffect(() => {
    axiosInstance.get('/api/sales/orders?per_page=500')
      .then((r) => setOrders((r.data?.orders || []).filter((o: any) => !SHIPPABLE_EXCLUDED.includes(String(o.status || '').toLowerCase()))))
      .catch(() => setOrders([]))
  }, [])

  // Items added while this form is open can be picked right away.
  useItemsChanged(() => {
    if (mode !== 'manual') return
    reloadList('/api/products?status=active&per_page=2000', (d) => setProducts(d.products || d.items || []))
    reloadList('/api/materials?per_page=2000', (d) => setMaterials(d.materials || d.items || []))
    reloadList('/api/shipping/service-items', (d) => setServices(d.items || []))
  });

  useEffect(() => {
    if (mode !== 'manual' || customers.length) return
    axiosInstance.get('/api/sales/customers?per_page=1000').then((r) => setCustomers(r.data?.customers || [])).catch(() => toast.error('Gagal memuat pelanggan'))
    axiosInstance.get('/api/uom/units', { params: { per_page: 500 } }).then((r) => setUoms((r.data?.uoms || r.data?.units || []).map((u: any) => u.code).filter(Boolean))).catch(() => undefined)
    axiosInstance.get('/api/shipping/service-items').then((r) => setServices(r.data?.items || [])).catch(() => toast.error('Gagal memuat master non persediaan'))
    axiosInstance.get('/api/products?status=active&per_page=2000').then((r) => setProducts(r.data?.products || r.data?.items || [])).catch(() => toast.error('Gagal memuat barang'))
    // Waste dan sisa bahan tercatat sebagai material, bukan produk jadi - ikut
    // ditawarkan di baris barang supaya stoknya benar-benar terpotong.
    axiosInstance.get('/api/materials?per_page=2000').then((r) => setMaterials(r.data?.materials || r.data?.items || [])).catch(() => undefined)
  }, [mode, customers.length])

  useEffect(() => {
    if (mode !== 'manual') return
    const c = customers.find((x: any) => x.id === customerId)
    if (c) setF((p) => ({ ...p, shipping_address: c.address || '' }))
  }, [customerId, customers, mode])

  useEffect(() => {
    if (!soId) { setSo(null); setLines([]); return }
    axiosInstance.get(`/api/sales/orders/${soId}`).then((r) => {
      const o = r.data
      setSo(o)
      setF((p) => ({ ...p, shipping_address: o.delivery_address || p.shipping_address, notes: p.notes || o.notes || '' }))
      setLines((o.items || []).map((i: any) => {
        const remaining = Math.max(0, Number(i.quantity) - Number(i.quantity_shipped || 0))
        return {
          so_item_id: i.id, product_id: i.product_id, code: i.product_code, name: i.product_name,
          description: i.description || '', ordered: Number(i.quantity), shipped: Number(i.quantity_shipped || 0),
          uom: i.uom, ship: remaining > 0 ? String(remaining) : '',
        }
      }))
    }).catch(() => toast.error('Gagal memuat Sales Order'))
  }, [soId])

  const totalQty = useMemo(
    () => (mode === 'so' ? lines.reduce((s, l) => s + (Number(l.ship) || 0), 0) : manual.reduce((s, l) => s + (Number(l.qty) || 0), 0)),
    [lines, manual, mode],
  )
  const addManual = (kind: ManualLine['kind']) => setManual((m) => [...m, { key: Date.now() + m.length, kind, product_id: null, description: '', qty: '', uom: kind === 'service' ? 'LOT' : '', zone_id: '', batch: '' }])
  const patchManual = (key: number, patch: Partial<ManualLine>) => setManual((m) => m.map((l) => (l.key === key ? { ...l, ...patch } : l)))
  const pickProduct = (key: number, pick: number | string | null) => {
    const val = pick === null || pick === undefined ? null : String(pick)
    const isMaterial = val?.startsWith('m:')
    const rawId = val ? Number(val.slice(2)) : null
    const item = isMaterial ? materials.find((x: any) => x.id === rawId) : products.find((x: any) => x.id === rawId)
    patchManual(key, { product_id: val, uom: item?.primary_uom || item?.unit || '', description: item?.name || '', zone_id: '', batch: '' })
    if (rawId) {
      axiosInstance.get('/api/shipping/stock-options', { params: isMaterial ? { material_id: rawId } : { product_id: rawId } })
        .then((r) => setStockOpts((o) => ({ ...o, [String(key)]: r.data?.zones || [] })))
        .catch(() => setStockOpts((o) => ({ ...o, [String(key)]: [] })))
    }
  }
  const set = (k: string, v: string) => setF((p) => ({ ...p, [k]: v }))
  const setShip = (idx: number, v: string) => setLines((ls) => ls.map((l, i) => (i === idx ? { ...l, ship: v } : l)))

  useEffect(() => {
    if (!id) return
    axiosInstance.get(`/api/shipping/orders/${id}`).then((r) => {
      const o = r.data.shipping_order
      setLama(o)
      setDiketik({ total_weight: !!o.total_weight, total_volume: !!o.total_volume })
      const isi: any = { ...o, shipping_date: String(o.shipping_date).slice(0, 10), logistics_provider_id: o.logistics_provider_id ? String(o.logistics_provider_id) : '' }
      setF((p) => Object.fromEntries(Object.keys(p).map((k) => [k, isi[k] ? String(isi[k]) : ''])) as typeof p)
    }).catch(() => toast.error('Gagal memuat surat jalan'))
  }, [id])

  const kiriman = useMemo(() => JSON.stringify(
    id ? (lama?.items || []).map((i: any) => ({ product_id: i.product_id, quantity: i.quantity, uom: i.uom }))
      : mode === 'so' ? lines.filter((l) => Number(l.ship) > 0).map((l) => ({ product_id: l.product_id, quantity: Number(l.ship), uom: l.uom }))
        : manual.filter((l) => String(l.product_id || '').startsWith('p:') && Number(l.qty) > 0)
          .map((l) => ({ product_id: Number(String(l.product_id).slice(2)), quantity: Number(l.qty), uom: l.uom })),
  ), [id, lama, mode, lines, manual])
  useEffect(() => {
    if (kiriman === '[]') { setHitungan(null); return }
    let batal = false
    const t = setTimeout(() => axiosInstance.post('/api/shipping/berat-kubikasi', { items: JSON.parse(kiriman) })
      .then((r) => { if (!batal) setHitungan(r.data) }).catch(() => { if (!batal) setHitungan(null) }), 400)
    return () => { batal = true; clearTimeout(t) }
  }, [kiriman])
  const angka = (k: 'total_weight' | 'total_volume') => (diketik[k] ? f[k] : hitungan?.[k] ? String(hitungan[k]) : '')
  const ketikAngka = (k: 'total_weight' | 'total_volume', v: string) => { setDiketik((d) => ({ ...d, [k]: v !== '' })); set(k, v) }

  const kepala = () => ({
    shipping_date: f.shipping_date,
    delivery_method: f.delivery_method,
    logistics_provider_id: f.delivery_method === 'expedition' && f.logistics_provider_id ? Number(f.logistics_provider_id) : null,
    total_weight: Number(angka('total_weight')) || 0,
    total_volume: Number(angka('total_volume')) || 0,
    ...Object.fromEntries((['shipping_address', 'driver_name', 'driver_phone', 'vehicle_number', 'vehicle_type', 'tracking_number', 'notes'] as const)
      .map((k) => [k, f[k].trim() || null])),
  })
  const ekspedisiKosong = () => {
    if (f.delivery_method !== 'expedition' || f.logistics_provider_id) return false
    toast.error('Pilih ekspedisinya, atau ganti cara kirimnya')
    return true
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (ekspedisiKosong()) return
    if (id) {
      if (alasan.trim().length < 5) { toast.error('Isi alasan perubahannya'); return }
      setSaving(true)
      try {
        await axiosInstance.put(`/api/shipping/orders/${id}`, { ...kepala(), alasan })
        toast.success('Perubahan diajukan dan menunggu persetujuan')
        navigate(`/app/shipping/orders/${id}`)
      } catch (err: any) {
        toast.error(err.response?.data?.error || 'Gagal menyimpan surat jalan')
      } finally { setSaving(false) }
      return
    }
    let items: any[] = []
    if (mode === 'so') {
      if (!so) { toast.error('Pilih Sales Order dulu'); return }
      const picked = lines.filter((l) => Number(l.ship) > 0)
      if (picked.length === 0) { toast.error('Isi qty kirim minimal satu barang'); return }
      const over = picked.find((l) => Number(l.ship) > l.ordered - l.shipped + 0.01)
      if (over) { toast.error(`Qty kirim ${over.name} melebihi sisa (${fmt(over.ordered - over.shipped)})`); return }
      items = picked.map((l) => ({ product_id: l.product_id, quantity: Number(l.ship), uom: l.uom }))
    } else {
      if (!customerId) { toast.error('Pilih pelanggan dulu'); return }
      if (manual.length === 0) { toast.error('Tambah minimal satu baris'); return }
      for (const l of manual) {
        if (!(Number(l.qty) > 0)) { toast.error('Qty tiap baris harus lebih dari 0'); return }
        if (l.kind === 'product' && !l.product_id) { toast.error('Pilih barang pada baris barang/waste'); return }
        if (l.kind === 'service' && !l.description.trim()) { toast.error('Isi keterangan pada baris jasa/lainnya'); return }
      }
      items = manual.map((l) => {
        if (l.kind !== 'product') return { description: l.description.trim(), quantity: Number(l.qty), uom: l.uom || 'LOT' }
        const val = String(l.product_id)
        const id = Number(val.slice(2))
        const common = { quantity: Number(l.qty), uom: l.uom, zone_id: l.zone_id ? Number(l.zone_id) : undefined, batch_number: l.batch || undefined }
        return val.startsWith('m:')
          ? { material_id: id, description: l.description.trim() || undefined, ...common }
          : { product_id: id, ...common }
      })
    }
    setSaving(true)
    try {
      const res = await axiosInstance.post('/api/shipping/orders', {
        sales_order_id: mode === 'so' ? so.id : undefined,
        customer_id: mode === 'so' ? so.customer_id : Number(customerId),
        ...kepala(),
        items,
      })
      toast.success('Surat Jalan dibuat, stok terpotong')
      navigate(`/app/shipping/orders/${res.data.shipping_id}`)
    } catch (err: any) {
      toast.error(err.response?.data?.error || 'Gagal menyimpan surat jalan')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="mx-auto max-w-6xl space-y-4 pb-10">
      <div>
        <div className="fn-label mb-1.5">PENGIRIMAN · SURAT JALAN</div>
        <h1 className="text-[28px] font-semibold text-gray-900 dark:text-white tracking-tight leading-tight">{id ? `Ubah ${lama?.shipping_number || 'Surat Jalan'}` : 'Surat Jalan Baru'}</h1>
        <p className="text-gray-600 dark:text-gray-300">{id
          ? 'Perubahan berlaku setelah disetujui. Barang dan jumlahnya tidak bisa diubah karena stoknya sudah terpotong. Kalau salah, batalkan surat jalan lalu buat yang baru.'
          : 'Isian di bawah sama dengan yang tercetak di dokumen Surat Jalan. Stok terpotong otomatis (FIFO) saat disimpan.'}</p>
      </div>
      <form onSubmit={submit} className="space-y-6">
        <div className="card p-6 grid grid-cols-1 md:grid-cols-2 gap-4">
          {!id && <>
          <div className="md:col-span-2 flex flex-wrap gap-4 text-sm">
            <label className="inline-flex items-center gap-2">
              <input type="radio" checked={mode === 'so'} onChange={() => setMode('so')} /> Berdasarkan Sales Order
            </label>
            <label className="inline-flex items-center gap-2">
              <input type="radio" checked={mode === 'manual'} onChange={() => setMode('manual')} /> Tanpa Sales Order (waste, jasa, lainnya)
            </label>
          </div>
          {mode === 'so' ? (
            <div>
              <label className="block text-sm font-medium mb-2">Sales Order *</label>
              <SearchableSelect
                options={orders.map((o: any) => ({ id: o.id, code: o.order_number, name: o.customer_name || o.customer?.company_name || '' }))}
                value={soId}
                onChange={(v) => setSoId(v)}
                placeholder="Pilih Sales Order"
                required
              />
            </div>
          ) : (
            <div>
              <label className="block text-sm font-medium mb-2">Pelanggan *</label>
              <SearchableSelect
                options={customers.map((c: any) => ({ id: c.id, code: c.code, name: c.company_name }))}
                value={customerId}
                onChange={(v) => setCustomerId(v)}
                placeholder="Pilih pelanggan"
                required
              />
            </div>
          )}
          </>}
          <div>
            <label className="block text-sm font-medium mb-2">Tanggal *</label>
            <input type="date" className="input-field" value={f.shipping_date} onChange={(e) => set('shipping_date', e.target.value)} required />
          </div>
          {!id && mode === 'so' && (
            <>
              <div>
                <label className="block text-sm font-medium mb-2">Kepada (Pelanggan)</label>
                <input className="input-field bg-gray-50 dark:bg-gray-900" value={so?.customer?.company_name || ''} readOnly placeholder="Terisi dari Sales Order" />
              </div>
              <div>
                <label className="block text-sm font-medium mb-2">No. PO Pelanggan</label>
                <input className="input-field bg-gray-50 dark:bg-gray-900" value={so?.customer_po_number || ''} readOnly />
              </div>
            </>
          )}
          <div className="md:col-span-2">
            <label className="block text-sm font-medium mb-2">Alamat Kirim</label>
            <textarea className="input-field" rows={2} value={f.shipping_address} onChange={(e) => set('shipping_address', e.target.value)} placeholder="Kosong = alamat tagihan pelanggan" />
          </div>
          <div>
            <label className="block text-sm font-medium mb-2">Sopir</label>
            <input className="input-field" value={f.driver_name} onChange={(e) => set('driver_name', e.target.value)} />
          </div>
          <div>
            <label className="block text-sm font-medium mb-2">No. Kendaraan</label>
            <input className="input-field" value={f.vehicle_number} onChange={(e) => set('vehicle_number', e.target.value)} />
          </div>
          <div>
            <label className="block text-sm font-medium mb-2">Telepon Sopir</label>
            <input className="input-field" value={f.driver_phone} onChange={(e) => set('driver_phone', e.target.value)} />
          </div>
          <div>
            <label className="block text-sm font-medium mb-2">Jenis Kendaraan</label>
            <input className="input-field" value={f.vehicle_type} onChange={(e) => set('vehicle_type', e.target.value)} placeholder="Truk, Van, ..." />
          </div>
          <div>
            <label className="block text-sm font-medium mb-2" htmlFor="cara-kirim">Cara kirim *</label>
            <select id="cara-kirim" className="input-field" value={f.delivery_method} onChange={(e) => set('delivery_method', e.target.value)}>
              {Object.entries(CARA_KIRIM).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
          {f.delivery_method === 'expedition' && (
            <div>
              <label className="block text-sm font-medium mb-2" htmlFor="ekspedisi">Ekspedisi *</label>
              <select id="ekspedisi" className="input-field" value={f.logistics_provider_id} onChange={(e) => set('logistics_provider_id', e.target.value)}>
                <option value="">- Pilih ekspedisi -</option>
                {providers.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
              {providers.length === 0 && <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">Master ekspedisi masih kosong. <Link to="/app/shipping/providers" className="underline">Tambah ekspedisi</Link></p>}
            </div>
          )}
          <div>
            <label className="block text-sm font-medium mb-2">No. Resi (opsional)</label>
            <input className="input-field" value={f.tracking_number} onChange={(e) => set('tracking_number', e.target.value)} />
          </div>
          <div>
            <label className="block text-sm font-medium mb-2" htmlFor="total-berat">Total berat (kg)</label>
            <NumberInput id="total-berat" className="input-field text-right" value={angka('total_weight')} onChange={(e: any) => ketikAngka('total_weight', e.target.value)} />
          </div>
          <div>
            <label className="block text-sm font-medium mb-2" htmlFor="total-kubikasi">Total kubikasi (m³)</label>
            <NumberInput id="total-kubikasi" className="input-field text-right" value={angka('total_volume')} onChange={(e: any) => ketikAngka('total_volume', e.target.value)} />
          </div>
          <p className="text-xs text-gray-500 dark:text-gray-400 md:col-span-2">
            Dihitung dari berat dan ukuran per karton di master barang. Bisa diketik sendiri; kosongkan untuk kembali ke hitungan.
            {!!hitungan?.belum_lengkap.length && <span className="block text-amber-700 dark:text-amber-300">Belum ikut terhitung karena masternya belum lengkap: {hitungan.belum_lengkap.join(', ')}.</span>}
          </p>
        </div>

        {!id && <div className="card p-6">
          <h2 className="text-lg font-semibold mb-3">Barang</h2>
          {mode === 'manual' ? (
            <div className="space-y-3">
              {manual.length === 0 && <p className="text-sm text-gray-500 dark:text-gray-400">Tambah baris barang/waste (stok terpotong) atau baris jasa/lainnya (tanpa stok).</p>}
              {manual.map((l, i) => (
                <div key={l.key} className="grid grid-cols-1 gap-2 rounded-lg border border-gray-200 p-3 md:grid-cols-12 dark:border-gray-700">
                  <div className="md:col-span-5">
                    {l.kind === 'product' ? (
                      <SearchableSelect
                        options={[
                          ...products.map((p: any) => ({ id: `p:${p.id}`, code: p.code, name: p.name })),
                          ...materials.map((m: any) => ({ id: `m:${m.id}`, code: m.code, name: `${m.name} (bahan)` })),
                        ]}
                        value={l.product_id}
                        onChange={(v) => pickProduct(l.key, v)}
                        placeholder="Pilih barang jadi / waste / bahan"
                      />
                    ) : (
                      <div className="space-y-2">
                        <SearchableSelect
                          options={services.map((p: any) => ({ id: p.id, code: p.code, name: p.name }))}
                          value={null}
                          onChange={(v) => { const it = services.find((x: any) => x.id === v); if (it) patchManual(l.key, { description: it.name, uom: it.uom || l.uom }) }}
                          placeholder="Cari jasa dari master non persediaan"
                        />
                        <input className="input-field" value={l.description} onChange={(e) => patchManual(l.key, { description: e.target.value })} placeholder="Keterangan jasa / lainnya (bisa diubah)" />
                      </div>
                    )}
                  </div>
                  <div className="md:col-span-3"><NumberInput className="input-field text-right" value={l.qty} onChange={(e: any) => patchManual(l.key, { qty: e.target.value })} placeholder="Qty" /></div>
                  <div className="md:col-span-2">
                    <select className="input-field" value={l.uom} onChange={(e) => patchManual(l.key, { uom: e.target.value })}>
                      {Array.from(new Set([l.uom, ...uoms].filter(Boolean))).map((u) => <option key={u} value={u}>{u}</option>)}
                    </select>
                  </div>
                  {l.kind === 'product' && l.product_id && (
                    <div className="md:col-span-12 grid grid-cols-1 gap-2 md:grid-cols-2">
                      <select className="input-field" value={l.zone_id} onChange={(e) => patchManual(l.key, { zone_id: e.target.value, batch: '' })}>
                        <option value="">Gudang: otomatis (FIFO semua gudang)</option>
                        {(stockOpts[String(l.key)] || []).map((z: any) => <option key={z.id} value={z.id}>{z.name} (stok {fmt(z.qty)})</option>)}
                      </select>
                      <select className="input-field" value={l.batch} onChange={(e) => patchManual(l.key, { batch: e.target.value })}>
                        <option value="">No. batch produksi: otomatis (FIFO)</option>
                        {(stockOpts[String(l.key)] || []).filter((z: any) => !l.zone_id || String(z.id) === l.zone_id).flatMap((z: any) => z.batches.map((b: any) => ({ ...b, zone: z.name }))).filter((b: any) => b.batch_number).map((b: any) => <option key={`${b.zone}-${b.batch_number}`} value={b.batch_number}>{b.batch_number} ({b.zone}, {fmt(b.qty)})</option>)}
                      </select>
                      {l.zone_id && <p className="text-xs text-gray-500 md:col-span-2 dark:text-gray-400">Stok hanya dipotong dari gudang yang dipilih.</p>}
                    </div>
                  )}
                  <div className="md:col-span-2 flex items-center justify-between text-xs text-gray-500 dark:text-gray-400">
                    <span>{l.kind === 'product' ? 'Barang / waste' : 'Jasa / lainnya'} #{i + 1}</span>
                    <button type="button" className="text-red-600 hover:underline dark:text-red-400" onClick={() => setManual((m) => m.filter((x) => x.key !== l.key))}>Hapus</button>
                  </div>
                </div>
              ))}
              <div className="flex gap-2 flex-wrap">
                <button type="button" className="btn-secondary" onClick={() => addManual('product')}>+ Barang / Waste</button>
                <button type="button" className="btn-secondary" onClick={() => addManual('service')}>+ Jasa / Lainnya</button>
              </div>
              <p className="text-right font-semibold">Total Qty: {fmt(totalQty)}</p>
              <p className="text-xs text-gray-500 text-right dark:text-gray-400">Baris barang/waste memotong stok (FIFO); baris jasa/lainnya tidak memengaruhi stok.</p>
            </div>
          ) : lines.length === 0 ? (
            <p className="text-sm text-gray-500 dark:text-gray-400">Pilih Sales Order untuk memuat barang.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs uppercase text-gray-500 border-b dark:text-gray-400">
                    <th className="py-2 pr-3">No.</th><th className="pr-3">Kode</th><th className="pr-3">Nama Produk</th>
                    <th className="pr-3 text-right">Dipesan</th><th className="pr-3 text-right">Sudah Dikirim</th>
                    <th className="pr-3 text-right w-40">Qty Kirim</th><th className="pr-3">Satuan</th><th>Keterangan</th>
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l, i) => (
                    <tr key={l.so_item_id} className="border-b last:border-0">
                      <td className="py-2 pr-3">{i + 1}</td>
                      <td className="pr-3">{l.code}</td>
                      <td className="pr-3">{l.name}</td>
                      <td className="pr-3 text-right">{fmt(l.ordered)}</td>
                      <td className="pr-3 text-right">{fmt(l.shipped)}</td>
                      <td className="pr-3"><NumberInput className="input-field text-right" value={l.ship} onChange={(e: any) => setShip(i, e.target.value)} /></td>
                      <td className="pr-3">{l.uom}</td>
                      <td>{l.description}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-3 text-right font-semibold">Total Qty: {fmt(totalQty)}</p>
              <p className="text-xs text-gray-500 text-right dark:text-gray-400">Batch dipilih otomatis (FIFO) dan tercetak di kolom Batch.</p>
            </div>
          )}
        </div>}

        {id && (
          <div className="card p-6">
            <label className="mb-2 block text-sm font-medium" htmlFor="alasan-ubah">Alasan perubahan *</label>
            <textarea id="alasan-ubah" className="input-field" rows={2} value={alasan} onChange={(e) => setAlasan(e.target.value)} placeholder="Contoh: sopir diganti" />
          </div>
        )}

        <div className="card p-6">
          <label className="block text-sm font-medium mb-2">Catatan</label>
          <textarea className="input-field" rows={3} value={f.notes} onChange={(e) => set('notes', e.target.value)} />
        </div>

        <div className="flex justify-end gap-3 flex-wrap">
          <button type="button" className="btn-secondary" onClick={() => navigate(id ? `/app/shipping/orders/${id}` : '/app/shipping/orders')}>Batal</button>
          <button type="submit" className="btn-primary disabled:opacity-50" disabled={saving || (id ? !lama : mode === 'so' ? !so : !customerId)}>{saving ? 'Menyimpan...' : id ? 'Ajukan perubahan' : 'Simpan Surat Jalan'}</button>
        </div>
      </form>
    </div>
  )
}
