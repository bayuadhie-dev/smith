import React, { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import toast from 'react-hot-toast'
import axiosInstance from '../../utils/axiosConfig'
import { IsianFakturPajakForm, fakturPajakKosong, kirimFakturPajak } from '../../components/Finance/FakturPajak'
import SearchableSelect from '../../components/SearchableSelect'
import PilihanPpn from '../../components/Sales/PilihanPpn'
import { pecahPpn, type ModePpn } from '../../utils/ppn'
import NumberInput from '../../components/ui/NumberInput'
import { MATA_UANG, uang } from '../../utils/uangMuka'
import { jatuhTempoDari, SYARAT_BAYAR } from '../../utils/syaratBayar'
import LoadingSpinner from '../../components/Common/LoadingSpinner'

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
  /** Nama barang dan nomor PO yang otomatis tercetak di invoice. */
  uraian: string[]
}

/** Invoice uang muka (DP) pelanggan. PPN dihitung sekarang karena faktur pajaknya terbit saat DP (Finance, 2026-12-15). */
export default function DownPaymentInvoiceForm() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const { id: editId } = useParams()
  const [lama, setLama] = useState<any>(null)
  const [customers, setCustomers] = useState<any[]>([])
  const [orders, setOrders] = useState<any[]>([])
  const [customerId, setCustomerId] = useState<number | string | null>(null)
  const [soId, setSoId] = useState<number | string | null>(params.get('sales_order_id') ? Number(params.get('sales_order_id')) : null)
  const [dasar, setDasar] = useState<DasarSO | null>(null)
  const [cara, setCara] = useState<'persen' | 'nilai'>(params.get('sales_order_id') ? 'persen' : 'nilai')
  const [persen, setPersen] = useState('30')
  const [nilai, setNilai] = useState('')
  const [tarif, setTarif] = useState('11')
  const [pilihanPpn, setPilihanPpn] = useState<ModePpn>('exclude')
  // A percentage counts the DPP of the order, so there is no typed price that could contain PPN.
  const modePpn: ModePpn = cara === 'persen' && pilihanPpn === 'include' ? 'exclude' : pilihanPpn
  const [mataUang, setMataUang] = useState('IDR')
  const [kurs, setKurs] = useState('')
  const [tanggal, setTanggal] = useState(hariIni())
  const [syarat, setSyarat] = useState('')
  const [jatuhTempo, setJatuhTempo] = useState('')
  const [uraian, setUraian] = useState('')
  const [catatan, setCatatan] = useState('')
  const [fakturPajak, setFakturPajak] = useState(fakturPajakKosong())
  const [menyimpan, setMenyimpan] = useState(false)

  useEffect(() => {
    axiosInstance.get('/api/sales/customers?per_page=1000').then((r) => setCustomers(r.data?.customers || [])).catch(() => {})
  }, [])

  // Ubah: isi form dari invoice DP yang sudah terbit.
  useEffect(() => {
    if (!editId) return
    axiosInstance.get(`/api/finance/invoices/${editId}`).then((r) => {
      const d = r.data.invoice
      if (!d.is_down_payment) { navigate(`/app/sales/invoices/${editId}`, { replace: true }); return }
      setLama(d)
      setCustomerId(d.customer_id)
      setSoId(d.sales_order_id)
      setCara(d.down_payment_percent ? 'persen' : 'nilai')
      setPersen(String(d.down_payment_percent || ''))
      setNilai(String(d.subtotal))
      setTarif(String(d.subtotal ? Math.round((d.tax_amount / d.subtotal) * 10000) / 100 : 0))
      setPilihanPpn(d.tax_mode === 'none' || !d.tax_amount ? 'none' : 'exclude')
      setMataUang(d.currency)
      setKurs(d.currency === 'IDR' ? '' : String(d.exchange_rate))
      setTanggal((d.invoice_date || '').slice(0, 10))
      setSyarat(SYARAT_BAYAR[d.payment_terms] ? d.payment_terms : '')
      setJatuhTempo((d.due_date || '').slice(0, 10))
      setUraian(d.down_payment_description || '')
      setCatatan(d.notes || '')
      setFakturPajak({ tax_invoice_number: d.tax_invoice_number || '', tax_invoice_date: d.tax_invoice_date || '' })
    }).catch(() => { toast.error('Gagal memuat invoice DP'); navigate('/app/finance/invoices?scope=sales') })
  }, [editId, navigate])

  useEffect(() => {
    const q = customerId ? `&customer_id=${customerId}` : ''
    axiosInstance.get(`/api/sales/orders?per_page=300${q}`)
      .then((r) => setOrders((r.data?.orders || []).filter((o: any) => !['draft', 'cancelled'].includes(String(o.status || '').toLowerCase()))))
      .catch(() => setOrders([]))
  }, [customerId])

  useEffect(() => {
    if (editId && !lama) return
    if (!soId) { setDasar(null); setCara('nilai'); return }
    axiosInstance.get(`/api/finance/down-payment-invoices/basis?sales_order_id=${soId}${editId ? `&kecuali=${editId}` : ''}`).then((r) => {
      const d: DasarSO = r.data.sales_order
      setDasar(d)
      setCustomerId(d.customer_id)
      // SO-nya tidak diganti: pertahankan isian invoice yang sedang diubah.
      if (lama && lama.sales_order_id === Number(soId)) return
      setTarif(String(d.tax_rate || 11))
      setPilihanPpn(d.tax_rate ? 'exclude' : 'none')
      setCara('persen')
      const hari = /net\D{0,2}(\d+)/i.exec(d.payment_terms || '')?.[1]
      if (hari && SYARAT_BAYAR[`net_${hari}`]) pilihSyarat(`net_${hari}`)
    }).catch((e) => toast.error(e?.response?.data?.error || 'Gagal memuat Sales Order'))
  }, [soId, lama])

  useEffect(() => {
    if (mataUang === 'IDR') { setKurs(''); return }
    if (lama && lama.currency === mataUang) { setKurs(String(lama.exchange_rate)); return }
    axiosInstance.get(`/api/finance/down-payment-invoices/basis?currency=${mataUang}`)
      .then((r) => setKurs(r.data?.exchange_rate ? String(r.data.exchange_rate) : ''))
      .catch(() => setKurs(''))
  }, [mataUang, lama])

  // Jatuh tempo mengikuti syarat pembayaran dan tanggal invoice, tapi tetap bisa diubah.
  const pilihSyarat = (s: string) => { setSyarat(s); if (s) setJatuhTempo(jatuhTempoDari(tanggal, s)) }
  const pilihTanggal = (t: string) => { setTanggal(t); if (syarat) setJatuhTempo(jatuhTempoDari(t, syarat)) }

  const hitung = useMemo(() => {
    const k = mataUang === 'IDR' ? 1 : Number(kurs) || 0
    const diisi = cara === 'persen'
      ? (dasar && k ? (dasar.dpp * (Number(persen) || 0)) / 100 / k : 0)
      : Number(nilai) || 0
    const { dpp, ppn } = pecahPpn(diisi, 0, Number(tarif) || 0, modePpn)
    const lebih = !!dasar && !!k && dasar.down_payment_issued + dpp * k > dasar.dpp + Math.max(1, 0.01 * k)
    return { dpp, ppn, total: dpp + ppn, lebih }
  }, [cara, dasar, persen, nilai, tarif, modePpn, mataUang, kurs])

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
        tax_mode: modePpn,
        tax_rate: Number(tarif) || 0,
        currency: mataUang,
        exchange_rate: mataUang === 'IDR' ? undefined : Number(kurs),
        invoice_date: tanggal,
        due_date: jatuhTempo || undefined,
        payment_terms: syarat || undefined,
        replace_invoice_id: editId ? Number(editId) : undefined,
        description: uraian.trim() || undefined,
        notes: catatan.trim() || undefined,
        ...kirimFakturPajak(fakturPajak),
      })
      toast.success(r.data?.message || 'Invoice DP terbit')
      navigate(`/app/sales/invoices/${r.data.invoice_id}`, { replace: Boolean(editId) })
    } catch (err: any) {
      toast.error(err?.response?.data?.error || 'Gagal membuat invoice DP')
    } finally { setMenyimpan(false) }
  }

  if (editId && !lama) return <LoadingSpinner />

  return (
    <div className="space-y-6 p-6">
      <div>
        <div className="fn-label mb-1.5">PENJUALAN · UANG MUKA</div>
        <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-gray-900 dark:text-white">{lama ? `Ubah ${lama.invoice_number}` : 'Invoice DP Baru'}</h1>
        <p className="text-gray-600 dark:text-gray-300">{lama
          ? 'Nomornya tetap sama. Jurnal yang lama diganti dengan jurnal sesuai isian yang baru.'
          : 'Tagihan uang muka ke pelanggan. Setelah terbit, uang mukanya bisa dipilih saat membuat faktur penjualan.'}</p>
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
            <input type="date" className="input-field" value={tanggal} onChange={(e) => pilihTanggal(e.target.value)} required />
          </div>
          <div>
            <label className="mb-2 block text-sm font-medium">Syarat Pembayaran</label>
            <select className="input-field" value={syarat} onChange={(e) => pilihSyarat(e.target.value)}>
              <option value="">- Pilih syarat -</option>
              {Object.entries(SYARAT_BAYAR).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
            </select>
          </div>
          <div>
            <label className="mb-2 block text-sm font-medium">Jatuh Tempo</label>
            <input type="date" className="input-field" value={jatuhTempo} onChange={(e) => setJatuhTempo(e.target.value)} />
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">Terisi otomatis dari syarat pembayaran.</p>
          </div>
          <div>
            <label className="mb-2 block text-sm font-medium">Mata Uang</label>
            <select className="input-field" value={mataUang} onChange={(e) => setMataUang(e.target.value)}>
              {MATA_UANG.map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">Menentukan akun uang muka yang dipakai di jurnal.</p>
          </div>
          <PilihanPpn value={modePpn} onChange={setPilihanPpn} tanpa={cara === 'persen' ? ['include'] : []}
            ket={{ exclude: 'PPN dihitung di atas nilai DP.', include: 'Nilai yang diketik sama dengan total ditagih.' }} />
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
                <label className="mb-2 block text-sm font-medium">Nilai DP {modePpn === 'include' ? 'termasuk PPN ' : modePpn === 'exclude' ? 'sebelum PPN ' : ''}({mataUang}) *</label>
                <NumberInput className="input-field text-right" value={nilai} onChange={(e: any) => setNilai(e.target.value)} />
              </div>
            )}
            <div>
              <span className="mb-2 block text-sm font-medium">Keterangan di invoice</span>
              {!uraian.trim() && (
                <p className="mb-2 whitespace-pre-line rounded-md bg-gray-50 p-3 text-sm text-gray-700 dark:bg-gray-900 dark:text-gray-300">
                  {[`Uang muka${cara === 'persen' && Number(persen) ? ` ${Number(persen)}%` : ''}`, ...(dasar?.uraian || [])].join('\n')}
                </p>
              )}
              <textarea className="input-field" rows={2} value={uraian} onChange={(e) => setUraian(e.target.value)} aria-label="Keterangan pengganti"
                placeholder="Kosongkan kalau keterangan di atas sudah sesuai" />
            </div>
            <IsianFakturPajakForm nilai={fakturPajak} onChange={setFakturPajak} />
            <div>
              <label className="mb-2 block text-sm font-medium">Catatan</label>
              <textarea className="input-field" rows={3} value={catatan} onChange={(e) => setCatatan(e.target.value)} />
            </div>
          </div>
          <div className="card space-y-2 p-6 text-sm">
            <div className="flex justify-between"><span>DPP</span><span className="tabular-nums">{uang(hitung.dpp, mataUang)}</span></div>
            {modePpn !== 'none' && <div className="flex items-center justify-between">
              <span>{modePpn === 'include' ? 'PPN termasuk (%)' : 'PPN (%)'}</span>
              <span className="flex items-center gap-2 tabular-nums">
                <NumberInput className="input-field w-20 text-right" value={tarif} onChange={(e: any) => setTarif(e.target.value)} /> {uang(hitung.ppn, mataUang)}
              </span>
            </div>}
            <div className="flex justify-between border-t pt-2 text-base font-bold"><span>TOTAL DITAGIH</span><span className="tabular-nums">{uang(hitung.total, mataUang)}</span></div>
            {hitung.lebih && (
              <p className="rounded-md bg-red-50 p-2 text-red-700 dark:bg-red-900/20 dark:text-red-300">Total DP melebihi nilai Sales Order.</p>
            )}
            <p className="text-xs text-gray-500 dark:text-gray-400">Jurnal langsung tercatat saat invoice DP terbit.</p>
          </div>
        </div>

        <div className="flex flex-wrap justify-end gap-3">
          <Link to="/app/finance/invoices?scope=sales" className="btn-secondary">Batal</Link>
          <button type="submit" className="btn-primary disabled:opacity-50" disabled={menyimpan || hitung.lebih}>{menyimpan ? 'Menyimpan...' : lama ? 'Simpan Perubahan' : 'Terbitkan Invoice DP'}</button>
        </div>
      </form>
    </div>
  )
}
