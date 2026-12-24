import { useEffect, useState } from 'react'
import { reloadList, toPickerProduct, useItemsChanged } from '../../utils/itemsChanged';
import { useNavigate, useParams } from 'react-router-dom'
import { ArrowLeftIcon, PlusIcon, TrashIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import LoadingSpinner from '../../components/Common/LoadingSpinner'
import SearchableSelect from '../../components/SearchableSelect'
import NumberInput from '../../components/ui/NumberInput'
import { showError, showSuccess } from '../../components/ui'
import { useUomOptions } from '../../hooks/useUomOptions'
import { catatanAwal, gantiTermin } from '../../utils/penawaran'

/** Penawaran harga satuan, mengikuti surat Word yang dipakai Sales: barang,
 *  komposisi, harga. Tanpa qty - itu baru ditanya saat dijadikan SO. */

interface Pelanggan { id: number; code: string; company_name: string; contact_person?: string; payment_terms?: string }
interface Barang { id: number; code: string; name: string }
interface Baris { kunci: number; product_id: number | null; description: string; composition: string; uom: string; unit_price: string }

let urut = 0
const barisBaru = (): Baris => ({ kunci: ++urut, product_id: null, description: '', composition: '', uom: 'PACK', unit_price: '' })
const hariIni = () => new Date().toLocaleDateString('en-CA')
const LABEL = 'mb-1 block text-sm font-medium text-gray-700 dark:text-gray-200'

export default function QuotationForm() {
  const navigate = useNavigate()
  const { id } = useParams()
  const [memuat, setMemuat] = useState(true)
  const [gagal, setGagal] = useState(false)
  const [menyimpan, setMenyimpan] = useState(false)
  const [pelanggan, setPelanggan] = useState<Pelanggan[]>([])
  const [barang, setBarang] = useState<Barang[]>([])
  const [komposisi, setKomposisi] = useState<Record<string, string>>({})
  const [kepala, setKepala] = useState({
    customer_id: null as number | null, quote_date: hariIni(), attention: '', notes: catatanAwal(),
    signer_name: '', signer_title: '', approver_name: '', approver_title: '',
  })
  const [baris, setBaris] = useState<Baris[]>([barisBaru()])
  const satuan = useUomOptions()
  const isi = (k: keyof typeof kepala, v: any) => setKepala((s) => ({ ...s, [k]: v }))
  const ubah = (kunci: number, v: Partial<Baris>) => setBaris((s) => s.map((b) => (b.kunci === kunci ? { ...b, ...v } : b)))

  // Items added while this form is open can be picked right away.
  useItemsChanged(() => reloadList('/api/products-new/?per_page=1000', (d) => setBarang((d.products || []).map(toPickerProduct))));

  useEffect(() => {
    let batal = false
    Promise.all([
      axiosInstance.get('/api/sales/customers?per_page=1000'),
      axiosInstance.get('/api/products-new/?per_page=1000'),
      axiosInstance.get('/api/sales/quotations/isian-awal'),
      id ? axiosInstance.get(`/api/sales/quotations/${id}`) : null,
    ]).then(([c, p, awal, lama]) => {
      if (batal) return
      setPelanggan(c.data.customers || [])
      setBarang((p.data.products || []).map((x: any) => ({ id: x.id, code: x.kode_produk || x.code, name: x.nama_produk || x.name })))
      setKomposisi(awal.data.komposisi || {})
      const q = lama?.data.quotation
      if (q) {
        setKepala({
          customer_id: q.customer_id, quote_date: q.quote_date, attention: q.attention || '', notes: q.notes || '',
          signer_name: q.signer_name || '', signer_title: q.signer_title || '',
          approver_name: q.approver_name || '', approver_title: q.approver_title || '',
        })
        setBaris(q.items.map((i: any) => ({
          kunci: ++urut, product_id: i.product_id, description: i.description || '', composition: i.composition || '',
          uom: i.uom, unit_price: String(i.unit_price),
        })))
      } else if (awal.data.penanda_tangan) {
        setKepala((s) => ({ ...s, ...awal.data.penanda_tangan }))
      }
    }).catch(() => { if (!batal) setGagal(true) })
      .finally(() => { if (!batal) setMemuat(false) })
    return () => { batal = true }
  }, [id])

  const pilihPelanggan = (v: number | string | null) => {
    const c = pelanggan.find((x) => x.id === Number(v))
    const sebelum = pelanggan.find((x) => x.id === kepala.customer_id)
    setKepala((s) => ({
      ...s, customer_id: c?.id ?? null,
      // Isian yang sudah diketik sendiri tidak ditimpa.
      attention: !s.attention || s.attention === (sebelum?.contact_person || '') ? c?.contact_person || '' : s.attention,
      notes: gantiTermin(s.notes, c?.payment_terms),
    }))
  }

  const pilihBarang = (b: Baris, v: number | string | null) => {
    const p = barang.find((x) => x.id === Number(v))
    const sebelum = barang.find((x) => x.id === b.product_id)
    const komposisiLama = b.product_id ? komposisi[b.product_id] || '' : ''
    ubah(b.kunci, {
      product_id: p?.id ?? null,
      description: p && (!b.description || b.description === sebelum?.name) ? p.name : b.description,
      composition: !b.composition || b.composition === komposisiLama ? (p && komposisi[p.id]) || '' : b.composition,
    })
  }

  const simpan = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!kepala.customer_id) { showError('Pelanggan wajib dipilih'); return }
    setMenyimpan(true)
    try {
      const kirim = { ...kepala, items: baris.map(({ kunci: _k, ...b }) => ({ ...b, unit_price: b.unit_price || 0 })) }
      if (id) {
        await axiosInstance.put(`/api/sales/quotations/${id}`, kirim)
        showSuccess('Penawaran tersimpan')
      } else {
        const r = await axiosInstance.post('/api/sales/quotations', kirim)
        showSuccess(`Penawaran ${r.data.quote_number} tersimpan`)
      }
      navigate('/app/sales/quotations')
    } catch (err: any) {
      showError(err.response?.data?.error || 'Penawaran gagal disimpan')
    } finally {
      setMenyimpan(false)
    }
  }

  if (memuat) return <LoadingSpinner />
  if (gagal) return <div className="p-6"><div className="card p-8 text-center text-sm text-red-600 dark:text-red-400">Data penawaran gagal dimuat. Muat ulang halaman ini.</div></div>

  const teks = (k: 'attention' | 'signer_name' | 'signer_title' | 'approver_name' | 'approver_title', label: string, contoh = '') => (
    <div>
      <label htmlFor={k} className={LABEL}>{label}</label>
      <input id={k} value={kepala[k]} onChange={(e) => isi(k, e.target.value)} maxLength={150} className="input" placeholder={contoh} />
    </div>
  )

  return (
    <div className="space-y-6 p-6">
      <div className="flex items-center gap-4">
        <button type="button" onClick={() => navigate('/app/sales/quotations')} aria-label="Kembali" className="rounded-lg p-2 hover:bg-gray-100 dark:hover:bg-gray-700">
          <ArrowLeftIcon className="h-5 w-5" />
        </button>
        <div>
          <div className="fn-label mb-1.5">PENJUALAN · PENAWARAN</div>
          <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-gray-900 dark:text-white">{id ? 'Ubah Penawaran' : 'Penawaran Baru'}</h1>
          <p className="mt-1 text-sm text-gray-600 dark:text-gray-300">Harga per satuan terkecil. Jumlah pesanan diisi nanti saat penawaran dijadikan SO.</p>
        </div>
      </div>

      <form onSubmit={simpan} className="space-y-6">
        <div className="card grid grid-cols-1 gap-4 p-6 md:grid-cols-3">
          <div>
            <span className={LABEL}>Pelanggan *</span>
            <SearchableSelect options={pelanggan.map((c) => ({ id: c.id, name: `${c.company_name} (${c.code})` }))}
              value={kepala.customer_id} onChange={pilihPelanggan} placeholder="Pilih pelanggan" className="w-full" />
          </div>
          {teks('attention', 'Attn (ditujukan kepada)', 'Ibu / Bapak ...')}
          <div>
            <label htmlFor="quote_date" className={LABEL}>Tanggal *</label>
            <input id="quote_date" type="date" required value={kepala.quote_date} onChange={(e) => isi('quote_date', e.target.value)} className="input" />
          </div>
        </div>

        <div className="card space-y-4 p-6">
          <h2 className="text-lg font-semibold text-gray-900 dark:text-white">Barang dan harga</h2>
          {baris.map((b, n) => (
            <div key={b.kunci} className="space-y-3 rounded-lg border border-gray-200 p-4 dark:border-gray-700">
              <div className="flex items-center justify-between">
                <span className="text-sm font-medium text-gray-900 dark:text-white">Barang {n + 1}</span>
                {baris.length > 1 && (
                  <button type="button" onClick={() => setBaris((s) => s.filter((x) => x.kunci !== b.kunci))} aria-label={`Hapus barang ${n + 1}`} className="text-red-600 dark:text-red-400">
                    <TrashIcon className="h-4 w-4" />
                  </button>
                )}
              </div>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div>
                  <span className={LABEL}>Barang di ERP</span>
                  <SearchableSelect options={barang} value={b.product_id} onChange={(v) => pilihBarang(b, v)} placeholder="Kosongkan kalau barangnya belum ada di ERP" className="w-full" />
                </div>
                <div>
                  <label htmlFor={`nama-${b.kunci}`} className={LABEL}>Nama di penawaran *</label>
                  <input id={`nama-${b.kunci}`} value={b.description} onChange={(e) => ubah(b.kunci, { description: e.target.value })} className="input" placeholder="Nama barang yang dibaca pelanggan" />
                </div>
                <div>
                  <label htmlFor={`komposisi-${b.kunci}`} className={LABEL}>Komposisi</label>
                  <textarea id={`komposisi-${b.kunci}`} rows={3} value={b.composition} onChange={(e) => ubah(b.kunci, { composition: e.target.value })} className="input" placeholder={'18x13 cm, 40 GSM\n20% Viscose\n80% Polyester'} />
                </div>
                <div className="grid grid-cols-2 gap-4 self-start">
                  <div>
                    <label htmlFor={`harga-${b.kunci}`} className={LABEL}>Harga satuan *</label>
                    <NumberInput id={`harga-${b.kunci}`} currency min="0" value={b.unit_price} onChange={(e) => ubah(b.kunci, { unit_price: e.target.value })} className="input" />
                  </div>
                  <div>
                    <label htmlFor={`satuan-${b.kunci}`} className={LABEL}>Per</label>
                    <select id={`satuan-${b.kunci}`} value={b.uom} onChange={(e) => ubah(b.kunci, { uom: e.target.value })} className="input">
                      {[...new Set([b.uom, 'PACK', 'BANDED', ...satuan])].map((u) => <option key={u} value={u}>{u}</option>)}
                    </select>
                  </div>
                </div>
              </div>
            </div>
          ))}
          <button type="button" onClick={() => setBaris((s) => [...s, barisBaru()])} className="btn-secondary">
            <PlusIcon className="mr-1.5 h-4 w-4" /> Tambah barang
          </button>
        </div>

        <div className="card p-6">
          <label htmlFor="notes" className={LABEL}>Note</label>
          <textarea id="notes" rows={6} value={kepala.notes} onChange={(e) => isi('notes', e.target.value)} className="input" />
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">Satu baris jadi satu poin. Baris yang diakhiri titik dua (:) jadi judul. Masa berlaku harga juga bisa ditulis di sini.</p>
        </div>

        <div className="card p-6">
          <h2 className="mb-1 text-lg font-semibold text-gray-900 dark:text-white">Tanda tangan</h2>
          <p className="mb-4 text-xs text-gray-500 dark:text-gray-400">Terisi dari penawaran terakhir dan bisa diganti.</p>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {teks('signer_name', 'Best Regards: nama')}
            {teks('approver_name', 'Mengetahui: nama')}
            {teks('signer_title', 'Best Regards: jabatan')}
            {teks('approver_title', 'Mengetahui: jabatan')}
          </div>
        </div>

        <div className="flex justify-end gap-3">
          <button type="button" onClick={() => navigate('/app/sales/quotations')} className="btn-secondary" disabled={menyimpan}>Batal</button>
          <button type="submit" className="btn-primary disabled:opacity-50" disabled={menyimpan}>{menyimpan ? 'Menyimpan...' : 'Simpan penawaran'}</button>
        </div>
      </form>
    </div>
  )
}
