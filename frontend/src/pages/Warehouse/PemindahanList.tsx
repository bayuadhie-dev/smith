/**
 * Pemindahan Barang - satu daftar berisi dokumen Kirim DAN Terima.
 *
 * Mengikuti layar Accurate (tangkapan layar Falmaco, 2026-12-10): kolomnya
 * Nomor # | Tanggal | Tipe Proses | Gudang Tujuan/Dari | Gudang | Keterangan |
 * Status Pengiriman, dan sepasang dokumen terbaca bersebelahan karena nomornya
 * berpasangan (IT-26/12/007 lalu IT-26/12/007-1).
 *
 * Sebelumnya layar ini dipisah dua tab, jadi "sudah dikirim, sudah diterima
 * belum?" harus dijawab dengan berpindah tab dan mencocokkan sendiri.
 */
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import axiosInstance from '../../utils/axiosConfig'
import { PageHeader } from '../../components/ui/PageKit'
import { showError } from '../../components/ui'
import { useListTools, type ListColumn } from '../../hooks/useListTools'
import { ListToolbar, SortTh } from '../../components/ui/ListTools'
import { Skeleton } from '../../components/ui/Skeleton'
import { useUrlFilter } from '../../hooks/useUrlState'
import { TRANSFER_STATUS } from './transferStatus'

interface Row {
  kind: 'kirim' | 'terima'
  id: number; transfer_id: number; number: string; date: string | null
  tipe_proses: string; gudang: string | null; lawan: string | null
  keterangan: string; status: string; status_pengiriman: string; href: string
}
interface Gudang { id: number; name: string }

const COLUMNS: ListColumn<Row>[] = [
  { key: 'number', label: 'Nomor #', value: (r) => r.number },
  { key: 'date', label: 'Tanggal', value: (r) => r.date, type: 'date' },
  { key: 'tipe_proses', label: 'Tipe Proses', value: (r) => r.tipe_proses },
  { key: 'lawan', label: 'Gudang Tujuan/Dari', value: (r) => r.lawan },
  { key: 'gudang', label: 'Gudang', value: (r) => r.gudang },
  { key: 'keterangan', label: 'Keterangan', value: (r) => r.keterangan },
  { key: 'status_pengiriman', label: 'Status Pengiriman', value: (r) => r.status_pengiriman },
]

// Warnanya dari kosakata yang sama dengan halaman detail - supaya satu keadaan
// tidak pernah terbaca dua nama di dua layar bersebelahan.
const WARNA: Record<string, string> = Object.fromEntries(
  Object.values(TRANSFER_STATUS).map((v) => [v.label, v.cls]))

export default function PemindahanList() {
  const [rows, setRows] = useState<Row[]>([])
  const [gudang, setGudang] = useState<Gudang[]>([])
  const [tipe, setTipe] = useUrlFilter<string>('tipe', '')
  const [status, setStatus] = useUrlFilter<string>('status', '')
  const [zona, setZona] = useUrlFilter<string>('gudang', '')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    axiosInstance.get('/api/warehouse/zones')
      .then((r) => setGudang(r.data?.zones || []))
      .catch(() => undefined)
  }, [])

  useEffect(() => {
    let alive = true
    setLoading(true)
    const t = setTimeout(() => {
      axiosInstance.get('/api/stock-transfers/pemindahan', {
        params: { tipe: tipe || undefined, status: status || undefined, zone_id: zona || undefined },
      })
        .then((r) => alive && setRows(r.data.rows || []))
        .catch(() => showError('Daftar pemindahan gagal dimuat'))
        .finally(() => alive && setLoading(false))
    }, 250)
    return () => { alive = false; clearTimeout(t) }
  }, [tipe, status, zona])

  const tools = useListTools<Row>(rows, COLUMNS, {
    filename: 'Pemindahan_Barang', initialSort: { key: 'date', dir: 'desc' },
  })
  const th = 'px-4 py-2.5 text-left text-xs font-medium text-gray-500 dark:text-gray-400'
  const chip = 'rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white'
  const fmt = (d: string | null) => (d ? new Date(d).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' }) : '-')
  const menunggu = useMemo(() => rows.filter((r) => r.status_pengiriman === 'Menunggu diterima').length, [rows])

  return (
    <div className="space-y-4 p-6">
      <PageHeader
        eyebrow="GUDANG · PEMINDAHAN"
        title="Pemindahan Barang"
        subtitle="Kirim Barang dan Terima Barang dalam satu daftar — nomor terimanya adalah nomor kirimnya ditambah -1"
        actions={<>
          <Link to="/app/warehouse/transfers/receive/new"
                className="rounded-md border border-blue-600 px-4 py-2 text-sm font-medium text-blue-700 hover:bg-blue-50 dark:border-blue-500 dark:text-blue-300 dark:hover:bg-blue-900/20">
            Terima Barang
          </Link>
          <Link to="/app/warehouse/transfers/new" className="btn-primary">Kirim Barang</Link>
        </>}
      />

      {menunggu > 0 && (
        <div className="rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-900 dark:border-blue-900 dark:bg-blue-900/20 dark:text-blue-100">
          {menunggu} kiriman sudah keluar dari gudang asal dan belum diterima di tujuan — selama itu
          barangnya tidak terhitung di stok gudang mana pun.
        </div>
      )}

      <ListToolbar tools={tools} placeholder="Cari nomor, gudang, atau keterangan" extra={
        <>
          <select value={tipe} onChange={(e) => setTipe(e.target.value)} className={chip}>
            <option value="">Tipe Proses: Semua</option>
            <option value="kirim">Kirim Barang</option>
            <option value="terima">Terima Barang</option>
          </select>
          <select value={status} onChange={(e) => setStatus(e.target.value)} className={chip}>
            <option value="">Status Pengiriman: Semua</option>
            <option value="draft">Belum dikirim</option>
            <option value="shipped">Menunggu diterima</option>
            <option value="partial">Diterima Sebagian</option>
            <option value="received">Diterima Seluruhnya</option>
            <option value="returned">Dikembalikan ke asal</option>
            <option value="cancelled">Dibatalkan</option>
          </select>
          <select value={zona} onChange={(e) => setZona(e.target.value)} className={chip}>
            <option value="">Gudang: Semua</option>
            {gudang.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
          </select>
        </>
      } />

      <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white dark:border-gray-700 dark:bg-gray-800">
        <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr>
            <SortTh tools={tools} col="number" className={th}>Nomor #</SortTh>
            <SortTh tools={tools} col="date" className={th}>Tanggal</SortTh>
            <SortTh tools={tools} col="tipe_proses" className={th}>Tipe Proses</SortTh>
            <SortTh tools={tools} col="lawan" className={th}>Gudang Tujuan/Dari</SortTh>
            <SortTh tools={tools} col="gudang" className={th}>Gudang</SortTh>
            <SortTh tools={tools} col="keterangan" className={th}>Keterangan</SortTh>
            <SortTh tools={tools} col="status_pengiriman" className={th}>Status Pengiriman</SortTh>
            <th className={th}></th>
          </tr></thead>
          <tbody key={tools.rowsKey} className="ui-rows divide-y divide-gray-100 dark:divide-gray-700">
            {loading && rows.length === 0 && Array.from({ length: 6 }).map((_, i) => (
              <tr key={`sk${i}`}><td colSpan={8} className="px-4 py-3"><Skeleton className="h-4 w-full" /></td></tr>
            ))}
            {!loading && tools.rows.length === 0 && (
              <tr><td colSpan={8} className="px-4 py-10 text-center text-sm text-gray-500 dark:text-gray-400">
                {tools.total > 0 ? 'Tidak ada yang cocok.' : 'Belum ada pemindahan barang.'}
              </td></tr>
            )}
            {tools.rows.map((r) => (
              <tr key={`${r.kind}${r.id}`} className="hover:bg-gray-50 dark:hover:bg-gray-700/40">
                <td className="whitespace-nowrap px-4 py-2.5 text-sm font-medium">
                  <Link to={r.href} className={r.kind === 'terima'
                    ? 'pl-4 text-gray-700 hover:underline dark:text-gray-300'
                    : 'text-emerald-700 hover:underline dark:text-emerald-400'}>{r.number}</Link>
                </td>
                <td className="whitespace-nowrap px-4 py-2.5 text-sm text-gray-600 dark:text-gray-300">{fmt(r.date)}</td>
                <td className="whitespace-nowrap px-4 py-2.5 text-sm text-gray-700 dark:text-gray-200">{r.tipe_proses}</td>
                <td className="px-4 py-2.5 text-sm text-gray-700 dark:text-gray-200">{r.lawan || '-'}</td>
                <td className="px-4 py-2.5 text-sm text-gray-700 dark:text-gray-200">{r.gudang || '-'}</td>
                <td className="px-4 py-2.5 text-sm text-gray-600 dark:text-gray-300">{r.keterangan || '-'}</td>
                <td className="px-4 py-2.5">
                  {r.status_pengiriman === '-' ? (
                    <span className="text-gray-400">-</span>
                  ) : (
                    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${WARNA[r.status_pengiriman] || ''}`}>
                      {r.status_pengiriman}
                    </span>
                  )}
                </td>
                <td className="px-4 py-2.5">
                  {(r.status === 'shipped' || r.status === 'partial') && r.kind === 'kirim' && (
                    <Link to={`/app/warehouse/transfers/receive/new?kirim=${r.transfer_id}`}
                          className="rounded-md bg-emerald-700 px-3 py-1 text-xs font-medium text-white hover:bg-emerald-800">
                      Ambil
                    </Link>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
