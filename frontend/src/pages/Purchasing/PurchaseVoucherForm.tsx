import React, { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import axiosInstance from '../../utils/axiosConfig'
import SearchableSelect from '../../components/SearchableSelect'
import NumberInput from '../../components/ui/NumberInput'
import Trash2 from 'lucide-react/dist/esm/icons/trash-2'

interface Opsi { key: string; label: string }
interface Akun { id: number; code: string; name: string }
interface Barang { kind: 'product' | 'material'; id: number; code: string; name: string; uom: string }

interface Baris {
  kunci: number
  barang: Barang | null          // null = diketik bebas
  item_name: string
  quantity: string
  uom: string
  unit_price: string
  location_id: string            // kosong = tidak masuk stok
  account_id: string             // akun beban, untuk baris yang tidak masuk stok
  notes: string
}

const today = () => new Date().toISOString().slice(0, 10)
const rp = (n: number) => `Rp ${Number(n || 0).toLocaleString('id-ID', { maximumFractionDigits: 2 })}`

/** Bon Pembelian Barang: belanja di luar jalur PO -> Penerimaan -> Faktur.
 *  Barang boleh diketik bebas (nama seperti di nota) atau dipilih dari daftar;
 *  yang dipilih dari daftar DAN diberi gudang masuk stok (2026-12-08). */
export default function PurchaseVoucherForm() {
  const navigate = useNavigate()
  const [opsi, setOpsi] = useState<any>(null)
  const [cari, setCari] = useState<Barang[]>([])
  const [simpan, setSimpan] = useState(false)
  const [f, setF] = useState({
    voucher_date: today(),
    source_type: 'toko',
    supplier_id: '' as string,
    source_name: '',
    payment_method: 'kas_bank',
    bank_account_id: '' as string,
    credit_account_id: '' as string,
    petty_cash_fund_id: '' as string,
    reference_number: '',
    notes: '',
  })
  const set = (k: keyof typeof f, v: any) => setF((p) => ({ ...p, [k]: v }))
  const [baris, setBaris] = useState<Baris[]>([{
    kunci: 1, barang: null, item_name: '', quantity: '1', uom: '', unit_price: '',
    location_id: '', account_id: '', notes: '',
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
    quantity: '1', uom: '', unit_price: '', location_id: '', account_id: '', notes: '',
  }])
  const buang = (kunci: number) => setBaris((p) => (p.length > 1 ? p.filter((b) => b.kunci !== kunci) : p))

  const total = useMemo(
    () => baris.reduce((a, b) => a + (Number(b.quantity) || 0) * (Number(b.unit_price) || 0), 0),
    [baris])

  const kirim = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!f.source_name.trim() && !f.supplier_id) { toast.error('Isi beli di mana'); return }
    setSimpan(true)
    try {
      const res = await axiosInstance.post('/api/purchase-vouchers', {
        ...f,
        supplier_id: f.supplier_id ? Number(f.supplier_id) : undefined,
        bank_account_id: f.bank_account_id ? Number(f.bank_account_id) : undefined,
        credit_account_id: f.credit_account_id ? Number(f.credit_account_id) : undefined,
        petty_cash_fund_id: f.petty_cash_fund_id ? Number(f.petty_cash_fund_id) : undefined,
        items: baris.map((b) => ({
          product_id: b.barang?.kind === 'product' ? b.barang.id : undefined,
          material_id: b.barang?.kind === 'material' ? b.barang.id : undefined,
          item_name: b.item_name || b.barang?.name,
          quantity: Number(b.quantity) || 0,
          uom: b.uom || b.barang?.uom,
          unit_price: Number(b.unit_price) || 0,
          location_id: b.location_id ? Number(b.location_id) : undefined,
          account_id: b.account_id ? Number(b.account_id) : undefined,
          notes: b.notes || undefined,
        })),
      })
      toast.success(`Bon ${res.data?.number} tersimpan, jurnalnya terbentuk otomatis`)
      navigate('/app/purchasing/bon-pembelian')
    } catch (err: any) {
      toast.error(err.response?.data?.error || 'Gagal menyimpan bon')
    } finally { setSimpan(false) }
  }

  if (!opsi) return <div className="p-6 text-sm text-gray-500">Memuat…</div>

  return (
    <form onSubmit={kirim} className="mx-auto max-w-6xl space-y-5 p-4 md:p-6">
      <div>
        <div className="fn-label mb-1.5">PEMBELIAN · BON</div>
        <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-gray-900 dark:text-white">
          Bon Pembelian Barang
        </h1>
        <p className="text-sm text-gray-500 dark:text-gray-400">
          Belanja di luar jalur PO → Penerimaan → Faktur. Barang boleh diketik bebas atau dipilih
          dari daftar; yang dipilih dari daftar dan diberi gudang akan menambah stok.
        </p>
      </div>

      <div className="rounded-xl border border-gray-200 p-4 dark:border-gray-700">
        <div className="grid gap-4 md:grid-cols-3">
          <label className="text-sm">
            <div className="mb-1 text-gray-500 dark:text-gray-400">Tanggal bon</div>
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

        <div className="mt-4 grid gap-4 md:grid-cols-3">
          <label className="text-sm">
            <div className="mb-1 text-gray-500 dark:text-gray-400">Dibayar dengan</div>
            <select className="input-field" value={f.payment_method}
                    onChange={(e) => set('payment_method', e.target.value)}>
              {opsi.cara_bayar.map((o: Opsi) => <option key={o.key} value={o.key}>{o.label}</option>)}
            </select>
          </label>
          {f.payment_method === 'kas_bank' && (
            <label className="text-sm">
              <div className="mb-1 text-gray-500 dark:text-gray-400">Akun kas/bank</div>
              <SearchableSelect
                options={opsi.akun_kas.map((a: Akun) => ({ id: a.id, name: `${a.code} - ${a.name}` }))}
                value={f.bank_account_id ? Number(f.bank_account_id) : null}
                onChange={(v) => set('bank_account_id', String(v || ''))}
                placeholder="Pilih kas/bank" />
            </label>
          )}
          {f.payment_method === 'kas_kecil' && (
            <label className="text-sm">
              <div className="mb-1 text-gray-500 dark:text-gray-400">Kas kecil</div>
              <select className="input-field" value={f.petty_cash_fund_id}
                      onChange={(e) => set('petty_cash_fund_id', e.target.value)}>
                <option value="">Pilih kas kecil</option>
                {opsi.kas_kecil.map((k: any) => <option key={k.id} value={k.id}>{k.code} - {k.name}</option>)}
              </select>
            </label>
          )}
          {f.payment_method === 'talangan_karyawan' && (
            <label className="text-sm">
              <div className="mb-1 text-gray-500 dark:text-gray-400">Akun hutang ke karyawan</div>
              <SearchableSelect
                options={opsi.akun_hutang.map((a: Akun) => ({ id: a.id, name: `${a.code} - ${a.name}` }))}
                value={f.credit_account_id ? Number(f.credit_account_id) : null}
                onChange={(v) => set('credit_account_id', String(v || ''))}
                placeholder="Pilih akun hutang" />
            </label>
          )}
          <label className="text-sm">
            <div className="mb-1 text-gray-500 dark:text-gray-400">No. nota / struk</div>
            <input className="input-field" value={f.reference_number}
                   onChange={(e) => set('reference_number', e.target.value)} />
          </label>
        </div>

        <label className="mt-4 block text-sm">
          <div className="mb-1 text-gray-500 dark:text-gray-400">Keterangan</div>
          <textarea className="input-field" rows={2} value={f.notes}
                    placeholder={f.payment_method === 'talangan_karyawan'
                      ? 'Tulis siapa yang menalangi, mis. ditalangi Pak Yanto'
                      : 'Keperluan belanjanya'}
                    onChange={(e) => set('notes', e.target.value)} />
        </label>
      </div>

      <div className="rounded-xl border border-gray-200 dark:border-gray-700">
        <div className="flex items-center justify-between border-b border-gray-200 px-4 py-3 dark:border-gray-700">
          <div className="text-sm font-medium text-gray-900 dark:text-white">Barang yang dibeli</div>
          <button type="button" onClick={tambah} className="text-sm text-blue-600 hover:underline dark:text-blue-400">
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
                  <div className="mb-1 text-gray-500 dark:text-gray-400">Pilih dari daftar barang (opsional)</div>
                  <SearchableSelect
                    options={cari.map((x) => ({ id: `${x.kind}-${x.id}`, name: `${x.code} - ${x.name} (${x.uom})` }))}
                    value={b.barang ? `${b.barang.kind}-${b.barang.id}` : null}
                    onChange={(v) => {
                      const found = cari.find((x) => `${x.kind}-${x.id}` === v) || null
                      ubah(b.kunci, { barang: found, item_name: found ? found.name : b.item_name,
                                      uom: found ? found.uom : b.uom,
                                      ...(found ? {} : { location_id: '' }) })
                    }}
                    placeholder="Ketik kode atau nama barang" />
                </label>
                <label className="text-sm">
                  <div className="mb-1 text-gray-500 dark:text-gray-400">Nama barang di nota *</div>
                  <input className="input-field" value={b.item_name} required
                         placeholder="ketik bebas, mis. Kabel roll 10 meter"
                         onChange={(e) => ubah(b.kunci, { item_name: e.target.value })} />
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
                  <input className="input-field" value={b.uom}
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
              <div className="mt-3 grid gap-3 md:grid-cols-2">
                {b.barang ? (
                  <label className="text-sm">
                    <div className="mb-1 text-gray-500 dark:text-gray-400">Masukkan ke gudang (kosong = jadi biaya)</div>
                    <select className="input-field" value={b.location_id}
                            onChange={(e) => ubah(b.kunci, { location_id: e.target.value, account_id: '' })}>
                      <option value="">Tidak masuk stok</option>
                      {opsi.gudang.map((g: any) => <option key={g.id} value={g.id}>{g.label}</option>)}
                    </select>
                  </label>
                ) : (
                  <div className="self-end text-xs text-gray-400">
                    Barang ketik bebas tidak bisa masuk stok — pilih dari daftar kalau mau menambah stok.
                  </div>
                )}
                {!b.location_id && (
                  <label className="text-sm">
                    <div className="mb-1 text-gray-500 dark:text-gray-400">Akun beban *</div>
                    <SearchableSelect
                      options={opsi.akun_beban.map((a: Akun) => ({ id: a.id, name: `${a.code} - ${a.name}` }))}
                      value={b.account_id ? Number(b.account_id) : null}
                      onChange={(v) => ubah(b.kunci, { account_id: String(v || '') })}
                      placeholder="Pilih akun biaya" />
                  </label>
                )}
              </div>
              <label className="mt-3 block text-sm">
                <div className="mb-1 text-gray-500 dark:text-gray-400">Keterangan baris</div>
                <input className="input-field" value={b.notes}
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

      <div className="flex justify-end gap-2">
        <button type="button" className="btn-secondary"
                onClick={() => navigate('/app/purchasing/bon-pembelian')}>Batal</button>
        <button type="submit" className="btn-primary disabled:opacity-50" disabled={simpan || total <= 0}>
          {simpan ? 'Menyimpan…' : 'Simpan bon'}
        </button>
      </div>
    </form>
  )
}
