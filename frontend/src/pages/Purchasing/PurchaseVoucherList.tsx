import React, { useCallback, useEffect, useState } from 'react'
import NumberInput from '../../components/ui/NumberInput'
import { Link } from 'react-router-dom'
import toast from 'react-hot-toast'
import { PlusIcon, ReceiptPercentIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import LoadingSpinner from '../../components/Common/LoadingSpinner'
import SearchableSelect from '../../components/SearchableSelect'
import { confirmDialog } from '../../components/ui/ConfirmDialog'
import { useListTools, type ListColumn } from '../../hooks/useListTools'
import { ListToolbar, SortTh } from '../../components/ui/ListTools'

interface AkunRef { id: number; code: string; name: string }
interface BonRow {
  id: number
  number: string
  voucher_date: string
  source_type: string
  supplier_name: string | null
  source_name: string | null
  expense_kind: string | null
  expense_kind_label: string | null
  settlement_request: string | null
  payment_method: string | null
  bank_account: AkunRef | null
  reference_number: string | null
  notes: string | null
  total_amount: number
  estimated_amount: number
  bukti_kurang: string[]
  status: string
  sudah_dibeli: boolean
  kurang_untuk_diminta: string[]
  journal_number: string | null
  created_by_name: string | null
  reject_reason: string | null
  cancel_reason: string | null
}

const money = (n: number) => `Rp ${Number(n || 0).toLocaleString('id-ID', { maximumFractionDigits: 2 })}`
const tanggal = (s: string) => new Date(s).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' })

const SUMBER: Record<string, string> = {
  supplier: 'Pemasok', online: 'Online / e-commerce', toko: 'Toko / pasar', lainnya: 'Lainnya',
}
const UANG_DARI: Record<string, string> = {
  bayar_sendiri: 'Dibayar sendiri dulu', kas_kecil: 'Dari kas kecil',
  kas_bank: 'Dibayar perusahaan', tagih_pemasok: 'Ditagih pemasok',
}
const BAYAR: Record<string, string> = {
  kas_bank: 'Kas/bank', talangan_karyawan: 'Hutang ke karyawan',
  hutang_pemasok: 'Hutang pemasok', kas_kecil: 'Kas kecil',
}
const STATUS: Record<string, { label: string; kelas: string }> = {
  diminta: { label: 'Minta dibelikan', kelas: 'bg-sky-50 text-sky-700 dark:bg-sky-900/30 dark:text-sky-300' },
  disetujui: { label: 'Disetujui, belum dibelanjakan', kelas: 'bg-indigo-50 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-300' },
  dibelikan: { label: 'Sudah dibeli, menunggu Finance', kelas: 'bg-amber-50 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300' },
  posted: { label: 'Terjurnal', kelas: 'bg-primary-50 text-primary-700 dark:bg-primary-900/30 dark:text-primary-300' },
  ditolak: { label: 'Ditolak', kelas: 'bg-red-50 text-red-700 dark:bg-red-900/30 dark:text-red-300' },
  cancelled: { label: 'Dibatalkan', kelas: 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300' },
}

const beliDi = (r: BonRow) => r.source_name || r.supplier_name || SUMBER[r.source_type] || r.source_type

const COLUMNS: ListColumn<BonRow>[] = [
  { key: 'number', label: 'No. Bon', value: (r) => r.number },
  { key: 'voucher_date', label: 'Tanggal', type: 'date', value: (r) => r.voucher_date },
  { key: 'beli_di', label: 'Beli di', value: (r) => beliDi(r) },
  { key: 'expense_kind_label', label: 'Keperluan', value: (r) => r.expense_kind_label || '' },
  { key: 'settlement_request', label: 'Uangnya dari', value: (r) => UANG_DARI[r.settlement_request || ''] || '' },
  { key: 'total_amount', label: 'Nilai', type: 'number',
    value: (r) => (r.sudah_dibeli ? r.total_amount : r.estimated_amount),
    exportValue: (r) => (r.sudah_dibeli ? r.total_amount : `${r.estimated_amount} (perkiraan)`) },
  { key: 'payment_method', label: 'Dijurnal ke', value: (r) => BAYAR[r.payment_method || ''] || '' },
  { key: 'reference_number', label: 'No. Nota', value: (r) => r.reference_number || '' },
  { key: 'notes', label: 'Keterangan', value: (r) => r.notes || '' },
  { key: 'created_by_name', label: 'Diajukan oleh', value: (r) => r.created_by_name || '' },
  { key: 'journal_number', label: 'No. Jurnal', value: (r) => r.journal_number || '' },
  { key: 'status', label: 'Status', value: (r) => r.status,
    exportValue: (r) => STATUS[r.status]?.label || r.status },
]

export default function PurchaseVoucherList() {
  const [rows, setRows] = useState<BonRow[]>([])
  const [bolehProses, setBolehProses] = useState(false)
  const [loading, setLoading] = useState(true)
  const [open, setOpen] = useState<number | null>(null)
  const [detail, setDetail] = useState<Record<number, any>>({})
  const [opsi, setOpsi] = useState<any>(null)
  const [kerja, setKerja] = useState(false)
  // Keputusan Finance per bon yang sedang dibuka
  const [cara, setCara] = useState('')
  const [akunKas, setAkunKas] = useState('')
  const [fund, setFund] = useState('')
  const [akunHutang, setAkunHutang] = useState('')
  const [alasanTolak, setAlasanTolak] = useState('')
  const [tautanBaru, setTautanBaru] = useState('')
  const [hargaAsli, setHargaAsli] = useState<Record<number, string>>({})
  const [uangDari, setUangDari] = useState('bayar_sendiri')
  const [noNota, setNoNota] = useState('')
  const [perBaris, setPerBaris] = useState<Record<number, { account_id?: string; location_id?: string }>>({})

  const load = useCallback(() => {
    setLoading(true)
    axiosInstance.get('/api/purchase-vouchers')
      .then((r) => { setRows(r.data?.vouchers || []); setBolehProses(!!r.data?.boleh_proses) })
      .catch(() => toast.error('Gagal memuat daftar bon pembelian'))
      .finally(() => setLoading(false))
  }, [])
  useEffect(() => { load() }, [load])
  useEffect(() => {
    if (!bolehProses || opsi) return
    axiosInstance.get('/api/purchase-vouchers/pilihan').then((r) => setOpsi(r.data)).catch(() => undefined)
  }, [bolehProses, opsi])

  const tools = useListTools<BonRow>(rows, COLUMNS, {
    filename: 'Bon_Pembelian_Barang',
    initialSort: { key: 'voucher_date', dir: 'desc' },
    dateColumn: 'voucher_date',
  })

  const lihat = async (row: BonRow) => {
    const id = row.id
    if (open === id) { setOpen(null); return }
    setOpen(id)
    setPerBaris({})
    setAkunKas(''); setFund(''); setAkunHutang(''); setAlasanTolak(''); setTautanBaru('')
    setHargaAsli({}); setNoNota(''); setUangDari(row.settlement_request || 'bayar_sendiri')
    try {
      const r = await axiosInstance.get(`/api/purchase-vouchers/${id}`)
      setDetail((p) => ({ ...p, [id]: r.data }))
      setCara(r.data?.usulan_cara_bayar || r.data?.payment_method || 'kas_bank')
      // Akun usulan dari keperluan belanjanya: layar Finance sudah terisi.
      if (r.data?.usulan_akun_beban) {
        const awal: Record<number, { account_id?: string }> = {}
        for (const it of r.data.items || []) awal[it.id] = { account_id: String(r.data.usulan_akun_beban) }
        setPerBaris(awal)
      }
    } catch {
      toast.error('Gagal memuat rincian bon')
    }
  }

  const setBaris = (id: number, patch: { account_id?: string; location_id?: string }) =>
    setPerBaris((p) => ({ ...p, [id]: { ...p[id], ...patch } }))

  const muatRincian = async (id: number) => {
    const r = await axiosInstance.get(`/api/purchase-vouchers/${id}`)
    setDetail((p) => ({ ...p, [id]: r.data }))
    setRows((p) => p.map((x) => (x.id === id ? { ...x, bukti_kurang: r.data.bukti_kurang } : x)))
  }

  const unggahBukti = async (row: BonRow, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    try {
      await axiosInstance.post(`/api/purchase-vouchers/${row.id}/bukti`, fd,
        { headers: { 'Content-Type': 'multipart/form-data' } })
      await muatRincian(row.id)
      toast.success('Bukti ditambahkan')
    } catch (err: any) {
      toast.error(err.response?.data?.error || 'Gagal mengunggah bukti')
    }
  }

  const tambahTautan = async (row: BonRow) => {
    if (!tautanBaru.trim()) return
    try {
      await axiosInstance.post(`/api/purchase-vouchers/${row.id}/bukti`, { url: tautanBaru.trim() })
      setTautanBaru('')
      await muatRincian(row.id)
      toast.success('Tautan ditambahkan')
    } catch (err: any) {
      toast.error(err.response?.data?.error || 'Gagal menambah tautan')
    }
  }

  /** Buka berkas bukti. Tidak bisa pakai <a href> biasa: endpoint-nya butuh
   *  header Authorization, jadi berkasnya diambil sebagai blob dulu. */
  const bukaBukti = async (row: BonRow, a: any) => {
    try {
      const res = await axiosInstance.get(`/api/purchase-vouchers/${row.id}/bukti/${a.id}`,
        { responseType: 'blob' })
      const url = window.URL.createObjectURL(new Blob([res.data], { type: a.file_type || undefined }))
      const w = window.open(url, '_blank')
      if (!w) {
        // Pop-up diblokir - turunkan jadi unduhan supaya buktinya tetap terbuka.
        const link = document.createElement('a')
        link.href = url
        link.setAttribute('download', a.file_name || 'bukti')
        document.body.appendChild(link)
        link.click()
        link.remove()
      }
      setTimeout(() => window.URL.revokeObjectURL(url), 60000)
    } catch {
      toast.error('Gagal membuka berkas buktinya')
    }
  }

  const hapusBukti = async (row: BonRow, aid: number) => {
    try {
      await axiosInstance.delete(`/api/purchase-vouchers/${row.id}/bukti/${aid}`)
      await muatRincian(row.id)
    } catch (err: any) {
      toast.error(err.response?.data?.error || 'Gagal menghapus bukti')
    }
  }

  const proses = async (row: BonRow) => {
    const d = detail[row.id]
    if (!d) return
    const lines: Record<string, any> = {}
    for (const it of d.items || []) {
      const k = perBaris[it.id] || {}
      lines[String(it.id)] = k.location_id
        ? { location_id: Number(k.location_id) }
        : { account_id: k.account_id ? Number(k.account_id) : undefined }
    }
    setKerja(true)
    try {
      const res = await axiosInstance.post(`/api/purchase-vouchers/${row.id}/proses`, {
        payment_method: cara,
        bank_account_id: akunKas ? Number(akunKas) : undefined,
        petty_cash_fund_id: fund ? Number(fund) : undefined,
        credit_account_id: akunHutang ? Number(akunHutang) : undefined,
        lines,
      })
      toast.success(`Bon ${row.number} diproses, jurnalnya terbentuk`)
      // Bon yang ditalangi karyawan menitipkan penggantiannya ke alur
      // Reimbursement - kabarnya penting, jadi ditampilkan terpisah dan lama.
      if (res.data?.catatan_reimburse) toast(res.data.catatan_reimburse, { duration: 9000 })
      setDetail((p) => { const q = { ...p }; delete q[row.id]; return q })
      setOpen(null)
      load()
    } catch (err: any) {
      toast.error(err.response?.data?.error || 'Gagal memproses bon')
    } finally { setKerja(false) }
  }

  const setujui = async (row: BonRow) => {
    setKerja(true)
    try {
      await axiosInstance.post(`/api/purchase-vouchers/${row.id}/setujui`, {})
      toast.success(`${row.number} disetujui — silakan dibelanjakan`)
      setOpen(null); load()
    } catch (err: any) {
      toast.error(err.response?.data?.error || 'Gagal menyetujui')
    } finally { setKerja(false) }
  }

  const sudahBelanja = async (row: BonRow) => {
    const d = detail[row.id]
    if (!d) return
    const prices: Record<string, number> = {}
    for (const it of d.items || []) prices[String(it.id)] = Number(hargaAsli[it.id]) || 0
    setKerja(true)
    try {
      await axiosInstance.post(`/api/purchase-vouchers/${row.id}/dibelanjakan`, {
        prices, settlement_request: uangDari, reference_number: noNota || undefined,
      })
      toast.success(`${row.number} dicatat sudah dibelanjakan — lampirkan notanya`)
      await muatRincian(row.id)
      load()
    } catch (err: any) {
      toast.error(err.response?.data?.error || 'Gagal mencatat belanja')
    } finally { setKerja(false) }
  }

  const tolak = async (row: BonRow) => {
    if (!alasanTolak.trim()) { toast.error('Tulis alasan penolakannya dulu'); return }
    setKerja(true)
    try {
      await axiosInstance.post(`/api/purchase-vouchers/${row.id}/tolak`, { reason: alasanTolak.trim() })
      toast.success(`Bon ${row.number} ditolak`)
      setAlasanTolak('')
      setOpen(null)
      load()
    } catch (err: any) {
      toast.error(err.response?.data?.error || 'Gagal menolak bon')
    } finally { setKerja(false) }
  }

  const batalkan = async (row: BonRow) => {
    const terjurnal = row.status === 'posted'
    const ok = await confirmDialog(
      terjurnal
        ? `Batalkan bon ${row.number} senilai ${money(row.total_amount)}? Jurnalnya dibalik dan stok ` +
          'yang masuk dari bon ini dikeluarkan kembali.'
        : `Batalkan pengajuan bon ${row.number}? Belum ada jurnal, jadi tidak ada yang perlu dibalik.`,
      { title: 'Batalkan bon pembelian', confirmText: 'Batalkan bon' },
    )
    if (!ok) return
    try {
      await axiosInstance.post(`/api/purchase-vouchers/${row.id}/cancel`, {})
      toast.success(`Bon ${row.number} dibatalkan`)
      setDetail((p) => { const q = { ...p }; delete q[row.id]; return q })
      load()
    } catch (err: any) {
      toast.error(err.response?.data?.error || 'Gagal membatalkan bon')
    }
  }

  if (loading) return <LoadingSpinner />

  // Dua tumpukan berbeda: yang menunggu persetujuan belanja, dan yang sudah
  // dibeli lalu menunggu dijurnalkan.
  const perluSetuju = rows.filter((r) => r.status === 'diminta')
  const menunggu = rows.filter((r) => r.status === 'dibelikan')

  return (
    <div className="space-y-6 p-4 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="fn-label mb-1.5">PEMBELIAN · BON</div>
          <h1 className="flex items-center gap-2 text-xl font-semibold tracking-tight leading-tight text-gray-900 dark:text-white sm:text-[28px]">
            <ReceiptPercentIcon className="h-6 w-6" aria-hidden="true" />
            Bon Pembelian Barang
          </h1>
          <p className="mt-1 text-sm text-gray-600 dark:text-gray-300">
            Belanja di luar jalur PO. Siapa pun boleh mengajukan bon atas belanjanya;
            Finance yang menentukan akun biaya, gudang, dan jurnalnya.
          </p>
        </div>
        <Link to="/app/purchasing/bon-pembelian/new" className="btn-primary shrink-0">
          <PlusIcon className="mr-1.5 h-5 w-5" aria-hidden="true" />
          Ajukan Bon
        </Link>
      </div>

      {bolehProses && perluSetuju.length > 0 && (
        <div className="rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900 dark:border-sky-900 dark:bg-sky-900/20 dark:text-sky-100">
          {perluSetuju.length} permintaan belanja menunggu persetujuan, perkiraan{' '}
          {money(perluSetuju.reduce((a, r) => a + (r.estimated_amount || 0), 0))} — barangnya
          belum dibeli, jadi belum ada notanya. Buka rinciannya untuk menyetujui.
        </div>
      )}
      {bolehProses && menunggu.length > 0 && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-900/20 dark:text-amber-200">
          {menunggu.length} bon sudah dibelanjakan dan menunggu dijurnalkan, total{' '}
          {money(menunggu.reduce((a, r) => a + r.total_amount, 0))}. Buka rinciannya untuk
          menentukan akun dan menjurnalnya.
        </div>
      )}

      <div className="card space-y-4 p-4 sm:p-6">
        <ListToolbar tools={tools} placeholder="Cari nomor, toko, keperluan, keterangan" />
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="bg-gray-50 text-xs uppercase text-gray-500 dark:bg-gray-900 dark:text-gray-400">
              <tr>
                <SortTh tools={tools} col="number" className="px-3 py-2 text-left">No. Bon</SortTh>
                <SortTh tools={tools} col="voucher_date" className="px-3 py-2 text-left">Tanggal</SortTh>
                <SortTh tools={tools} col="beli_di" className="px-3 py-2 text-left">Beli di</SortTh>
                <SortTh tools={tools} col="expense_kind_label" className="px-3 py-2 text-left">Keperluan</SortTh>
                <SortTh tools={tools} col="total_amount" align="right" className="px-3 py-2 text-right">Nilai</SortTh>
                <SortTh tools={tools} col="status" className="px-3 py-2 text-left">Status</SortTh>
                <th className="px-3 py-2 text-right">Aksi</th>
              </tr>
            </thead>
            <tbody key={tools.rowsKey} className="ui-rows divide-y divide-gray-200 dark:divide-gray-700">
              {tools.rows.map((r) => {
                const d = detail[r.id]
                return (
                  <React.Fragment key={r.id}>
                    <tr className={['cancelled', 'ditolak'].includes(r.status) ? 'text-gray-400 dark:text-gray-500' : ''}>
                      <td className="px-3 py-2 font-medium">
                        <button type="button" onClick={() => lihat(r)}
                                className="text-primary-700 hover:underline dark:text-primary-300">
                          {r.number}
                        </button>
                      </td>
                      <td className="px-3 py-2">{tanggal(r.voucher_date)}</td>
                      <td className="px-3 py-2">
                        {beliDi(r)}
                        <div className="text-xs text-gray-500 dark:text-gray-400">{SUMBER[r.source_type] || r.source_type}</div>
                      </td>
                      <td className="px-3 py-2">
                        {r.expense_kind_label || '-'}
                        <div className="text-xs text-gray-500 dark:text-gray-400">
                          {UANG_DARI[r.settlement_request || ''] || ''}
                        </div>
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {r.sudah_dibeli ? money(r.total_amount)
                          : r.estimated_amount > 0 ? (
                            <span title="Barangnya belum dibeli - ini masih perkiraan">
                              {money(r.estimated_amount)}
                              <span className="block text-[10px] font-normal text-gray-400">perkiraan</span>
                            </span>
                          ) : (
                            <span className="text-xs font-normal text-gray-400"
                                  title="Harganya belum diisi - untuk pembelian lewat pemasok memang Finance yang tahu">
                              belum diketahui
                            </span>
                          )}
                      </td>
                      <td className="px-3 py-2">
                        <span className={`rounded-full px-2 py-0.5 text-xs ${STATUS[r.status]?.kelas || ''}`}>
                          {STATUS[r.status]?.label || r.status}
                        </span>
                        {r.status === 'dibelikan' && (r.bukti_kurang || []).length > 0 && (
                          <div className="mt-1 text-[10px] text-red-600 dark:text-red-400">bukti belum lengkap</div>
                        )}
                      </td>
                      <td className="px-3 py-2">
                        <div className="flex flex-wrap justify-end gap-2">
                          <button type="button" onClick={() => lihat(r)}
                                  className="text-xs font-medium text-primary-700 hover:underline dark:text-primary-300">
                            {open === r.id ? 'Tutup' : 'Rincian'}
                            {open !== r.id && (
                              r.status === 'diminta' && bolehProses ? ' · setujui'
                                : ['diminta', 'disetujui'].includes(r.status) ? ' · catat belanja'
                                : bolehProses && r.status === 'dibelikan' ? ' · jurnalkan' : ''
                            )}
                          </button>
                          {r.status !== 'cancelled' && r.status !== 'ditolak' && (
                            <button type="button" onClick={() => batalkan(r)}
                                    className="text-xs font-medium text-red-600 hover:underline dark:text-red-400">
                              Batalkan
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                    {open === r.id && (
                      <tr className="bg-gray-50 dark:bg-gray-900/50">
                        <td colSpan={7} className="px-3 py-3">
                          <p className="mb-2 text-xs text-gray-500 dark:text-gray-400">
                            {r.journal_number ? `Jurnal ${r.journal_number}` : 'Belum dijurnal'}
                            {r.reference_number ? ` · nota ${r.reference_number}` : ''}
                            {r.notes ? ` · ${r.notes}` : ''}
                            {r.created_by_name ? ` · diajukan oleh ${r.created_by_name}` : ''}
                            {r.reject_reason ? ` · alasan tolak: ${r.reject_reason}` : ''}
                            {r.cancel_reason ? ` · alasan batal: ${r.cancel_reason}` : ''}
                          </p>

                          <div className="overflow-x-auto">
                            <table className="min-w-full text-xs">
                              <thead className="text-left uppercase text-gray-500 dark:text-gray-400">
                                <tr>
                                  <th className="px-2 py-1">Barang</th>
                                  <th className="px-2 py-1 text-right">Jumlah</th>
                                  <th className="px-2 py-1 text-right">Harga satuan</th>
                                  <th className="px-2 py-1 text-right">Jumlah harga</th>
                                  <th className="px-2 py-1">
                                    {bolehProses && r.status === 'dibelikan' ? 'Masuk gudang / akun biaya' : 'Masuk stok / akun'}
                                  </th>
                                  <th className="px-2 py-1">Keterangan</th>
                                </tr>
                              </thead>
                              <tbody>
                                {(d?.items || []).map((it: any) => (
                                  <tr key={it.id}>
                                    <td className="px-2 py-1">
                                      {it.item_code ? `${it.item_code} - ` : ''}{it.item_name}
                                      {!it.bisa_masuk_stok && <span className="ml-2 text-[10px] text-gray-400">ketik bebas</span>}
                                    </td>
                                    <td className="px-2 py-1 text-right tabular-nums">
                                      {Number(it.quantity).toLocaleString('id-ID')} {it.uom || ''}
                                    </td>
                                    <td className="px-2 py-1 text-right tabular-nums">{money(it.unit_price)}</td>
                                    <td className="px-2 py-1 text-right tabular-nums">{money(it.total_price)}</td>
                                    <td className="px-2 py-1">
                                      {bolehProses && r.status === 'dibelikan' && opsi ? (
                                        <div className="flex min-w-[260px] flex-col gap-1">
                                          {it.bisa_masuk_stok && (
                                            <select className="input-field py-1 text-xs"
                                                    value={perBaris[it.id]?.location_id || ''}
                                                    onChange={(e) => setBaris(it.id, { location_id: e.target.value })}>
                                              <option value="">Tidak masuk gudang (jadi biaya)</option>
                                              {(opsi.gudang || []).map((g: any) => (
                                                <option key={g.id} value={g.id}>{g.label}</option>
                                              ))}
                                            </select>
                                          )}
                                          {!perBaris[it.id]?.location_id && (
                                            <SearchableSelect
                                              options={(opsi.akun_beban || []).map((a: AkunRef) => ({ id: a.id, name: `${a.code} - ${a.name}` }))}
                                              value={perBaris[it.id]?.account_id ? Number(perBaris[it.id]!.account_id) : null}
                                              onChange={(v) => setBaris(it.id, { account_id: String(v || '') })}
                                              placeholder="Akun biaya" />
                                          )}
                                        </div>
                                      ) : it.masuk_stok
                                        ? <span className="rounded-full bg-primary-50 px-2 py-0.5 text-[10px] text-primary-700 dark:bg-primary-900/30 dark:text-primary-300">masuk stok</span>
                                        : (it.account_label || 'belum ditentukan')}
                                    </td>
                                    <td className="px-2 py-1">{it.notes || '-'}</td>
                                  </tr>
                                ))}
                                {!d && (
                                  <tr><td colSpan={6} className="px-2 py-2 text-gray-500 dark:text-gray-400">Memuat rincian…</td></tr>
                                )}
                              </tbody>
                            </table>
                          </div>

                          {d && (
                            <div className="mt-3 rounded-lg border border-gray-200 bg-white p-3 dark:border-gray-700 dark:bg-gray-800">
                              <div className="mb-2 flex flex-wrap items-center gap-2 text-xs font-medium text-gray-900 dark:text-white">
                                Bukti belanja
                                {(r.bukti_kurang || []).length > 0 && (
                                  <span className="rounded-full bg-red-50 px-2 py-0.5 text-[10px] font-normal text-red-700 dark:bg-red-900/30 dark:text-red-300">
                                    kurang: {(r.bukti_kurang || []).join('; ')}
                                  </span>
                                )}
                              </div>
                              {(d.attachments || []).length === 0 && (
                                <p className="text-xs text-gray-500 dark:text-gray-400">Belum ada bukti dilampirkan.</p>
                              )}
                              <ul className="space-y-1">
                                {(d.attachments || []).map((a: any) => (
                                  <li key={a.id} className="flex flex-wrap items-center gap-2 text-xs">
                                    {a.kind === 'link' ? (
                                      <a href={a.url} target="_blank" rel="noreferrer"
                                         className="text-primary-700 underline dark:text-primary-300">
                                        {a.url}
                                      </a>
                                    ) : (
                                      <button type="button" onClick={() => bukaBukti(r, a)}
                                              className="text-primary-700 underline dark:text-primary-300">
                                        {a.file_name} {a.file_size ? `· ${(a.file_size / 1024).toFixed(0)} KB` : ''}
                                      </button>
                                    )}
                                    <span className="text-gray-400">{a.uploaded_by_name || ''}</span>
                                    {!['posted', 'ditolak', 'cancelled'].includes(r.status) && (
                                      <button type="button" onClick={() => hapusBukti(r, a.id)}
                                              className="text-gray-400 hover:text-red-600">hapus</button>
                                    )}
                                  </li>
                                ))}
                              </ul>
                              {!['posted', 'ditolak', 'cancelled'].includes(r.status) && (
                                <div className="mt-2 grid gap-2 md:grid-cols-2">
                                  <input type="file" accept="image/*,.pdf" className="input-field py-1 text-xs"
                                         onChange={(e) => {
                                           const file = e.target.files?.[0]
                                           if (file) unggahBukti(r, file)
                                           e.target.value = ''
                                         }} />
                                  <div className="flex gap-2">
                                    <input className="input-field py-1 text-xs" value={tautanBaru}
                                           placeholder="https:// tautan pesanan"
                                           onChange={(e) => setTautanBaru(e.target.value)} />
                                    <button type="button" className="btn-secondary py-1 text-xs"
                                            disabled={!tautanBaru.trim()} onClick={() => tambahTautan(r)}>
                                      Tambah
                                    </button>
                                  </div>
                                </div>
                              )}
                            </div>
                          )}

                          {['diminta', 'disetujui'].includes(r.status) && d && (
                            <div className="mt-3 rounded-lg border border-sky-200 bg-sky-50 p-3 dark:border-sky-900 dark:bg-sky-900/20">
                              <div className="mb-2 text-xs font-medium text-sky-900 dark:text-sky-100">
                                {r.status === 'diminta'
                                  ? 'Barangnya belum dibeli — harganya masih perkiraan.'
                                  : 'Sudah disetujui. Begitu dibelanjakan, isi harga sebenarnya di bawah.'}
                                {(r.kurang_untuk_diminta || []).length > 0 && (
                                  <span className="ml-2 rounded-full bg-red-50 px-2 py-0.5 text-[10px] font-normal text-red-700 dark:bg-red-900/30 dark:text-red-300">
                                    kurang: {(r.kurang_untuk_diminta || []).join('; ')}
                                  </span>
                                )}
                              </div>

                              <div className="overflow-x-auto">
                                <table className="min-w-full text-xs">
                                  <thead className="text-left uppercase text-gray-500 dark:text-gray-400">
                                    <tr>
                                      <th className="px-2 py-1">Barang</th>
                                      <th className="px-2 py-1">Deskripsi</th>
                                      <th className="px-2 py-1 text-right">Jumlah</th>
                                      <th className="px-2 py-1 text-right">Perkiraan</th>
                                      <th className="px-2 py-1 text-right">Harga sebenarnya</th>
                                    </tr>
                                  </thead>
                                  <tbody>
                                    {(d.items || []).map((it: any) => (
                                      <tr key={it.id}>
                                        <td className="px-2 py-1">{it.item_name}</td>
                                        <td className="px-2 py-1 text-gray-500 dark:text-gray-400">{it.notes || '-'}</td>
                                        <td className="px-2 py-1 text-right tabular-nums">
                                          {Number(it.quantity).toLocaleString('id-ID')} {it.uom || ''}
                                        </td>
                                        <td className="px-2 py-1 text-right tabular-nums">
                                          {money(it.estimated_unit_price || 0)}
                                        </td>
                                        <td className="px-2 py-1">
                                          <NumberInput className="input-field w-32 py-1 text-right text-xs"
                                                 min="0"
                                                 decimals={2}
                                                 placeholder={String(it.estimated_unit_price || 0)}
                                                 value={hargaAsli[it.id] ?? ''}
                                                 onChange={(e) => setHargaAsli((pp) => ({ ...pp, [it.id]: e.target.value }))} />
                                        </td>
                                      </tr>
                                    ))}
                                  </tbody>
                                </table>
                              </div>

                              <div className="mt-3 grid gap-2 md:grid-cols-3">
                                <label className="text-xs">
                                  <div className="mb-1 text-gray-500 dark:text-gray-400">Uangnya dari mana</div>
                                  <select className="input-field py-1 text-xs" value={uangDari}
                                          onChange={(e) => setUangDari(e.target.value)}>
                                    {Object.entries(UANG_DARI).map(([k, v]) => (
                                      <option key={k} value={k}>{v}</option>
                                    ))}
                                  </select>
                                </label>
                                <label className="text-xs">
                                  <div className="mb-1 text-gray-500 dark:text-gray-400">No. nota / struk</div>
                                  <input className="input-field py-1 text-xs" value={noNota}
                                         onChange={(e) => setNoNota(e.target.value)} />
                                </label>
                              </div>

                              <div className="mt-3 flex flex-wrap justify-end gap-2">
                                {bolehProses && r.status === 'diminta' && (
                                  <button type="button" className="btn-secondary py-1.5 text-xs disabled:opacity-50"
                                          disabled={kerja} onClick={() => setujui(r)}>
                                    Setujui permintaan
                                  </button>
                                )}
                                <button type="button" className="btn-primary py-1.5 text-xs disabled:opacity-50"
                                        disabled={kerja} onClick={() => sudahBelanja(r)}>
                                  {kerja ? 'Menyimpan…' : 'Sudah dibelanjakan'}
                                </button>
                              </div>
                            </div>
                          )}

                          {bolehProses && r.status === 'dibelikan' && d && opsi && (
                            <div className="mt-3 rounded-lg border border-gray-200 bg-white p-3 dark:border-gray-700 dark:bg-gray-800">
                              <div className="mb-2 text-xs font-medium text-gray-900 dark:text-white">
                                Penyelesaian uangnya
                                <span className="ml-2 font-normal text-gray-500 dark:text-gray-400">
                                  pengaju menjawab: {UANG_DARI[r.settlement_request || ''] || '-'}
                                </span>
                                {r.settlement_request === 'bayar_sendiri' && (
                                  <div className="mt-1 font-normal text-amber-700 dark:text-amber-300">
                                    Uangnya sudah keluar dari kantong {r.created_by_name || 'pengaju'}.
                                    Setelah dijurnalkan, penggantiannya ikut alur Reimbursement.
                                  </div>
                                )}
                              </div>
                              <div className="grid gap-3 md:grid-cols-3">
                                <label className="text-xs">
                                  <div className="mb-1 text-gray-500 dark:text-gray-400">Dijurnal sebagai</div>
                                  <select className="input-field py-1 text-xs" value={cara}
                                          onChange={(e) => setCara(e.target.value)}>
                                    {(opsi.cara_bayar || []).map((o: any) => (
                                      <option key={o.key} value={o.key}>{o.label}</option>
                                    ))}
                                  </select>
                                </label>
                                {cara === 'kas_bank' && (
                                  <label className="text-xs">
                                    <div className="mb-1 text-gray-500 dark:text-gray-400">Akun kas/bank</div>
                                    <SearchableSelect
                                      options={(opsi.akun_kas || []).map((a: AkunRef) => ({ id: a.id, name: `${a.code} - ${a.name}` }))}
                                      value={akunKas ? Number(akunKas) : null}
                                      onChange={(v) => setAkunKas(String(v || ''))}
                                      placeholder="Pilih kas/bank" />
                                  </label>
                                )}
                                {cara === 'kas_kecil' && (
                                  <label className="text-xs">
                                    <div className="mb-1 text-gray-500 dark:text-gray-400">Kas kecil</div>
                                    <select className="input-field py-1 text-xs" value={fund}
                                            onChange={(e) => setFund(e.target.value)}>
                                      <option value="">Pilih kas kecil</option>
                                      {(opsi.kas_kecil || []).map((k: any) => (
                                        <option key={k.id} value={k.id}>{k.code} - {k.name}</option>
                                      ))}
                                    </select>
                                  </label>
                                )}
                                {cara === 'talangan_karyawan' && (
                                  <label className="text-xs">
                                    <div className="mb-1 text-gray-500 dark:text-gray-400">
                                      Akun hutang ke karyawan (kosong = akun bawaan)
                                    </div>
                                    <SearchableSelect
                                      options={(opsi.akun_hutang || []).map((a: AkunRef) => ({ id: a.id, name: `${a.code} - ${a.name}` }))}
                                      value={akunHutang ? Number(akunHutang) : null}
                                      onChange={(v) => setAkunHutang(String(v || ''))}
                                      placeholder="Akun bawaan" />
                                  </label>
                                )}
                              </div>
                              <div className="mt-3 flex flex-wrap items-end justify-between gap-3 border-t border-gray-200 pt-3 dark:border-gray-700">
                                <label className="flex-1 text-xs">
                                  <div className="mb-1 text-gray-500 dark:text-gray-400">
                                    Alasan menolak (kalau bonnya ditolak)
                                  </div>
                                  <input className="input-field py-1 text-xs" value={alasanTolak}
                                         placeholder="mis. nota tidak dilampirkan"
                                         onChange={(e) => setAlasanTolak(e.target.value)} />
                                </label>
                                <div className="flex gap-2">
                                  <button type="button" className="btn-secondary py-1.5 text-xs disabled:opacity-50"
                                          disabled={kerja || !alasanTolak.trim()} onClick={() => tolak(r)}>
                                    Tolak bon
                                  </button>
                                  <button type="button" className="btn-primary py-1.5 text-xs disabled:opacity-50"
                                          disabled={kerja || (r.bukti_kurang || []).length > 0}
                                          title={(r.bukti_kurang || []).length > 0
                                            ? `Bukti belum lengkap: ${(r.bukti_kurang || []).join('; ')}`
                                            : undefined}
                                          onClick={() => proses(r)}>
                                    {kerja ? 'Memproses…' : `Jurnalkan ${money(r.total_amount)}`}
                                  </button>
                                </div>
                              </div>
                            </div>
                          )}
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                )
              })}
              {tools.rows.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-3 py-10 text-center text-gray-500 dark:text-gray-400">
                    Belum ada bon pembelian pada periode ini.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
