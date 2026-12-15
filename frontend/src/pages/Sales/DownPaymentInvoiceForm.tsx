import React, { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import toast from 'react-hot-toast'
import axiosInstance from '../../utils/axiosConfig'
import SearchableSelect from '../../components/SearchableSelect'
import NumberInput from '../../components/ui/NumberInput'
import { MATA_UANG, uang } from '../../utils/uangMuka'

const hariIni = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

interface DasarSO {
  order_number: string
  customer_id: number
  customer_name: string | null
  dpp: number
  tax_rate: number
  down_payment_issued: number
  payment_terms: string | null
}

/** Invoice uang muka (DP) pelanggan. Nilainya diisi sebagai DPP; PPN ditambahkan
 *  di atasnya karena faktur pajaknya terbit saat DP (Finance, 2026-12-15). */
export default function DownPaymentInvoiceForm() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const [customers, setCustomers] = useState<any[]>([])
  const [orders, setOrders] = useState<any[]>([])
  const [customerId, setCustomerId] = useState<number | string | null>(null)
  const [soId, setSoId] = useState<number | string | null>(params.get('sales_order_id') ? Number(params.get('sales_order_id')) : null)
  const [dasar, setDasar] = useState<DasarSO | null>(null)
  const [cara, setCara] = useState<'persen' | 'nilai'>(params.get('sales_order_id') ? 'persen' : 'nilai')
  const [persen, setPersen] = useState('30')
  const [nilai, setNilai] = useState('')
  const [tarif, setTarif] = useState('11')
  const [mataUang, setMataUang] = useState('IDR')
  const [kurs, setKurs] = useState('')
  const [tanggal, setTanggal] = useState(hariIni())
  const [jatuhTempo, setJatuhTempo] = useState('')
  const [uraian, setUraian] = useState('')
  const [catatan, setCatatan] = useState('')
  const [menyimpan, setMenyimpan] = useState(false)

  useEffect(() => {
    axiosInstance.get('/api/sales/customers?per_page=1000').then((r) => setCustomers(r.data?.customers || [])).catch(() => {})
  }, [])

  useEffect(() => {
    const q = customerId ? `&customer_id=${customerId}` : ''
    axiosInstance.get(`/api/sales/orders?per_page=300${q}`)
      .then((r) => setOrders((r.data?.orders || []).filter((o: any) => !['draft', 'cancelled'].includes(String(o.status || '').toLowerCase()))))
      .catch(() => setOrders([]))
  }, [customerId])

  useEffect(() => {
    if (!soId) { setDasar(null); setCara('nilai'); return }
    axiosInstance.get(`/api/finance/down-payment-invoices/basis?sales_order_id=${soId}`).then((r) => {
      const d: DasarSO = r.data.sales_order
      setDasar(d)
      setCustomerId(d.customer_id)
      setTarif(String(d.tax_rate))
      setCara('persen')
    }).catch((e) => toast.error(e?.response?.data?.error || 'Gagal memuat Sales Order'))
  }, [soId])

  useEffect(() => {
    if (mataUang === 'IDR') { setKurs(''); return }
    axiosInstance.get(`/api/finance/down-payment-invoices/basis?currency=${mataUang}`)
      .then((r) => setKurs(r.data?.exchange_rate ? String(r.data.exchange_rate) : ''))
      .catch(() => setKurs(''))
  }, [mataUang])

  const hitung = useMemo(() => {
    const k = mataUang === 'IDR' ? 1 : Number(kurs) || 0
    const dpp = cara === 'persen'
      ? (dasar && k ? (dasar.dpp * (Number(persen) || 0)) / 100 / k : 0)
      : Number(nilai) || 0
    const ppn = dpp * (Number(tarif) || 0) / 100
    const lebih = !!dasar && !!k && dasar.down_payment_issued + dpp * k > dasar.dpp + Math.max(1, 0.01 * k)
    return { dpp, ppn, total: dpp + ppn, lebih }
  }, [cara, dasar, persen, nilai, tarif, mataUang, kurs])

  const simpan = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!customerId) { toast.error('Pilih pelanggan'); return }
    if (hitung.dpp <= 0) { toast.error('Isi nilai DP'); return }
    if (mataUang !== 'IDR' && !(Number(kurs) > 0)) { toast.error(`Isi kurs ${mataUang}`); return }
    setMenyimpan(true)
    try {
      const r = await axiosInstance.post('/api/finance/down-payment-invoices', {
        customer_id: Number(customerId),
        sales_order_id: soId ? Number(soId) : undefined,
        ...(cara === 'persen' ? { percent: Number(persen) } : { amount: Number(nilai) }),
        tax_rate: Number(tarif) || 0,
        currency: mataUang,
        exchange_rate: mataUang === 'IDR' ? undefined : Number(kurs),
        invoice_date: tanggal,
        due_date: jatuhTempo || undefined,
        description: uraian.trim() || undefined,
        notes: catatan.trim() || undefined,
      })
      toast.success(r.data?.message || 'Invoice DP terbit')
      navigate(`/app/sales/invoices/${r.data.invoice_id}`)
    } catch (err: any) {
      toast.error(err?.response?.data?.error || 'Gagal membuat invoice DP')
    } finally { setMenyimpan(false) }
  }

  return (
    <div className="space-y-6 p-6">
      <div>
        <div className="fn-label mb-1.5">PENJUALAN · UANG MUKA</div>
        <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-gray-900 dark:text-white">Invoice DP Baru</h1>
        <p className="text-gray-600 dark:text-gray-300">Tagihan uang muka ke pelanggan. Setelah terbit, uang mukanya bisa dipilih saat membuat faktur penjualan.</p>
      </div>

      <form onSubmit={simpan} className="space-y-6">
        <div className="card grid grid-cols-1 gap-4 p-6 md:grid-cols-2">
          <div>
            <label className="mb-2 block text-sm font-medium">Pelanggan *</label>
            <SearchableSelect options={customers.map((c) => ({ id: c.id, code: c.code, name: c.company_name }))} value={customerId}
              onChange={(v) => { setCustomerId(v); setSoId(null) }} placeholder="Pilih pelanggan" required />
          </div>
          <div>
            <label className="mb-2 block text-sm font-medium">Sales Order (opsional)</label>
            <SearchableSelect options={orders.map((o: any) => ({ id: o.id, code: o.order_number, name: o.customer_name || '' }))} value={soId}
              onChange={(v) => setSoId(v as any)} placeholder="Tanpa Sales Order" />
          </div>
          {dasar && (
            <p className="rounded-md bg-gray-50 p-3 text-sm text-gray-700 dark:bg-gray-900 dark:text-gray-300 md:col-span-2">
              Nilai {dasar.order_number} sebelum PPN: <strong>{uang(dasar.dpp)}</strong>
              {dasar.down_payment_issued > 0 && <>. DP yang sudah terbit: <strong>{uang(dasar.down_payment_issued)}</strong></>}
              {dasar.payment_terms && <>. Syarat pembayaran: {dasar.payment_terms}</>}
            </p>
          )}
          <div>
            <label className="mb-2 block text-sm font-medium">Tanggal Invoice *</label>
            <input type="date" className="input-field" value={tanggal} onChange={(e) => setTanggal(e.target.value)} required />
          </div>
          <div>
            <label className="mb-2 block text-sm font-medium">Jatuh Tempo</label>
            <input type="date" className="input-field" value={jatuhTempo} onChange={(e) => setJatuhTempo(e.target.value)} />
          </div>
          <div>
            <label className="mb-2 block text-sm font-medium">Mata Uang</label>
            <select className="input-field" value={mataUang} onChange={(e) => setMataUang(e.target.value)}>
              {MATA_UANG.map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">Menentukan akun uang muka yang dipakai di jurnal.</p>
          </div>
          {mataUang !== 'IDR' && (
            <div>
              <label className="mb-2 block text-sm font-medium">Kurs 1 {mataUang} ke Rupiah *</label>
              <NumberInput className="input-field text-right" value={kurs} onChange={(e: any) => setKurs(e.target.value)} />
            </div>
          )}
        </div>

        <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
          <div className="card space-y-4 p-6">
            {soId && (
              <div className="flex gap-4 text-sm">
                <label className="inline-flex items-center gap-2"><input type="radio" checked={cara === 'persen'} onChange={() => setCara('persen')} /> Persen dari SO</label>
                <label className="inline-flex items-center gap-2"><input type="radio" checked={cara === 'nilai'} onChange={() => setCara('nilai')} /> Nilai</label>
              </div>
            )}
            {cara === 'persen' ? (
              <div>
                <label className="mb-2 block text-sm font-medium">DP (%) *</label>
                <NumberInput className="input-field text-right" value={persen} onChange={(e: any) => setPersen(e.target.value)} />
              </div>
            ) : (
              <div>
                <label className="mb-2 block text-sm font-medium">Nilai DP sebelum PPN ({mataUang}) *</label>
                <NumberInput className="input-field text-right" value={nilai} onChange={(e: any) => setNilai(e.target.value)} />
              </div>
            )}
            <div>
              <label className="mb-2 block text-sm font-medium">Keterangan di invoice</label>
              <input className="input-field" value={uraian} onChange={(e) => setUraian(e.target.value)}
                placeholder={`Uang muka${cara === 'persen' ? ` ${persen || 0}%` : ''}${dasar ? ` - ${dasar.order_number}` : ''}`} />
            </div>
            <div>
              <label className="mb-2 block text-sm font-medium">Catatan</label>
              <textarea className="input-field" rows={3} value={catatan} onChange={(e) => setCatatan(e.target.value)} />
            </div>
          </div>
          <div className="card space-y-2 p-6 text-sm">
            <div className="flex justify-between"><span>DPP</span><span className="tabular-nums">{uang(hitung.dpp, mataUang)}</span></div>
            <div className="flex items-center justify-between">
              <span>PPN (%)</span>
              <span className="flex items-center gap-2 tabular-nums">
                <NumberInput className="input-field w-20 text-right" value={tarif} onChange={(e: any) => setTarif(e.target.value)} /> {uang(hitung.ppn, mataUang)}
              </span>
            </div>
            <div className="flex justify-between border-t pt-2 text-base font-bold"><span>TOTAL DITAGIH</span><span className="tabular-nums">{uang(hitung.total, mataUang)}</span></div>
            {hitung.lebih && (
              <p className="rounded-md bg-red-50 p-2 text-red-700 dark:bg-red-900/20 dark:text-red-300">Total DP melebihi nilai Sales Order.</p>
            )}
            <p className="text-xs text-gray-500 dark:text-gray-400">Jurnal langsung tercatat saat invoice DP terbit.</p>
          </div>
        </div>

        <div className="flex flex-wrap justify-end gap-3">
          <Link to="/app/finance/invoices?scope=sales" className="btn-secondary">Batal</Link>
          <button type="submit" className="btn-primary disabled:opacity-50" disabled={menyimpan || hitung.lebih}>{menyimpan ? 'Menerbitkan...' : 'Terbitkan Invoice DP'}</button>
        </div>
      </form>
    </div>
  )
}
