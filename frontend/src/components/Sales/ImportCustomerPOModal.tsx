import { useEffect, useMemo, useRef, useState } from 'react'
import { reloadList, useItemsChanged } from '../../utils/itemsChanged';
import NumberInput from '../../components/ui/NumberInput'
import { useNavigate } from 'react-router-dom'
import axiosInstance from '../../utils/axiosConfig'
import SearchableSelect from '../SearchableSelect'
import { showError, showSuccess } from '../ui/Toast'

interface Cand { id: number; code: string; name: string; uom: string; via?: string }
interface Baris {
  plu: string; name: string; uom: string; pack: number
  quantity: number; unit_price: number; discount_percent: number; total: number
}

/** Satu berkas PO = satu SO.
 *
 *  Nomor PO pelanggan hanya satu per SO, dan penjaga PO ganda bekerja atas
 *  nomor itu - jadi dua PO tetap jadi dua SO, bukan digabung.
 */
interface Dok {
  namaBerkas: string
  error?: string
  po: any
  customers: { id: number; name: string }[]
  customerId: number | ''
  dup: string | null
  dupUnggahan?: string
  rows: Baris[]
  hasil?: { nomor: string; id: number }
  gagal?: string
}

/** Pemetaan barang dipegang per KODE BARANG PELANGGAN, bukan per dokumen.
 *
 *  Beberapa PO dari pelanggan yang sama biasanya berisi barang yang itu-itu
 *  juga; yang berbeda cuma nomor PO dan jumlahnya. Memetakannya sekali per
 *  berkas berarti mengerjakan hal yang sama berulang kali, dan layarnya
 *  memanjang tanpa guna (keluhan 2026-12-01). */
interface Petakan { plu: string; name: string; uom: string; pack: number; candidates: Cand[]; chosen: Cand | null; factor: string; q?: string; found?: Cand[] }

const rp = (n: number) => `Rp ${Math.round(n).toLocaleString('id-ID')}`
const BATAS_UNGGAH_MB = 15
const mb = (b: number) => (b / 1024 / 1024).toFixed(1)

export default function ImportCustomerPOModal({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate()
  const fileRef = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [dokumen, setDokumen] = useState<Dok[]>([])
  const [petakan, setPetakan] = useState<Petakan[]>([])
  const [customerId, setCustomerId] = useState<number | ''>('')
  const [expired, setExpired] = useState('')
  const [keepUnit, setKeepUnit] = useState(false)
  // Pelanggan kadang memecah satu pesanan jadi beberapa PO (batas nilai per
  // dokumen) sementara pengirimannya tetap sekali - jadi digabung jadi satu SO.
  // Nomor PO-nya tetap disimpan semua, bukan dibuang.
  const [gabung, setGabung] = useState(false)
  const [semuaProduk, setSemuaProduk] = useState<Cand[]>([])

  useEffect(() => {
    if (!dokumen.length) return
    axiosInstance.get('/api/sales/orders/import-po/products')
      .then((r) => setSemuaProduk(r.data.products || []))
      .catch(() => { /* pemilihnya tetap jalan lewat pencarian */ })
  }, [dokumen.length])

  // Items added while this screen is open show up right away.
  useItemsChanged(() => { if (dokumen.length) reloadList('/api/sales/orders/import-po/products', (d) => setSemuaProduk(d.products || [])); });

  const upload = async (files: FileList) => {
    const total = Array.from(files).reduce((a, f) => a + f.size, 0)
    if (total > BATAS_UNGGAH_MB * 1024 * 1024) {
      showError(`Total berkas ${mb(total)} MB, melebihi batas ${BATAS_UNGGAH_MB} MB sekali unggah. Unggah beberapa kali saja.`)
      return
    }
    setBusy(true)
    try {
      const fd = new FormData()
      Array.from(files).forEach((f) => fd.append('file', f))
      const r = await axiosInstance.post('/api/sales/orders/import-po/preview', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
      const masuk: any[] = r.data.dokumen || [r.data]
      const docs: Dok[] = masuk.map((d) => ({
        namaBerkas: d.nama_berkas || 'PO.pdf',
        error: d.error,
        po: d.po || null,
        customers: d.customers || [],
        customerId: d.customer_id || '',
        dup: d.duplicate_of || null,
        dupUnggahan: d.duplikat_dalam_unggahan,
        rows: (d.po?.items || []) as Baris[],
      }))
      setDokumen(docs)

      // Satu baris pemetaan per kode barang pelanggan, bukan per dokumen.
      const peta: Petakan[] = []
      masuk.forEach((d) => (d.po?.items || []).forEach((it: any) => {
        if (peta.some((p) => p.plu === it.plu && p.name === it.name)) return
        const chosen = (it.candidates || []).find((c: Cand) => c.id === it.product_id) || null
        const sama = chosen && chosen.uom?.toUpperCase() === String(it.uom).toUpperCase()
        peta.push({ plu: it.plu, name: it.name, uom: it.uom, pack: it.pack, candidates: it.candidates || [], chosen, factor: sama ? '1' : String(it.pack || 1) })
      }))
      setPetakan(peta)

      const pertama = docs.find((d) => d.customerId)
      setCustomerId(pertama?.customerId || '')
      setExpired(docs.find((d) => d.po?.expired_date)?.po.expired_date || '')
      setKeepUnit(/indomaret|indomarco/i.test(String((docs[0]?.customers || [])[0]?.name || '')))
    } catch (e: any) {
      if (e?.response?.status === 413) showError(`Berkasnya terlalu besar untuk sekali unggah (${mb(total)} MB). Coba unggah beberapa kali.`)
      else showError(e?.response?.data?.error || 'Gagal membaca PDF')
    } finally { setBusy(false) }
  }

  const ubahPeta = (i: number, patch: Partial<Petakan>) =>
    setPetakan((ps) => ps.map((p, k) => (k === i ? { ...p, ...patch } : p)))

  const cariProduk = async (i: number, q: string) => {
    ubahPeta(i, { q })
    if (q.trim().length < 2) return ubahPeta(i, { found: [] })
    try {
      const r = await axiosInstance.get('/api/sales/orders/import-po/products', { params: { q } })
      ubahPeta(i, { q, found: r.data.products || [] })
    } catch { /* abaikan */ }
  }

  const pilihanProduk = (p: Petakan): Cand[] =>
    [...(p.chosen ? [p.chosen] : []), ...p.candidates, ...(p.found || []), ...semuaProduk]
      .filter((c, k, a) => a.findIndex((x) => x.id === c.id) === k)

  const petaDari = (b: Baris) => petakan.find((p) => p.plu === b.plu && p.name === b.name)

  /** Baris PO -> baris SO, memakai pemetaan bersama. */
  const keSO = (b: Baris) => {
    const p = petaDari(b)
    const f = keepUnit ? 1 : (Number(p?.factor) || 1)
    return { qty: b.quantity * f, price: b.unit_price / f, uom: keepUnit ? b.uom : p?.chosen?.uom, produk: p?.chosen || null }
  }

  const semuaDipetakan = petakan.length > 0 && petakan.every((p) => p.chosen)
  const bisaDibuat = (d: Dok) => !d.error && !d.hasil && !!d.po && !d.dup && !d.dupUnggahan && d.rows.length > 0
  const jumlahSiap = dokumen.filter(bisaDibuat).length
  const siap = !!customerId && semuaDipetakan && jumlahSiap > 0
  const sudahDibuat = dokumen.filter((d) => d.hasil)

  /** Pelanggan di tiap PDF sama atau tidak - kalau berbeda, satu pilihan untuk
   *  semuanya justru menyesatkan. */
  const beberapaPelanggan = useMemo(() => {
    const hint = new Set(dokumen.filter((d) => d.po).map((d) => String(d.po.customer_hint || '').toUpperCase()))
    return hint.size > 1
  }, [dokumen])

  /** Selisih hari tanggal kirim paling awal dan paling akhir di PO yang ikut.
   *  Digabung jadi satu SO hanya kalau <= 30 hari (Bayu, 2026-12-15);
   *  server menolak dengan aturan yang sama. */
  const selisihKirim = (() => {
    const t = dokumen.filter(bisaDibuat).map((d) => d.po.required_date).filter(Boolean)
      .map((x: string) => new Date(String(x).slice(0, 10)).getTime()).filter((x: number) => !Number.isNaN(x))
    return t.length > 1 ? Math.round((Math.max(...t) - Math.min(...t)) / 86400000) : 0
  })()
  const kirimTerlaluJauh = gabung && selisihKirim > 30

  /** Baris SO dari PO-PO yang dicentang. Qty dijumlahkan LINTAS PO jadi satu
   *  baris per (produk, harga, diskon, satuan), dan rincian per PO ikut
   *  terbawa di `po_rincian` - dicetak sebagai keterangan di bawah nama
   *  barang ("keterangan dipisah, jumlahnya jadi satu", 2026-12-15).
   *  Sebelumnya (2 Des) tiap PO jadi baris sendiri. */
  const barisGabungan = () => {
    const keluar: { plu: string; name: string; product_id: number; quantity: number; unit_price: number; discount_percent: number; uom?: string; customer_po_number: string; po_rincian: { po_number: string; qty: number }[] }[] = []
    dokumen.filter(bisaDibuat).forEach((d) => d.rows.forEach((b) => {
      const l = keSO(b)
      if (!l.produk) return
      const po = d.po.po_number || ''
      let sama = keluar.find((x) => x.product_id === l.produk!.id && x.unit_price === l.price && x.discount_percent === b.discount_percent && x.uom === l.uom)
      if (!sama) {
        sama = { plu: b.plu, name: b.name, product_id: l.produk.id, quantity: 0, unit_price: l.price, discount_percent: b.discount_percent, uom: l.uom, customer_po_number: po, po_rincian: [] }
        keluar.push(sama)
      }
      sama.quantity += l.qty
      const r = sama.po_rincian.find((x) => x.po_number === po)
      if (r) r.qty += l.qty
      else sama.po_rincian.push({ po_number: po, qty: l.qty })
    }))
    return keluar
  }

  const buatGabungan = async () => {
    const ikut = dokumen.filter(bisaDibuat)
    const tanggal = ikut.map((d) => d.po.required_date).filter(Boolean).sort()
    setBusy(true)
    try {
      const res = await axiosInstance.post('/api/sales/orders/import-po/create', {
        customer_id: customerId,
        pos: ikut.map((d) => ({ po_number: d.po.po_number, po_date: d.po.po_date, required_date: d.po.required_date })),
        po_date: ikut[0].po.po_date, expired_date: expired || null,
        terms_days: ikut[0].po.terms_days, terms_text: ikut[0].po.terms_text || null,
        required_date: tanggal[0] || null,        // yang paling awal mengikat
        delivery_address: ikut[0].po.ship_to || null, catatan: ikut[0].po.catatan || null,
        items: barisGabungan().map((b) => ({ plu: b.plu, product_id: b.product_id, quantity: b.quantity, unit_price: b.unit_price, discount_percent: b.discount_percent, uom: b.uom, customer_po_number: b.po_rincian.length === 1 ? b.customer_po_number : '', po_rincian: b.po_rincian.filter((r) => r.po_number), description: b.name })),
      })
      const hasil = { nomor: res.data.order_number, id: res.data.order_id }
      setDokumen((ds) => ds.map((x) => (bisaDibuat(x) ? { ...x, hasil, gagal: undefined } : x)))
      showSuccess(`Sales Order draf ${hasil.nomor} dibuat untuk ${ikut.length} PO`)
    } catch (e: any) {
      const pesan = e?.response?.data?.error || 'Gagal membuat Sales Order'
      setDokumen((ds) => ds.map((x) => (bisaDibuat(x) ? { ...x, gagal: pesan } : x)))
    } finally { setBusy(false) }
  }

  const buatSemua = async () => {
    setBusy(true)
    const hasil: { nomor: string; id: number }[] = []
    for (let i = 0; i < dokumen.length; i++) {
      const d = dokumen[i]
      if (!bisaDibuat(d)) continue
      try {
        const res = await axiosInstance.post('/api/sales/orders/import-po/create', {
          customer_id: customerId, po_number: d.po.po_number, po_date: d.po.po_date,
          expired_date: expired || null, terms_days: d.po.terms_days, terms_text: d.po.terms_text || null,
          required_date: d.po.required_date || null, delivery_address: d.po.ship_to || null,
          catatan: d.po.catatan || null,
          items: d.rows.map((b) => {
            const l = keSO(b)
            return { plu: b.plu, product_id: l.produk!.id, quantity: l.qty, unit_price: l.price, discount_percent: b.discount_percent, uom: l.uom, description: b.name }
          }),
        })
        hasil.push({ nomor: res.data.order_number, id: res.data.order_id })
        setDokumen((ds) => ds.map((x, k) => (k === i ? { ...x, hasil: { nomor: res.data.order_number, id: res.data.order_id }, gagal: undefined } : x)))
      } catch (e: any) {
        // Satu PO gagal tidak membatalkan yang lain: yang sudah jadi tetap
        // jadi, yang gagal disebut alasannya di barisnya sendiri.
        const pesan = e?.response?.data?.error || 'Gagal membuat Sales Order'
        setDokumen((ds) => ds.map((x, k) => (k === i ? { ...x, gagal: pesan } : x)))
      }
    }
    setBusy(false)
    if (!hasil.length) return
    showSuccess(hasil.length === 1 ? `Sales Order draf ${hasil[0].nomor} dibuat` : `${hasil.length} Sales Order draf dibuat`)
    if (hasil.length === 1 && dokumen.length === 1) {
      onClose()
      navigate(`/app/sales/orders/${hasil[0].id}`)
    }
  }

  const daftarPelanggan = dokumen.flatMap((d) => d.customers)
    .filter((c, k, a) => a.findIndex((x) => x.id === c.id) === k)

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="max-h-[90vh] w-full max-w-4xl overflow-y-auto rounded-lg bg-white p-5 shadow-xl dark:bg-gray-800" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between">
          <div>
            <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Impor PO Pelanggan (PDF)</h3>
            <p className="text-xs text-gray-500 dark:text-gray-400">Unggah satu atau beberapa PO sekaligus. Barang dipetakan sekali, berlaku untuk semua PO. Tiap PO jadi satu Sales Order draf.</p>
          </div>
          <button type="button" className="text-gray-400 hover:text-gray-700 dark:hover:text-white" onClick={onClose}>✕</button>
        </div>

        {!dokumen.length && (
          <div className="mt-4 rounded-md border border-dashed border-gray-300 p-8 text-center dark:border-gray-600">
            <input ref={fileRef} type="file" accept="application/pdf" multiple className="hidden"
                   onChange={(e) => e.target.files?.length && upload(e.target.files)} />
            <button type="button" disabled={busy} className="btn-primary" onClick={() => fileRef.current?.click()}>{busy ? 'Membaca...' : 'Pilih file PDF'}</button>
            <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">
              Bisa pilih beberapa berkas sekaligus (maksimal 20). PDF hasil cetak, total maksimal {BATAS_UNGGAH_MB} MB.
            </p>
          </div>
        )}

        {dokumen.length > 0 && (
          <div className="mt-4 space-y-5">
            {beberapaPelanggan && (
              <p className="rounded-md bg-amber-50 p-2 text-sm text-amber-800 dark:bg-amber-900/20 dark:text-amber-300">
                Berkas yang diunggah berasal dari pelanggan yang berbeda. Impor terpisah saja supaya pelanggannya tidak tertukar.
              </p>
            )}

            {/* ---- yang sama untuk semua PO ---- */}
            <div className="space-y-4 rounded-lg border border-gray-200 p-4 dark:border-gray-700">
              <div className="text-sm font-medium text-gray-900 dark:text-white">Berlaku untuk semua PO</div>

              <div>
                <label className="mb-1 block text-sm font-medium">Pelanggan *</label>
                <SearchableSelect
                  options={daftarPelanggan.map((c) => ({ id: c.id, name: c.name }))}
                  value={customerId === '' ? null : customerId}
                  onChange={(v) => setCustomerId(v === null ? '' : Number(v))}
                  placeholder="Ketik nama pelanggan"
                />
                {!customerId && (
                  <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">
                    {daftarPelanggan.length
                      ? 'Pelanggan tidak terdeteksi otomatis dari PO - pilih sendiri dari daftar.'
                      : 'Belum ada pelanggan aktif. Daftarkan dulu di menu Pelanggan.'}
                  </p>
                )}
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

              {dokumen.filter(bisaDibuat).length > 1 && (
                <label className="flex items-start gap-2 rounded-md bg-gray-50 p-3 text-sm dark:bg-gray-900">
                  <input type="checkbox" className="mt-0.5" checked={gabung} onChange={(e) => setGabung(e.target.checked)} />
                  <span>
                    Gabung jadi <b>satu SO</b>
                    <span className="block text-xs text-gray-500 dark:text-gray-400">
                      Untuk pesanan yang dipecah pelanggan jadi beberapa PO tapi dikirim sekali.
                      Semua nomor PO tetap tersimpan di SO-nya. Tanpa ini, tiap PO jadi SO sendiri.
                    </span>
                  </span>
                </label>
              )}

              <div className="space-y-3">
                <div className="text-sm font-medium text-gray-900 dark:text-white">
                  Barang ({petakan.length}) {dokumen.length > 1 && <span className="font-normal text-gray-400">· dipetakan sekali, dipakai semua PO</span>}
                </div>
                {petakan.map((p, i) => (
                  <div key={p.plu + i} className="rounded-md border border-gray-200 p-3 dark:border-gray-700">
                    <div className="text-sm"><b>PLU {p.plu}</b> · {p.name}</div>
                    <div className="mt-2 grid grid-cols-1 gap-2 md:grid-cols-2">
                      <div>
                        <label className="text-xs text-gray-500 dark:text-gray-400">Produk kita *</label>
                        <SearchableSelect
                          options={pilihanProduk(p).map((c) => ({ id: c.id, code: c.code, name: `${c.code} - ${c.name} (${c.uom})${c.via ? ` · ${c.via}` : ''}` }))}
                          value={p.chosen?.id ?? null}
                          onChange={(v) => {
                            const c = pilihanProduk(p).find((x) => x.id === Number(v))
                            if (c) ubahPeta(i, { chosen: c, found: [], factor: c.uom?.toUpperCase() === String(p.uom).toUpperCase() ? '1' : String(p.pack || 1) })
                          }}
                          placeholder="Ketik kode atau nama produk"
                        />
                        <input className="input-field mt-1" placeholder="Cari produk lain di server (kode atau nama)" value={p.q || ''} onChange={(e) => cariProduk(i, e.target.value)} />
                      </div>
                      <div>
                        <label className="text-xs text-gray-500 dark:text-gray-400">1 {p.uom} = berapa {p.chosen?.uom || 'satuan produk'}</label>
                        <NumberInput className="input-field" min="0" value={p.factor} onChange={(e) => ubahPeta(i, { factor: e.target.value })} />
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* ---- yang berbeda tiap PO ---- */}
            <div>
              <div className="mb-2 text-sm font-medium text-gray-900 dark:text-white">PO yang diimpor ({dokumen.length})</div>
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead className="bg-gray-50 text-xs uppercase text-gray-500 dark:bg-gray-900 dark:text-gray-400">
                    <tr>
                      <th className="px-3 py-2 text-left">No. PO</th>
                      <th className="px-3 py-2 text-left">Dibutuhkan</th>
                      <th className="px-3 py-2 text-left">Termin</th>
                      <th className="px-3 py-2 text-right">Jumlah di SO</th>
                      <th className="px-3 py-2 text-right">Nilai PO</th>
                      <th className="px-3 py-2 text-left">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                    {dokumen.map((d, di) => {
                      const nilai = d.rows.reduce((a, b) => a + b.total, 0)
                      const masalah = d.error || d.gagal
                        || (d.dup ? `Sudah pernah dibuat sebagai ${d.dup}` : '')
                        || (d.dupUnggahan ? `Nomor PO sama dengan berkas ${d.dupUnggahan}` : '')
                      return (
                        <tr key={d.namaBerkas + di} className={masalah ? 'text-gray-400' : ''}>
                          <td className="px-3 py-2">
                            <div className="font-medium text-gray-900 dark:text-white">{d.po?.po_number || '-'}</div>
                            <div className="text-[11px] text-gray-400">{d.namaBerkas}</div>
                          </td>
                          <td className="px-3 py-2">{d.po?.required_date || '-'}</td>
                          <td className="px-3 py-2">{d.po?.terms_days ? `Net ${d.po.terms_days}` : (d.po?.terms_text || '-')}</td>
                          <td className="px-3 py-2 text-right tabular-nums">
                            {d.rows.map((b, k) => {
                              const l = keSO(b)
                              return <div key={k}>{l.qty.toLocaleString('id-ID')} {l.uom || b.uom} × {rp(l.price)}</div>
                            })}
                          </td>
                          <td className="px-3 py-2 text-right tabular-nums">{rp(nilai)}</td>
                          <td className="px-3 py-2">
                            {d.hasil ? <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-medium text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-200">SO {d.hasil.nomor}</span>
                              : masalah ? <span className="text-xs text-red-600 dark:text-red-400">{masalah}</span>
                              : <span className="text-xs text-gray-500 dark:text-gray-400">siap</span>}
                            {(d.po?.warnings || []).map((w: string, k: number) => (
                              <span key={k} className="mt-1 block text-[11px] text-amber-700 dark:text-amber-300">{w}</span>
                            ))}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            <p className="text-xs text-gray-500 dark:text-gray-400">
              PPN di SO mengikuti pengaturan produk. Kode PLU disimpan sebagai kode barang pelanggan supaya PO berikutnya cocok otomatis.
              {gabung && ' Qty produk yang sama dijumlahkan jadi satu baris di SO; rincian qty per PO ditulis di bawah nama barangnya.'}
            </p>

            {kirimTerlaluJauh && (
              <p className="rounded-md bg-red-50 p-2 text-sm text-red-700 dark:bg-red-900/20 dark:text-red-300">
                Tanggal kirim PO-PO ini berselisih {selisihKirim} hari. Digabung jadi satu SO hanya boleh kalau selisihnya paling lama 30 hari — matikan gabung dan buat SO terpisah.
              </p>
            )}

            <div className="flex flex-wrap justify-end gap-2">
              {sudahDibuat.length > 0 && (
                <button type="button" className="btn-secondary" onClick={() => { onClose(); navigate('/app/sales/orders') }}>
                  Lihat {sudahDibuat.length} SO yang dibuat
                </button>
              )}
              <button type="button" className="btn-secondary" onClick={() => { setDokumen([]); setPetakan([]) }}>Ganti file</button>
              <button type="button" className="btn-primary disabled:opacity-50" disabled={!siap || busy || kirimTerlaluJauh}
                      onClick={gabung ? buatGabungan : buatSemua}>
                {busy ? 'Membuat...'
                  : gabung ? `Buat 1 SO draf dari ${jumlahSiap} PO`
                  : jumlahSiap > 1 ? `Buat ${jumlahSiap} SO draf` : 'Buat SO draf'}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
