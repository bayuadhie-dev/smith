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

/** Satu berkas PO = satu kartu = satu SO.
 *
 *  Pelanggan yang sama kerap mengirim beberapa PO sekaligus (TMF/2611/0001,
 *  0003, ...). Nomor PO pelanggan hanya satu per SO - dan penjaga PO ganda
 *  bekerja atas nomor itu - jadi yang benar memang satu SO per PO, bukan
 *  digabung jadi satu SO besar.
 */
interface Dok {
  namaBerkas: string
  error?: string
  po: any
  customers: { id: number; name: string }[]
  customerId: number | ''
  dup: string | null
  dupUnggahan?: string
  rows: Row[]
  expired: string
  keepUnit: boolean
  hasil?: { nomor: string; id: number }
  gagal?: string
}

const rp = (n: number) => `Rp ${Math.round(n).toLocaleString('id-ID')}`

/** Batas aman satu kali unggah. Server web menolak kiriman yang lebih besar
 *  dengan 413, dan jawabannya bukan JSON - di layar dulu cuma muncul "Gagal
 *  membaca PDF" tanpa sebab (dilaporkan 2026-12-01). Dicegat di sini supaya
 *  pesannya menyebut ukuran, bukan menyalahkan PDF-nya. */
const BATAS_UNGGAH_MB = 15
const mb = (b: number) => (b / 1024 / 1024).toFixed(1)

export default function ImportCustomerPOModal({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate()
  const fileRef = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [dokumen, setDokumen] = useState<Dok[]>([])
  // Daftar produk bawaan supaya pemilih produk tidak pernah kosong: yang
  // ditebak sistem belum tentu ada, dan orang perlu bisa menelusuri sendiri.
  const [semuaProduk, setSemuaProduk] = useState<Cand[]>([])

  useEffect(() => {
    if (!dokumen.length) return
    axiosInstance.get('/api/sales/orders/import-po/products')
      .then((r) => setSemuaProduk(r.data.products || []))
      .catch(() => { /* pemilihnya tetap jalan lewat pencarian */ })
  }, [dokumen.length])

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
      setDokumen(masuk.map((d): Dok => ({
        namaBerkas: d.nama_berkas || 'PO.pdf',
        error: d.error,
        po: d.po || null,
        customers: d.customers || [],
        customerId: d.customer_id || '',
        dup: d.duplicate_of || null,
        dupUnggahan: d.duplikat_dalam_unggahan,
        expired: d.po?.expired_date || '',
        keepUnit: /indomaret|indomarco/i.test(String((d.customers || [])[0]?.name || '')),
        rows: (d.po?.items || []).map((it: any): Row => {
          const chosen = (it.candidates || []).find((c: Cand) => c.id === it.product_id) || null
          const same = chosen && chosen.uom?.toUpperCase() === String(it.uom).toUpperCase()
          return { ...it, chosen, factor: same ? '1' : String(it.pack || 1) }
        }),
      })))
    } catch (e: any) {
      if (e?.response?.status === 413) {
        showError(`Berkasnya terlalu besar untuk sekali unggah (${mb(total)} MB). Coba unggah beberapa kali.`)
      } else {
        showError(e?.response?.data?.error || 'Gagal membaca PDF')
      }
    } finally { setBusy(false) }
  }

  const ubahDok = (di: number, patch: Partial<Dok>) =>
    setDokumen((ds) => ds.map((d, k) => (k === di ? { ...d, ...patch } : d)))
  const ubahBaris = (di: number, i: number, patch: Partial<Row>) =>
    setDokumen((ds) => ds.map((d, k) => (k === di ? { ...d, rows: d.rows.map((r, j) => (j === i ? { ...r, ...patch } : r)) } : d)))

  const cariProduk = async (di: number, i: number, q: string) => {
    ubahBaris(di, i, { q })
    if (q.trim().length < 2) return ubahBaris(di, i, { found: [] })
    try {
      const r = await axiosInstance.get('/api/sales/orders/import-po/products', { params: { q } })
      ubahBaris(di, i, { q, found: r.data.products || [] })
    } catch { /* abaikan */ }
  }
  const pilihProduk = (di: number, i: number, c: Cand) => {
    const r = dokumen[di].rows[i]
    ubahBaris(di, i, { chosen: c, product_id: c.id, found: [], factor: c.uom?.toUpperCase() === String(r.uom).toUpperCase() ? '1' : String(r.pack || 1) })
  }

  /** Yang ditebak sistem, yang sudah dipilih, hasil pencarian, lalu daftar
   *  bawaan - digabung tanpa kembar. */
  const pilihanProduk = (r: Row): Cand[] =>
    [...(r.chosen ? [r.chosen] : []), ...r.candidates, ...(r.found || []), ...semuaProduk]
      .filter((c, k, a) => a.findIndex((x) => x.id === c.id) === k)

  const barisSO = (d: Dok) => d.rows.map((r) => {
    const f = d.keepUnit ? 1 : (Number(r.factor) || 1)
    return { ...r, qty: r.quantity * f, price: r.unit_price / f, uomOut: d.keepUnit ? r.uom : r.chosen?.uom }
  })

  const siap = (d: Dok) =>
    !d.error && !d.hasil && !!d.po && !!d.customerId && !d.dup && !d.dupUnggahan &&
    d.rows.length > 0 && d.rows.every((r) => r.chosen)

  const jumlahSiap = dokumen.filter(siap).length
  const sudahDibuat = dokumen.filter((d) => d.hasil)

  const buatSemua = async () => {
    setBusy(true)
    const hasil: { nomor: string; id: number }[] = []
    for (let i = 0; i < dokumen.length; i++) {
      const d = dokumen[i]
      if (!siap(d)) continue
      try {
        const res = await axiosInstance.post('/api/sales/orders/import-po/create', {
          customer_id: d.customerId, po_number: d.po.po_number, po_date: d.po.po_date,
          expired_date: d.expired || null, terms_days: d.po.terms_days, terms_text: d.po.terms_text || null,
          required_date: d.po.required_date || null, delivery_address: d.po.ship_to || null,
          catatan: d.po.catatan || null,
          items: barisSO(d).map((l) => ({
            plu: l.plu, product_id: l.chosen!.id, quantity: l.qty, unit_price: l.price,
            discount_percent: l.discount_percent, uom: l.uomOut, description: l.name,
          })),
        })
        hasil.push({ nomor: res.data.order_number, id: res.data.order_id })
        ubahDok(i, { hasil: { nomor: res.data.order_number, id: res.data.order_id }, gagal: undefined })
      } catch (e: any) {
        // Satu PO gagal tidak boleh membatalkan yang lain - yang sudah jadi
        // tetap jadi, yang gagal disebut alasannya di kartunya sendiri.
        ubahDok(i, { gagal: e?.response?.data?.error || 'Gagal membuat Sales Order' })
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

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="max-h-[90vh] w-full max-w-4xl overflow-y-auto rounded-lg bg-white p-5 shadow-xl dark:bg-gray-800" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between">
          <div>
            <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Impor PO Pelanggan (PDF)</h3>
            <p className="text-xs text-gray-500 dark:text-gray-400">Unggah satu atau beberapa PO sekaligus. Sistem membaca isinya, Anda cek dan petakan barangnya, lalu tiap PO jadi satu Sales Order draf.</p>
          </div>
          <button type="button" className="text-gray-400 hover:text-gray-700 dark:hover:text-white" onClick={onClose}>✕</button>
        </div>

        {!dokumen.length && (
          <div className="mt-4 rounded-md border border-dashed border-gray-300 p-8 text-center dark:border-gray-600">
            <input ref={fileRef} type="file" accept="application/pdf" multiple className="hidden"
                   onChange={(e) => e.target.files?.length && upload(e.target.files)} />
            <button type="button" disabled={busy} className="btn-primary" onClick={() => fileRef.current?.click()}>{busy ? 'Membaca...' : 'Pilih file PDF'}</button>
            <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">
              Bisa pilih beberapa berkas sekaligus (maksimal 20). PDF hasil cetak, maksimal 10 MB per berkas.
            </p>
          </div>
        )}

        {dokumen.length > 0 && (
          <div className="mt-4 space-y-5">
            {dokumen.length > 1 && (
              <p className="text-sm text-gray-600 dark:text-gray-300">
                {dokumen.length} berkas dibaca. Tiap PO akan jadi satu Sales Order draf sendiri.
              </p>
            )}

            {dokumen.map((d, di) => (
              <div key={d.namaBerkas + di} className="rounded-lg border border-gray-200 p-4 dark:border-gray-700">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-sm font-medium text-gray-900 dark:text-white">
                    {d.po?.po_number ? `PO ${d.po.po_number}` : d.namaBerkas}
                    <span className="ml-2 text-xs font-normal text-gray-400">{d.namaBerkas}</span>
                  </div>
                  {d.hasil && <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-medium text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-200">SO {d.hasil.nomor} dibuat</span>}
                </div>

                {d.error && <p className="mt-2 rounded-md bg-red-50 p-2 text-sm text-red-700 dark:bg-red-900/20 dark:text-red-300">{d.error}</p>}
                {d.gagal && <p className="mt-2 rounded-md bg-red-50 p-2 text-sm text-red-700 dark:bg-red-900/20 dark:text-red-300">{d.gagal}</p>}
                {d.dup && <p className="mt-2 rounded-md bg-red-50 p-2 text-sm text-red-700 dark:bg-red-900/20 dark:text-red-300">PO {d.po?.po_number} sudah pernah dibuat sebagai {d.dup}. Tidak bisa diimpor ulang.</p>}
                {d.dupUnggahan && <p className="mt-2 rounded-md bg-red-50 p-2 text-sm text-red-700 dark:bg-red-900/20 dark:text-red-300">Nomor PO ini sama dengan berkas {d.dupUnggahan} yang ikut diunggah. Hapus salah satunya.</p>}
                {(d.po?.warnings || []).map((w: string, i: number) => <p key={i} className="mt-2 rounded-md bg-amber-50 p-2 text-sm text-amber-800 dark:bg-amber-900/20 dark:text-amber-300">{w}</p>)}

                {d.po && !d.hasil && (
                  <div className="mt-3 space-y-4">
                    <div className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2 md:grid-cols-4">
                      <div><div className="text-xs text-gray-500 dark:text-gray-400">No. PO</div><b>{d.po.po_number || '-'}</b></div>
                      <div><div className="text-xs text-gray-500 dark:text-gray-400">Tanggal PO</div>{d.po.po_date || '-'}</div>
                      <div><div className="text-xs text-gray-500 dark:text-gray-400">Termin</div>{d.po.terms_days ? `Net ${d.po.terms_days}` : (d.po.terms_text || '-')}</div>
                      <div><div className="text-xs text-gray-500 dark:text-gray-400">Kirim ke</div>{d.po.ship_to || '-'}</div>
                      {d.po.required_date && <div><div className="text-xs text-gray-500 dark:text-gray-400">Tgl dibutuhkan</div>{d.po.required_date}</div>}
                      {d.po.catatan && d.po.catatan !== d.po.terms_text && <div className="sm:col-span-2 md:col-span-4"><div className="text-xs text-gray-500 dark:text-gray-400">Catatan dari PO</div>{d.po.catatan}</div>}
                    </div>

                    <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                      <div>
                        <label className="mb-1 block text-sm font-medium">Tgl Expired PO</label>
                        <input type="date" className="input-field" value={d.expired} onChange={(e) => ubahDok(di, { expired: e.target.value })} />
                      </div>
                      <label className="flex items-center gap-2 self-end text-sm">
                        <input type="checkbox" checked={d.keepUnit} onChange={(e) => ubahDok(di, { keepUnit: e.target.checked })} />
                        Pakai satuan PO apa adanya (mis. carton)
                      </label>
                    </div>

                    <div>
                      <label className="mb-1 block text-sm font-medium">Pelanggan *</label>
                      <SearchableSelect
                        options={d.customers.map((c) => ({ id: c.id, name: c.name }))}
                        value={d.customerId === '' ? null : d.customerId}
                        onChange={(v) => ubahDok(di, { customerId: v === null ? '' : Number(v) })}
                        placeholder="Ketik nama pelanggan"
                      />
                      {!d.customerId && (
                        <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">
                          {d.customers.length
                            ? 'Pelanggan tidak terdeteksi otomatis dari PO - pilih sendiri dari daftar.'
                            : 'Belum ada pelanggan aktif. Daftarkan dulu di menu Pelanggan.'}
                        </p>
                      )}
                    </div>

                    <div className="space-y-3">
                      {d.rows.map((r, i) => {
                        const l = barisSO(d)[i]
                        return (
                          <div key={i} className="rounded-md border border-gray-200 p-3 dark:border-gray-700">
                            <div className="text-sm"><b>PLU {r.plu}</b> · {r.name}</div>
                            <div className="mt-1 text-xs text-gray-500 dark:text-gray-400">PO: {r.quantity.toLocaleString('id-ID')} {r.uom}{r.pack ? ` (isi ${r.pack})` : ''} × {rp(r.unit_price)}, diskon {r.discount_percent}%</div>
                            <div className="mt-2 grid grid-cols-1 gap-2 md:grid-cols-2">
                              <div>
                                <label className="text-xs text-gray-500 dark:text-gray-400">Produk kita *</label>
                                <SearchableSelect
                                  options={pilihanProduk(r).map((c) => ({ id: c.id, code: c.code, name: `${c.code} - ${c.name} (${c.uom})${c.via ? ` · ${c.via}` : ''}` }))}
                                  value={r.chosen?.id ?? null}
                                  onChange={(v) => { const c = pilihanProduk(r).find((x) => x.id === Number(v)); if (c) pilihProduk(di, i, c) }}
                                  placeholder="Ketik kode atau nama produk"
                                />
                                <input className="input-field mt-1" placeholder="Cari produk lain di server (kode atau nama)" value={r.q || ''} onChange={(e) => cariProduk(di, i, e.target.value)} />
                              </div>
                              <div>
                                <label className="text-xs text-gray-500 dark:text-gray-400">1 {r.uom} = berapa {r.chosen?.uom || 'satuan produk'}</label>
                                <input className="input-field" type="number" min="0" step="any" value={r.factor} onChange={(e) => ubahBaris(di, i, { factor: e.target.value })} />
                                {r.chosen && <p className="mt-1 text-xs text-emerald-700 dark:text-emerald-300">SO: {l.qty.toLocaleString('id-ID')} {l.uomOut} × {rp(l.price)}, diskon {r.discount_percent}%</p>}
                              </div>
                            </div>
                          </div>
                        )
                      })}
                    </div>

                    <p className="text-xs text-gray-500 dark:text-gray-400">Total PO (dengan PPN): {rp(d.rows.reduce((a, r) => a + r.total, 0))}</p>
                  </div>
                )}
              </div>
            ))}

            <p className="text-xs text-gray-500 dark:text-gray-400">PPN di SO mengikuti pengaturan produk. Kode PLU disimpan sebagai kode barang pelanggan supaya PO berikutnya cocok otomatis.</p>

            <div className="flex flex-wrap justify-end gap-2">
              {sudahDibuat.length > 0 && (
                <button type="button" className="btn-secondary" onClick={() => { onClose(); navigate('/app/sales/orders') }}>
                  Lihat {sudahDibuat.length} SO yang dibuat
                </button>
              )}
              <button type="button" className="btn-secondary" onClick={() => setDokumen([])}>Ganti file</button>
              <button type="button" className="btn-primary disabled:opacity-50" disabled={!jumlahSiap || busy} onClick={buatSemua}>
                {busy ? 'Membuat...' : jumlahSiap > 1 ? `Buat ${jumlahSiap} SO draf` : 'Buat SO draf'}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
