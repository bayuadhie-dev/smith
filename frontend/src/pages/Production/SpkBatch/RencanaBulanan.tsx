import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import axiosInstance from '../../../utils/axiosConfig'
import { KpiStrip, PageHeader } from '../../../components/ui/PageKit'
import NumberInput from '../../../components/ui/NumberInput'
import { AccessibleModal, confirmDialog, showError, showSuccess } from '../../../components/ui'
import { usePermissions } from '../../../contexts/PermissionContext'
import { useUrlFilter } from '../../../hooks/useUrlState'
import { ISI, Isi, Kosong, Kotak, TD, TH, angka, hariIni, n, pesan, tgl, useAmbil } from './kit'

const API = '/api/rencana-bulanan'

interface Sumber { id: number; sales_order_id: number | null; asal: string; pelanggan: string | null; butuh: string | null; quantity: number }
export interface BarisRencana {
  id: number; product_id: number; kode: string; nama: string; uom: string; mulai: string; selesai: string; catatan: string | null
  jumlah: number; jumlah_spk: number; sisa: number; hasil: number; punya_bom: boolean; sumber: Sumber[]
  spk: { id: number; nomor: string; quantity: number; status: string }[]
}
interface Bisa { product_id: number; kode: string; nama: string; uom: string; punya_bom: boolean; direncanakan: number; sisa: number }
interface BisaSo extends Bisa { sales_order_id: number; nomor: string; pelanggan: string | null; butuh: string | null; pesanan: number; satuan_so: string }
interface BisaForecast extends Bisa { forecast: number; so_bulan_ini: number }
interface Asal { so: BisaSo[]; forecast: BisaForecast[]; belum_dicentang: string[] }

export const namaBulan = (b: string) => new Date(`${b}-01T00:00:00`).toLocaleDateString('id-ID', { month: 'long', year: 'numeric' })
const TanpaBom = () => <div className="text-xs text-red-600 dark:text-red-400">Belum punya BOM aktif</div>

function DialogAmbil({ bulan, onTutup, onSelesai }: { bulan: string; onTutup: () => void; onSelesai: () => void }) {
  const { data, memuat } = useAmbil<Asal>(`${API}/sumber`, { bulan })
  const [qty, setQty] = useState<Record<string, string | number>>({})
  const [cari, setCari] = useState('')
  const [simpan, setSimpan] = useState(false)
  const kunci = (so: number | null, produk: number) => `${so ?? 'f'}-${produk}`
  const pilih = (k: string, sisa: number) => setQty((l) => { const b = { ...l }; if (k in b) delete b[k]; else b[k] = sisa; return b })
  const cocok = (...t: (string | null)[]) => !cari.trim() || t.some((x) => x?.toLowerCase().includes(cari.trim().toLowerCase()))
  const semua = [...(data?.so || []).map((r) => ({ so: r.sales_order_id as number | null, r: r as Bisa })), ...(data?.forecast || []).map((r) => ({ so: null, r: r as Bisa }))]
  const dipilih = semua.filter((x) => kunci(x.so, x.r.product_id) in qty)
  const lebih = dipilih.some((x) => n(qty[kunci(x.so, x.r.product_id)]) > x.r.sisa || n(qty[kunci(x.so, x.r.product_id)]) <= 0)

  const isiQty = (so: number | null, r: Bisa) => {
    const k = kunci(so, r.product_id)
    return k in qty ? <>
      <NumberInput aria-label={`Jumlah ${r.nama}`} className={`${ISI} ml-auto block !w-32 text-right`} min={0} decimals={2} value={qty[k]} onChange={(e) => setQty((l) => ({ ...l, [k]: e.target.value }))} />
      {n(qty[k]) > r.sisa && <div className="mt-1 text-right text-xs text-red-600 dark:text-red-400">Paling banyak {angka(r.sisa)}</div>}
    </> : <span className="text-gray-400">-</span>
  }
  const centang = (so: number | null, r: Bisa) => <input type="checkbox" aria-label={`Pilih ${r.nama}`} checked={kunci(so, r.product_id) in qty} onChange={() => pilih(kunci(so, r.product_id), r.sisa)} />

  return (
    <AccessibleModal isOpen onClose={onTutup} size="full" title={`Tambah ke rencana ${namaBulan(bulan)}`} footer={
      <div className="flex items-center justify-end gap-2">
        <button type="button" className="btn-secondary" onClick={onTutup}>Kembali</button>
        <button type="button" className="btn-primary disabled:opacity-50" disabled={!dipilih.length || lebih || simpan} onClick={async () => {
          setSimpan(true)
          try {
            await axiosInstance.post(API, { bulan, ambil: dipilih.map((x) => ({ sales_order_id: x.so, product_id: x.r.product_id, quantity: n(qty[kunci(x.so, x.r.product_id)]) })) })
            showSuccess(`${dipilih.length} barang masuk rencana`)
            onSelesai()
          } catch (e) { showError(pesan(e, 'Rencana gagal disimpan')) } finally { setSimpan(false) }
        }}>{simpan ? 'Menyimpan...' : `Masukkan ${dipilih.length} barang`}</button>
      </div>}>
      <div className="space-y-4">
        <input type="search" aria-label="Cari barang" className={`${ISI} max-w-sm`} placeholder="Cari SO, pelanggan, atau barang" value={cari} onChange={(e) => setCari(e.target.value)} />
        <Kotak judul="Dari sales order">
          <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
            <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH} /><th className={TH}>Sales order</th><th className={TH}>Barang</th><th className={TH}>Dibutuhkan</th><th className={`${TH} text-right`}>Pesanan</th><th className={`${TH} text-right`}>Belum direncanakan</th><th className={`${TH} text-right`}>Masuk rencana</th></tr></thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {memuat && <Kosong kolom={7}>Memuat...</Kosong>}
              {data?.so.length === 0 && <Kosong kolom={7}>Tidak ada sales order produksi yang tersisa</Kosong>}
              {data?.so.filter((r) => cocok(r.nomor, r.pelanggan, r.nama, r.kode)).map((r) => (
                <tr key={kunci(r.sales_order_id, r.product_id)}>
                  <td className={TD}>{centang(r.sales_order_id, r)}</td>
                  <td className={`${TD} whitespace-nowrap`}>{r.nomor}<div className="text-xs text-gray-500">{r.pelanggan}</div></td>
                  <td className={`${TD} min-w-[220px]`}>{r.nama}{!r.punya_bom && <TanpaBom />}</td>
                  <td className={`${TD} whitespace-nowrap`}>{tgl(r.butuh)}</td>
                  <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(r.pesanan)} {r.uom}</td>
                  <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(r.sisa)} {r.uom}</td>
                  <td className={TD}>{isiQty(r.sales_order_id, r)}</td>
                </tr>))}
            </tbody></table></div>
          {!!data?.belum_dicentang.length && <p className="border-t border-gray-100 px-4 py-3 text-xs text-gray-500 dark:border-gray-700 dark:text-gray-400">Belum dicentang "Untuk produksi" oleh Sales, jadi tidak muncul di sini: {data.belum_dicentang.join(', ')}</p>}
        </Kotak>
        <Kotak judul={`Dari forecast ${namaBulan(bulan)}`}>
          <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
            <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH} /><th className={TH}>Barang</th><th className={`${TH} text-right`}>Forecast</th><th className={`${TH} text-right`}>Sudah jadi SO</th><th className={`${TH} text-right`}>Belum direncanakan</th><th className={`${TH} text-right`}>Masuk rencana</th></tr></thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {data?.forecast.length === 0 && <Kosong kolom={6}>Tidak ada forecast disetujui yang tersisa di bulan ini</Kosong>}
              {data?.forecast.filter((r) => cocok(r.nama, r.kode)).map((r) => (
                <tr key={kunci(null, r.product_id)}>
                  <td className={TD}>{centang(null, r)}</td>
                  <td className={`${TD} min-w-[220px]`}>{r.nama}{!r.punya_bom && <TanpaBom />}</td>
                  <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(r.forecast)} {r.uom}</td>
                  <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(r.so_bulan_ini)}</td>
                  <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(r.sisa)} {r.uom}</td>
                  <td className={TD}>{isiQty(null, r)}</td>
                </tr>))}
            </tbody></table></div>
        </Kotak>
      </div>
    </AccessibleModal>
  )
}

function DialogUbah({ b, onTutup, onSelesai }: { b: BarisRencana; onTutup: () => void; onSelesai: () => void }) {
  const [f, setF] = useState({ mulai: b.mulai, selesai: b.selesai, catatan: b.catatan || '' })
  const [qty, setQty] = useState<Record<number, string | number>>(Object.fromEntries(b.sumber.map((s) => [s.id, s.quantity])))
  const [simpan, setSimpan] = useState(false)
  const total = b.sumber.reduce((t, s) => t + n(qty[s.id]), 0)
  return (
    <AccessibleModal isOpen onClose={onTutup} size="lg" title={b.nama} footer={
      <div className="flex justify-end gap-2">
        <button type="button" className="btn-secondary" onClick={onTutup}>Kembali</button>
        <button type="button" className="btn-primary disabled:opacity-50" disabled={simpan || !f.mulai || !f.selesai} onClick={async () => {
          setSimpan(true)
          try {
            const berubah = b.sumber.filter((s) => n(qty[s.id]) !== s.quantity).map((s) => ({ id: s.id, quantity: n(qty[s.id]) }))
            await axiosInstance.put(`${API}/${b.id}`, { ...f, sumber: berubah })
            showSuccess('Rencana tersimpan')
            onSelesai()
          } catch (e) { showError(pesan(e, 'Rencana gagal disimpan')) } finally { setSimpan(false) }
        }}>Simpan</button>
      </div>}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Isi label="Tanggal rencana"><input type="date" className={ISI} value={f.mulai} onChange={(e) => setF({ ...f, mulai: e.target.value })} /></Isi>
        <Isi label="Tanggal selesai"><input type="date" className={ISI} value={f.selesai} min={f.mulai} onChange={(e) => setF({ ...f, selesai: e.target.value })} /></Isi>
      </div>
      <table className="my-4 min-w-full divide-y divide-gray-200 dark:divide-gray-700">
        <thead><tr><th className={TH}>Asal</th><th className={`${TH} text-right`}>Jumlah ({b.uom})</th></tr></thead>
        <tbody className="divide-y divide-gray-100 dark:divide-gray-700">{b.sumber.map((s) => (
          <tr key={s.id}><td className={TD}>{s.asal}{s.pelanggan && <div className="text-xs text-gray-500">{s.pelanggan}</div>}</td>
            <td className={TD}><NumberInput aria-label={`Jumlah ${s.asal}`} className={`${ISI} ml-auto block !w-36 text-right`} min={0} decimals={2} value={qty[s.id]} onChange={(e) => setQty((l) => ({ ...l, [s.id]: e.target.value }))} /></td></tr>))}
        </tbody>
        <tfoot><tr><td className={`${TD} font-semibold`}>Total</td><td className={`${TD} text-right font-semibold tabular-nums`}>{angka(total)}</td></tr></tfoot>
      </table>
      <p className="mb-4 text-xs text-gray-500 dark:text-gray-400">Isi 0 untuk mengeluarkan satu asal dari rencana.{b.jumlah_spk > 0 && ` Tidak bisa kurang dari ${angka(b.jumlah_spk)} ${b.uom} yang sudah masuk SPK.`}</p>
      <Isi label="Catatan"><textarea rows={2} className={ISI} value={f.catatan} onChange={(e) => setF({ ...f, catatan: e.target.value })} /></Isi>
    </AccessibleModal>
  )
}

export default function RencanaBulanan() {
  const [bulan, setBulan] = useUrlFilter<string>('bulan', hariIni().slice(0, 7))
  const { data, memuat, muat } = useAmbil<{ baris: BarisRencana[] }>(API, { bulan })
  const { hasPermission } = usePermissions()
  const boleh = hasPermission('work_orders.release')
  const [ambil, setAmbil] = useState(false)
  const [ubah, setUbah] = useState<BarisRencana | null>(null)
  const [cari, setCari] = useState('')
  const baris = useMemo(() => data?.baris || [], [data])
  const tampil = baris.filter((b) => [b.nama, b.kode, ...b.sumber.map((s) => s.asal)].some((t) => t.toLowerCase().includes(cari.trim().toLowerCase())))
  const telat = (b: BarisRencana) => b.selesai < hariIni() && b.hasil < b.jumlah
  const selesai = () => { setAmbil(false); setUbah(null); muat() }
  const hapus = async (b: BarisRencana) => {
    if (!(await confirmDialog(`Keluarkan ${b.nama} dari rencana ${namaBulan(bulan)}? Jumlahnya bisa diambil lagi dari SO atau forecast.`, { confirmText: 'Keluarkan', cancelText: 'Kembali' }))) return
    try { await axiosInstance.delete(`${API}/${b.id}`); showSuccess('Baris dikeluarkan dari rencana'); muat() } catch (e) { showError(pesan(e, 'Baris gagal dikeluarkan')) }
  }
  const tautan = 'font-medium text-primary-700 hover:underline dark:text-primary-400'

  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="PRODUKSI · RENCANA BULANAN" title={`Rencana produksi ${namaBulan(bulan)}`} subtitle="Satu baris per barang. Jumlahnya diambil dari sales order dan forecast."
        actions={<>
          <input type="month" aria-label="Bulan" className={`${ISI} !w-44`} value={bulan} onChange={(e) => e.target.value && setBulan(e.target.value)} />
          {boleh && <button type="button" className="btn-primary" onClick={() => setAmbil(true)}>Tambah barang</button>}
        </>} />
      <KpiStrip items={[
        { label: 'Barang direncanakan', value: baris.length, hint: namaBulan(bulan) },
        { label: 'Belum dibuatkan SPK', value: baris.filter((b) => b.sisa > 0).length, hint: 'Masih ada sisa jumlah', tone: baris.some((b) => b.sisa > 0) ? 'warn' : null },
        { label: 'Belum punya BOM', value: baris.filter((b) => !b.punya_bom).length, hint: 'SPK belum bisa terbit', tone: baris.some((b) => !b.punya_bom) ? 'bad' : null },
        { label: 'Lewat tanggal selesai', value: baris.filter(telat).length, hint: 'Hasil belum mencapai rencana', tone: baris.some(telat) ? 'bad' : null },
      ]} />
      <Kotak judul={`${tampil.length} barang`} aksi={<input type="search" aria-label="Cari rencana" className={`${ISI} !w-64`} placeholder="Cari barang atau nomor SO" value={cari} onChange={(e) => setCari(e.target.value)} />}>
        <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH}>Barang</th><th className={TH}>Asal</th><th className={TH}>Tanggal rencana</th><th className={TH}>Tanggal selesai</th><th className={`${TH} text-right`}>Jumlah</th><th className={TH}>SPK</th><th className={`${TH} text-right`}>Belum SPK</th><th className={`${TH} text-right`}>Hasil</th>{boleh && <th className={TH}>Tindakan</th>}</tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {memuat && !data && <Kosong kolom={9}>Memuat...</Kosong>}
            {data && !tampil.length && <Kosong kolom={9}>{baris.length ? 'Tidak ada barang yang cocok' : `Rencana ${namaBulan(bulan)} masih kosong.${boleh ? ' Pilih Tambah barang untuk mengambil dari sales order atau forecast.' : ''}`}</Kosong>}
            {tampil.map((b) => (
              <tr key={b.id} className="align-top hover:bg-gray-50 dark:hover:bg-gray-700/40">
                <td className={`${TD} min-w-[220px] font-medium`}>{b.nama}<div className="text-xs font-normal text-gray-500">{b.kode}</div>{!b.punya_bom && <TanpaBom />}{b.catatan && <div className="mt-1 text-xs font-normal text-gray-500">{b.catatan}</div>}</td>
                <td className={`${TD} whitespace-nowrap`}>{b.sumber.map((s) => <div key={s.id}>{s.asal} <span className="text-xs text-gray-500">{angka(s.quantity)}</span></div>)}</td>
                <td className={`${TD} whitespace-nowrap`}>{tgl(b.mulai)}</td>
                <td className={`${TD} whitespace-nowrap ${telat(b) ? 'text-red-600 dark:text-red-400' : ''}`}>{tgl(b.selesai)}</td>
                <td className={`${TD} whitespace-nowrap text-right font-medium tabular-nums`}>{angka(b.jumlah)} {b.uom}</td>
                <td className={`${TD} whitespace-nowrap`}>{b.spk.length ? b.spk.map((s) => <div key={s.id}><Link className={tautan} to={`/app/production/spk/${s.id}`}>{s.nomor}</Link></div>) : <span className="text-gray-400">Belum ada</span>}</td>
                <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(b.sisa)}</td>
                <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(b.hasil)}</td>
                {boleh && <td className={TD}><div className="flex flex-wrap gap-x-3 gap-y-1 whitespace-nowrap">
                  {b.sisa > 0 && b.punya_bom && <Link className={tautan} to={`/app/production/spk/baru?rencana=${b.id}`}>Buat SPK</Link>}
                  <button type="button" className={tautan} onClick={() => setUbah(b)}>Ubah</button>
                  {!b.spk.length && <button type="button" className="text-red-600 hover:underline dark:text-red-400" onClick={() => hapus(b)}>Keluarkan</button>}
                </div></td>}
              </tr>))}
          </tbody></table></div>
      </Kotak>
      {ambil && <DialogAmbil bulan={bulan} onTutup={() => setAmbil(false)} onSelesai={selesai} />}
      {ubah && <DialogUbah b={ubah} onTutup={() => setUbah(null)} onSelesai={selesai} />}
    </div>
  )
}
