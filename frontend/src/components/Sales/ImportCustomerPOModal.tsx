import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import axiosInstance from '../../utils/axiosConfig'
import SearchableSelect from '../SearchableSelect'
import { showError, showSuccess } from '../ui/Toast'

interface Cand { id: number; code: string; name: string; uom: string; via?: string }
interface Row {
  plu: string; name: string; uom: string; pack: number; quantity: number; unit_price: number; discount_percent: number; total: number
  candidates: Cand[]; product_id: number | null; chosen?: Cand | null; factor: string; q?: string; found?: Cand[]
}

const rp = (n: number) => `Rp ${Math.round(n).toLocaleString('id-ID')}`

export default function ImportCustomerPOModal({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate()
  const fileRef = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [po, setPo] = useState<any>(null)
  const [customers, setCustomers] = useState<{ id: number; name: string }[]>([])
  const [customerId, setCustomerId] = useState<number | ''>('')
  const [dup, setDup] = useState<string | null>(null)
  const [rows, setRows] = useState<Row[]>([])
  const [expired, setExpired] = useState('')
  const [keepUnit, setKeepUnit] = useState(false)
  // Daftar produk bawaan supaya pemilih produk tidak pernah kosong: yang
  // ditebak sistem belum tentu ada, dan orang perlu bisa menelusuri sendiri.
  const [semuaProduk, setSemuaProduk] = useState<Cand[]>([])

  useEffect(() => {
    if (!po) return
    axiosInstance.get('/api/sales/orders/import-po/products')
      .then((r) => setSemuaProduk(r.data.products || []))
      .catch(() => { /* pemilihnya tetap jalan lewat pencarian */ })
  }, [po])

  const upload = async (file: File) => {
    setBusy(true)
    try {
      const fd = new FormData()
      fd.append('file', file)
      const r = await axiosInstance.post('/api/sales/orders/import-po/preview', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
      setPo(r.data.po); setCustomers(r.data.customers || []); setCustomerId(r.data.customer_id || ''); setDup(r.data.duplicate_of || null)
      setExpired(r.data.po.expired_date || '')
      setKeepUnit(/indomaret|indomarco/i.test(String((r.data.customers || [])[0]?.name || '')))
      setRows((r.data.po.items || []).map((it: any): Row => {
        const chosen = (it.candidates || []).find((c: Cand) => c.id === it.product_id) || null
        const same = chosen && chosen.uom?.toUpperCase() === String(it.uom).toUpperCase()
        return { ...it, chosen, factor: same ? '1' : String(it.pack || 1) }
      }))
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Gagal membaca PDF')
    } finally { setBusy(false) }
  }

  const update = (i: number, patch: Partial<Row>) => setRows((rs) => rs.map((r, k) => (k === i ? { ...r, ...patch } : r)))
  const search = async (i: number, q: string) => {
    update(i, { q })
    if (q.trim().length < 2) return update(i, { found: [] })
    try { const r = await axiosInstance.get('/api/sales/orders/import-po/products', { params: { q } }); update(i, { q, found: r.data.products || [] }) } catch { /* abaikan */ }
  }
  const pick = (i: number, c: Cand) => {
    const r = rows[i]
    update(i, { chosen: c, product_id: c.id, found: [], factor: c.uom?.toUpperCase() === String(r.uom).toUpperCase() ? '1' : String(r.pack || 1) })
  }

  /** Yang ditebak sistem, yang sudah dipilih, hasil pencarian, lalu daftar
   *  bawaan - digabung tanpa kembar. */
  const pilihanProduk = (r: Row): Cand[] =>
    [...(r.chosen ? [r.chosen] : []), ...r.candidates, ...(r.found || []), ...semuaProduk]
      .filter((c, k, a) => a.findIndex((x) => x.id === c.id) === k)

  const lines = rows.map((r) => {
    const f = keepUnit ? 1 : (Number(r.factor) || 1)
    return { ...r, qty: r.quantity * f, price: r.unit_price / f, uomOut: keepUnit ? r.uom : r.chosen?.uom }
  })
  const ready = !!po && !!customerId && !dup && rows.length > 0 && rows.every((r) => r.chosen)

  const create = async () => {
    setBusy(true)
    try {
      const res = await axiosInstance.post('/api/sales/orders/import-po/create', {
        customer_id: customerId, po_number: po.po_number, po_date: po.po_date, expired_date: expired || null, terms_days: po.terms_days,
        required_date: po.required_date || null, delivery_address: po.ship_to || null, catatan: po.catatan || null,
        terms_text: po.terms_text || null,
        items: lines.map((l) => ({ plu: l.plu, product_id: l.chosen!.id, quantity: l.qty, unit_price: l.price, discount_percent: l.discount_percent, uom: l.uomOut, description: l.name })),
      })
      showSuccess(`Sales Order draf ${res.data.order_number} dibuat`)
      onClose()
      navigate(`/app/sales/orders/${res.data.order_id}`)
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Gagal membuat Sales Order')
    } finally { setBusy(false) }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="max-h-[90vh] w-full max-w-4xl overflow-y-auto rounded-lg bg-white p-5 shadow-xl dark:bg-gray-800" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between">
          <div>
            <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Impor PO Pelanggan (PDF)</h3>
            <p className="text-xs text-gray-500 dark:text-gray-400">Unggah PO dari pelanggan. Sistem membaca isinya, Anda cek dan petakan barangnya, lalu dibuat menjadi Sales Order draf.</p>
          </div>
          <button type="button" className="text-gray-400 hover:text-gray-700 dark:hover:text-white" onClick={onClose}>✕</button>
        </div>

        {!po && (
          <div className="mt-4 rounded-md border border-dashed border-gray-300 p-8 text-center dark:border-gray-600">
            <input ref={fileRef} type="file" accept="application/pdf" className="hidden" onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
            <button type="button" disabled={busy} className="btn-primary" onClick={() => fileRef.current?.click()}>{busy ? 'Membaca...' : 'Pilih file PDF'}</button>
            <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">
              PDF hasil cetak maupun hasil pindaian. Tata letak yang belum dikenali dibaca otomatis,
              dan hasilnya ditandai supaya diperiksa dulu. Maksimal 10 MB.
            </p>
          </div>
        )}

        {po && (
          <div className="mt-4 space-y-4">
            {dup && <p className="rounded-md bg-red-50 p-2 text-sm text-red-700 dark:bg-red-900/20 dark:text-red-300">PO {po.po_number} sudah pernah dibuat sebagai {dup}. Tidak bisa diimpor ulang.</p>}
            {/* Dari mana angkanya datang menentukan seberapa perlu diperiksa -
                pembacaan pola selalu sama hasilnya, pembacaan AI tidak dijamin. */}
            {po.sumber === 'ai' && (
              <p className="rounded-md border border-amber-300 bg-amber-50 p-2 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-100">
                <b>Dibaca otomatis.</b> Tata letak PO ini belum dikenali, jadi isinya dibaca AI.
                Cocokkan nomor PO, jumlah, dan harga dengan dokumen aslinya sebelum disimpan.
              </p>
            )}
            {(po.warnings || []).map((w: string, i: number) => <p key={i} className="rounded-md bg-amber-50 p-2 text-sm text-amber-800 dark:bg-amber-900/20 dark:text-amber-300">{w}</p>)}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm md:grid-cols-4">
              <div><div className="text-xs text-gray-500 dark:text-gray-400">No. PO</div><b>{po.po_number || '-'}</b></div>
              <div><div className="text-xs text-gray-500 dark:text-gray-400">Tanggal PO</div>{po.po_date || '-'}</div>
              <div><div className="text-xs text-gray-500 dark:text-gray-400">Termin</div>{po.terms_days ? `Net ${po.terms_days}` : (po.terms_text || '-')}</div>
              <div><div className="text-xs text-gray-500 dark:text-gray-400">Kirim ke</div>{po.ship_to || '-'}</div>
              {po.required_date && <div><div className="text-xs text-gray-500 dark:text-gray-400">Tgl dibutuhkan</div>{po.required_date}</div>}
              {po.catatan && po.catatan !== po.terms_text && <div className="sm:col-span-2 md:col-span-4"><div className="text-xs text-gray-500 dark:text-gray-400">Catatan dari PO</div>{po.catatan}</div>}
            </div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <div>
                <label className="mb-1 block text-sm font-medium">Tgl Expired PO</label>
                <input type="date" className="input-field" value={expired} onChange={(e) => setExpired(e.target.value)} />
              </div>
              <label className="flex items-center gap-2 self-end text-sm">
                <input type="checkbox" checked={keepUnit} onChange={(e) => setKeepUnit(e.target.checked)} />
                Pakai satuan PO apa adanya (mis. carton)
              </label>
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium">Pelanggan *</label>
              <SearchableSelect
                options={customers.map((c) => ({ id: c.id, name: c.name }))}
                value={customerId === '' ? null : customerId}
                onChange={(v) => setCustomerId(v === null ? '' : Number(v))}
                placeholder="Ketik nama pelanggan"
              />
              {!customerId && (
                <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">
                  {customers.length
                    ? 'Pelanggan tidak terdeteksi otomatis dari PO - pilih sendiri dari daftar.'
                    : 'Belum ada pelanggan aktif. Daftarkan dulu di menu Pelanggan.'}
                </p>
              )}
            </div>

            <div className="space-y-3">
              {rows.map((r, i) => {
                const l = lines[i]
                return (
                  <div key={i} className="rounded-md border border-gray-200 p-3 dark:border-gray-700">
                    <div className="text-sm"><b>PLU {r.plu}</b> · {r.name}</div>
                    <div className="mt-1 text-xs text-gray-500 dark:text-gray-400">PO: {r.quantity.toLocaleString('id-ID')} {r.uom} (isi {r.pack}) × {rp(r.unit_price)}, diskon {r.discount_percent}%</div>
                    <div className="mt-2 grid grid-cols-1 gap-2 md:grid-cols-2">
                      <div>
                        <label className="text-xs text-gray-500 dark:text-gray-400">Produk kita *</label>
                        <SearchableSelect
                          options={pilihanProduk(r).map((c) => ({
                            id: c.id, code: c.code,
                            name: `${c.code} - ${c.name} (${c.uom})${c.via ? ` · ${c.via}` : ''}`,
                          }))}
                          value={r.chosen?.id ?? null}
                          onChange={(v) => { const c = pilihanProduk(r).find((x) => x.id === Number(v)); if (c) pick(i, c) }}
                          placeholder="Ketik kode atau nama produk"
                        />
                        <input className="input-field mt-1" placeholder="Cari produk lain di server (kode atau nama)" value={r.q || ''} onChange={(e) => search(i, e.target.value)} />
                      </div>
                      <div>
                        <label className="text-xs text-gray-500 dark:text-gray-400">1 {r.uom} = berapa {r.chosen?.uom || 'satuan produk'}</label>
                        <input className="input-field" type="number" min="0" step="any" value={r.factor} onChange={(e) => update(i, { factor: e.target.value })} />
                        {r.chosen && <p className="mt-1 text-xs text-emerald-700 dark:text-emerald-300">SO: {l.qty.toLocaleString('id-ID')} {l.uomOut} × {rp(l.price)}, diskon {r.discount_percent}%</p>}
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
            <p className="text-xs text-gray-500 dark:text-gray-400">Total PO (dengan PPN): {rp(rows.reduce((a, r) => a + r.total, 0))}. PPN di SO mengikuti pengaturan produk. Kode PLU disimpan sebagai kode barang pelanggan supaya PO berikutnya cocok otomatis.</p>
            <div className="flex justify-end gap-2 flex-wrap">
              <button type="button" className="btn-secondary" onClick={() => { setPo(null); setRows([]) }}>Ganti file</button>
              <button type="button" className="btn-primary disabled:opacity-50" disabled={!ready || busy} onClick={create}>{busy ? 'Membuat...' : 'Buat SO draf'}</button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
