import React, { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import axiosInstance from '../../utils/axiosConfig'
import SearchableSelect from '../../components/SearchableSelect'
import NumberInput from '../../components/ui/NumberInput'
import Trash2 from 'lucide-react/dist/esm/icons/trash-2'

interface Opsi { key: string; label: string }
interface Barang { kind: 'product' | 'material'; id: number; code: string; name: string; uom: string }

interface Baris {
  kunci: number
  barang: Barang | null          // null = diketik bebas
  item_name: string
  quantity: string
  uom: string
  unit_price: string
  notes: string
}

const today = () => new Date().toISOString().slice(0, 10)
const rp = (n: number) => `Rp ${Number(n || 0).toLocaleString('id-ID', { maximumFractionDigits: 2 })}`

/** Pengajuan Bon Pembelian Barang.
 *
 *  Yang mengisi ini bisa siapa saja yang belanja - staff admin yang beli obeng
 *  set, orang IT yang beli toolkit jaringan, QC yang beli bahan sampling. Jadi
 *  layar ini HANYA menanyakan yang dia tahu: beli apa, di mana, berapa, untuk
 *  keperluan apa, uangnya dari mana. Tidak ada akun perkiraan, tidak ada
 *  gudang, tidak ada jurnal - itu bagian Finance saat memproses. */
export default function PurchaseVoucherForm() {
  const navigate = useNavigate()
  const [opsi, setOpsi] = useState<any>(null)
  const [cari, setCari] = useState<Barang[]>([])
  const [simpan, setSimpan] = useState(false)
  const [berkas, setBerkas] = useState<File[]>([])
  const [tautan, setTautan] = useState('')
  const [f, setF] = useState({
    voucher_date: today(),
    source_type: 'toko',
    supplier_id: '' as string,
    source_name: '',
    expense_kind: '',
    settlement_request: 'bayar_sendiri',
    reference_number: '',
    notes: '',
  })
  const set = (k: keyof typeof f, v: any) => setF((p) => ({ ...p, [k]: v }))
  const [baris, setBaris] = useState<Baris[]>([{
    kunci: 1, barang: null, item_name: '', quantity: '1', uom: '', unit_price: '', notes: '',
  }])

  useEffect(() => {
    axiosInstance.get('/api/purchase-vouchers/pilihan')
      .then((r) => setOpsi(r.data))
      .catch(() => toast.error('Gagal memuat pilihan formulir'))
    axiosInstance.get('/api/purchase-vouchers/barang')
      .then((r) => setCari(r.data.barang || []))
      .catch(() => undefined)
  }, [])

  const ubah = (kunci: number, patch: Partial<Baris>) =>
    setBaris((p) => p.map((b) => (b.kunci === kunci ? { ...b, ...patch } : b)))
  const tambah = () => setBaris((p) => [...p, {
    kunci: Math.max(0, ...p.map((x) => x.kunci)) + 1, barang: null, item_name: '',
    quantity: '1', uom: '', unit_price: '', notes: '',
  }])
  const buang = (kunci: number) => setBaris((p) => (p.length > 1 ? p.filter((b) => b.kunci !== kunci) : p))

  const total = useMemo(
    () => baris.reduce((a, b) => a + (Number(b.quantity) || 0) * (Number(b.unit_price) || 0), 0),
    [baris])

  // Bukti yang wajib - aturannya sama dengan yang dijaga server
  // (PurchaseVoucher.bukti_kurang). Dicek di sini supaya orangnya tahu sebelum
  // mengirim, bukan setelah bonnya tersimpan tanpa bukti.
  // Cerminan PERSIS aturan server (PurchaseVoucher.bukti_kurang). Dulu layar
  // ini selalu mewajibkan berkas, padahal belanja online yang dibayar
  // perusahaan cukup tautannya - tombol Ajukan tetap mati walau server akan
  // menerimanya.
  const perluTautan = f.source_type === 'online'
  const perluBerkas = f.settlement_request === 'bayar_sendiri'
    || ['toko', 'lainnya', 'supplier'].includes(f.source_type)
  const labelBerkas = f.settlement_request === 'bayar_sendiri'
    ? 'Invoice/nota yang Anda bayar sendiri (PDF atau tangkapan layar)'
    : f.source_type === 'supplier' ? 'Nota atau invoice pemasok' : 'Foto nota toko'
  const buktiKurang = [
    perluTautan && !tautan.trim() ? 'tautan pesanan online' : '',
    perluBerkas && berkas.length === 0 ? labelBerkas.toLowerCase() : '',
  ].filter(Boolean)

  const kirim = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!f.expense_kind) { toast.error('Pilih keperluan belanjanya'); return }
    if (!f.source_name.trim() && !f.supplier_id) { toast.error('Isi beli di mana'); return }
    setSimpan(true)
    try {
      const res = await axiosInstance.post('/api/purchase-vouchers', {
        ...f,
        supplier_id: f.supplier_id ? Number(f.supplier_id) : undefined,
        items: baris.map((b) => ({
          product_id: b.barang?.kind === 'product' ? b.barang.id : undefined,
          material_id: b.barang?.kind === 'material' ? b.barang.id : undefined,
          item_name: b.item_name || b.barang?.name,
          quantity: Number(b.quantity) || 0,
          uom: b.uom || b.barang?.uom,
          unit_price: Number(b.unit_price) || 0,
          notes: b.notes || undefined,
        })),
      })
      const vid = res.data?.id
      const gagal: string[] = []
      if (tautan.trim()) {
        try {
          await axiosInstance.post(`/api/purchase-vouchers/${vid}/bukti`, { url: tautan.trim() })
        } catch { gagal.push('tautan') }
      }
      for (const file of berkas) {
        const fd = new FormData()
        fd.append('file', file)
        try {
          await axiosInstance.post(`/api/purchase-vouchers/${vid}/bukti`, fd,
            { headers: { 'Content-Type': 'multipart/form-data' } })
        } catch { gagal.push(file.name) }
      }
      if (gagal.length) {
        toast.error(`Bon ${res.data?.number} tersimpan, tapi bukti ini gagal diunggah: `
          + `${gagal.join(', ')}. Buka rincian bonnya dan unggah lagi — tanpa bukti `
          + 'bonnya tidak bisa diproses Finance.')
      } else {
        toast.success(`Bon ${res.data?.number} diajukan beserta buktinya, menunggu Finance`)
      }
      navigate('/app/purchasing/bon-pembelian')
    } catch (err: any) {
      toast.error(err.response?.data?.error || 'Gagal mengajukan bon')
    } finally { setSimpan(false) }
  }

  if (!opsi) return <div className="p-6 text-sm text-gray-500">Memuat…</div>

  return (
    <form onSubmit={kirim} className="mx-auto max-w-5xl space-y-5 p-4 md:p-6">
      <div>
        <div className="fn-label mb-1.5">PEMBELIAN · BON</div>
        <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-gray-900 dark:text-white">
          Ajukan Bon Pembelian Barang
        </h1>
        <p className="text-sm text-gray-500 dark:text-gray-400">
          Untuk belanja yang tidak lewat PO: beli di toko, pasar, atau online. Isi apa yang Anda
          beli dan berapa harganya — akun biaya, gudang, dan jurnalnya ditentukan Finance saat
          bon ini diproses.
        </p>
      </div>

      <div className="rounded-xl border border-gray-200 p-4 dark:border-gray-700">
        <div className="grid gap-4 md:grid-cols-3">
          <label className="text-sm">
            <div className="mb-1 text-gray-500 dark:text-gray-400">Tanggal belanja</div>
            <input type="date" className="input-field" value={f.voucher_date}
                   onChange={(e) => set('voucher_date', e.target.value)} required />
          </label>
          <label className="text-sm">
            <div className="mb-1 text-gray-500 dark:text-gray-400">Beli di mana</div>
            <select className="input-field" value={f.source_type}
                    onChange={(e) => set('source_type', e.target.value)}>
              {opsi.sumber.map((o: Opsi) => <option key={o.key} value={o.key}>{o.label}</option>)}
            </select>
          </label>
          {f.source_type === 'supplier' ? (
            <label className="text-sm">
              <div className="mb-1 text-gray-500 dark:text-gray-400">Pemasok</div>
              <SearchableSelect
                options={opsi.suppliers.map((s: any) => ({ id: s.id, name: `${s.code} - ${s.name}` }))}
                value={f.supplier_id ? Number(f.supplier_id) : null}
                onChange={(v) => {
                  set('supplier_id', String(v || ''))
                  const s = opsi.suppliers.find((x: any) => x.id === Number(v))
                  if (s) set('source_name', s.name)
                }}
                placeholder="Pilih pemasok"
              />
            </label>
          ) : (
            <label className="text-sm">
              <div className="mb-1 text-gray-500 dark:text-gray-400">Nama toko / lapak</div>
              <input className="input-field" value={f.source_name} placeholder="mis. Tokopedia - Toko Sinar"
                     onChange={(e) => set('source_name', e.target.value)} />
            </label>
          )}
        </div>

        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <label className="text-sm">
            <div className="mb-1 text-gray-500 dark:text-gray-400">Untuk keperluan apa</div>
            <select className="input-field" value={f.expense_kind} required
                    onChange={(e) => set('expense_kind', e.target.value)}>
              <option value="">Pilih keperluan</option>
              {opsi.keperluan.map((o: Opsi) => <option key={o.key} value={o.key}>{o.label}</option>)}
            </select>
          </label>
          <label className="text-sm">
            <div className="mb-1 text-gray-500 dark:text-gray-400">Uangnya dari mana</div>
            <select className="input-field" value={f.settlement_request}
                    onChange={(e) => set('settlement_request', e.target.value)}>
              {opsi.uang_dari.map((o: Opsi) => <option key={o.key} value={o.key}>{o.label}</option>)}
            </select>
          </label>
        </div>

        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <label className="text-sm">
            <div className="mb-1 text-gray-500 dark:text-gray-400">No. nota / struk</div>
            <input className="input-field" value={f.reference_number}
                   onChange={(e) => set('reference_number', e.target.value)} />
          </label>
          <label className="text-sm">
            <div className="mb-1 text-gray-500 dark:text-gray-400">Keterangan</div>
            <input className="input-field" value={f.notes}
                   placeholder={f.settlement_request === 'bayar_sendiri'
                     ? 'mis. ditalangi Pak Yanto, minta diganti'
                     : 'keperluan belanjanya'}
                   onChange={(e) => set('notes', e.target.value)} />
          </label>
        </div>
      </div>

      <div className="rounded-xl border border-gray-200 dark:border-gray-700">
        <div className="flex items-center justify-between border-b border-gray-200 px-4 py-3 dark:border-gray-700">
          <div>
            <div className="text-sm font-medium text-gray-900 dark:text-white">Barang yang dibeli</div>
            <div className="text-xs text-gray-500 dark:text-gray-400">
              Ketik nama barangnya seperti tertulis di nota. Kalau barangnya memang barang pabrik
              yang sudah terdaftar, pilih dari daftar supaya Finance bisa memasukkannya ke gudang.
            </div>
          </div>
          <button type="button" onClick={tambah} className="shrink-0 text-sm text-blue-600 hover:underline dark:text-blue-400">
            + Tambah baris
          </button>
        </div>
        <div className="space-y-3 p-4">
          {baris.map((b, i) => (
            <div key={b.kunci} className="rounded-lg border border-gray-200 p-3 dark:border-gray-700">
              <div className="mb-2 flex items-center justify-between">
                <span className="text-xs text-gray-400">Baris {i + 1}</span>
                <button type="button" onClick={() => buang(b.kunci)} className="text-gray-400 hover:text-red-600">
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
              <div className="grid gap-3 md:grid-cols-2">
                <label className="text-sm">
                  <div className="mb-1 text-gray-500 dark:text-gray-400">Nama barang *</div>
                  <input className="input-field" value={b.item_name} required
                         placeholder="mis. Obeng set 12 mata"
                         onChange={(e) => ubah(b.kunci, { item_name: e.target.value })} />
                </label>
                <label className="text-sm">
                  <div className="mb-1 text-gray-500 dark:text-gray-400">
                    Barang pabrik yang terdaftar? (boleh dikosongkan)
                  </div>
                  <SearchableSelect
                    options={cari.map((x) => ({ id: `${x.kind}-${x.id}`, name: `${x.code} - ${x.name} (${x.uom})` }))}
                    value={b.barang ? `${b.barang.kind}-${b.barang.id}` : null}
                    onChange={(v) => {
                      const found = cari.find((x) => `${x.kind}-${x.id}` === v) || null
                      ubah(b.kunci, { barang: found, item_name: found ? found.name : b.item_name,
                                      uom: found ? found.uom : b.uom })
                    }}
                    placeholder="Ketik kode atau nama barang" />
                </label>
              </div>
              <div className="mt-3 grid gap-3 md:grid-cols-4">
                <label className="text-sm">
                  <div className="mb-1 text-gray-500 dark:text-gray-400">Jumlah</div>
                  <NumberInput className="input-field" value={b.quantity}
                               onChange={(e) => ubah(b.kunci, { quantity: e.target.value })} />
                </label>
                <label className="text-sm">
                  <div className="mb-1 text-gray-500 dark:text-gray-400">Satuan</div>
                  <input className="input-field" value={b.uom} placeholder="pcs / set / kg"
                         onChange={(e) => ubah(b.kunci, { uom: e.target.value })} />
                </label>
                <label className="text-sm">
                  <div className="mb-1 text-gray-500 dark:text-gray-400">Harga satuan</div>
                  <NumberInput className="input-field" value={b.unit_price}
                               onChange={(e) => ubah(b.kunci, { unit_price: e.target.value })} />
                </label>
                <div className="text-sm">
                  <div className="mb-1 text-gray-500 dark:text-gray-400">Jumlah harga</div>
                  <div className="input-field bg-gray-50 tabular-nums dark:bg-gray-800">
                    {rp((Number(b.quantity) || 0) * (Number(b.unit_price) || 0))}
                  </div>
                </div>
              </div>
              <label className="mt-3 block text-sm">
                <div className="mb-1 text-gray-500 dark:text-gray-400">Keterangan baris</div>
                <input className="input-field" value={b.notes} placeholder="mis. untuk mesin 3"
                       onChange={(e) => ubah(b.kunci, { notes: e.target.value })} />
              </label>
            </div>
          ))}
        </div>
        <div className="flex items-center justify-between border-t border-gray-200 px-4 py-3 dark:border-gray-700">
          <span className="text-sm text-gray-500 dark:text-gray-400">Total bon</span>
          <span className="text-lg font-semibold tabular-nums text-gray-900 dark:text-white">{rp(total)}</span>
        </div>
      </div>

      <div className="rounded-xl border border-gray-200 p-4 dark:border-gray-700">
        <div className="mb-1 text-sm font-medium text-gray-900 dark:text-white">Bukti belanja</div>
        <p className="mb-3 text-xs text-gray-500 dark:text-gray-400">
          Harus ada bukti bahwa belanjanya benar-benar terjadi — Finance tidak bisa
          menjurnalkan bon tanpa ini.
        </p>
        <div className="grid gap-4 md:grid-cols-2">
          <label className="text-sm">
            <div className="mb-1 text-gray-500 dark:text-gray-400">{labelBerkas}</div>
            <input type="file" multiple accept="image/*,.pdf" className="input-field py-1.5"
                   onChange={(e) => {
                     // Ditambahkan, bukan menggantikan: memilih nota kedua tidak
                     // boleh membuang nota pertama yang sudah dipilih.
                     const baru = Array.from(e.target.files || [])
                     setBerkas((p) => [...p, ...baru.filter((x) => !p.some((y) => y.name === x.name && y.size === x.size))])
                     e.target.value = ''
                   }} />
            {berkas.length > 0 && (
              <ul className="mt-1 space-y-0.5 text-xs text-gray-500 dark:text-gray-400">
                {berkas.map((b, i) => (
                  <li key={`${b.name}-${i}`} className="flex items-center gap-2">
                    <span>{b.name} · {(b.size / 1024).toFixed(0)} KB</span>
                    <button type="button" className="text-gray-400 hover:text-red-600"
                            onClick={() => setBerkas((p) => p.filter((_, j) => j !== i))}>buang</button>
                  </li>
                ))}
              </ul>
            )}
          </label>
          {(
            <label className="text-sm">
              <div className="mb-1 text-gray-500 dark:text-gray-400">
                Tautan pesanan / produk{perluTautan ? '' : ' (opsional)'}
              </div>
              <input className="input-field" value={tautan} placeholder="https://..."
                     onChange={(e) => setTautan(e.target.value)} />
            </label>
          )}
        </div>
        {buktiKurang.length > 0 && (
          <p className="mt-3 text-xs text-amber-700 dark:text-amber-300">
            Masih kurang: {buktiKurang.join('; ')}.
          </p>
        )}
      </div>

      <div className="flex justify-end gap-2">
        <button type="button" className="btn-secondary"
                onClick={() => navigate('/app/purchasing/bon-pembelian')}>Batal</button>
        <button type="submit" className="btn-primary disabled:opacity-50"
                disabled={simpan || total <= 0 || buktiKurang.length > 0}>
          {simpan ? 'Mengajukan…' : 'Ajukan bon'}
        </button>
      </div>
    </form>
  )
}
