import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import axiosInstance from '../../../utils/axiosConfig'
import { PageHeader } from '../../../components/ui/PageKit'
import { confirmDialog, showError, showSuccess } from '../../../components/ui'
import { usePermissions } from '../../../contexts/PermissionContext'
import { useUrlFilter } from '../../../hooks/useUrlState'
import { ISI, Isi, Kosong, Kotak, TD, TH, angka, hariIni, persen, pesan, tgl } from '../SpkBatch/kit'
import { halamanCetak, lembarLaporan } from './cetak'
import { API, HALAMAN, KELOMPOK, OUTPUT, troublePerBagian, type Laporan } from './kit'

const KANAN = `${TD} whitespace-nowrap text-right tabular-nums`

export default function LaporanHarian() {
  const [dari, setDari] = useUrlFilter<string>('dari', hariIni())
  const [sampai, setSampai] = useUrlFilter<string>('sampai', hariIni())
  const [data, setData] = useState<{ batas_waste: number; laporan: Laporan[] } | null>(null)
  const [gagal, setGagal] = useState('')
  const { hasPermission } = usePermissions()
  const bolehIsi = hasPermission('work_orders.complete') || hasPermission('work_orders.edit')

  const muat = useCallback(async () => {
    setGagal('')
    try {
      setData((await axiosInstance.get(API, { params: { dari, sampai } })).data)
    } catch (e) { setData(null); setGagal(pesan(e, 'Laporan gagal dimuat')) }
  }, [dari, sampai])
  useEffect(() => { muat() }, [muat])

  const rows = data?.laporan || []
  const batas = data?.batas_waste ?? 2
  const banyakHari = dari !== sampai
  const trouble = rows.flatMap((r) => r.trouble.map((t) => ({ r, t }))).sort((a, b) => (b.t.menit || 0) - (a.t.menit || 0))

  const unduh = async () => {
    try {
      const r = await axiosInstance.get(`${API}/excel`, { params: { dari, sampai }, responseType: 'blob', timeout: 60000 })
      const u = URL.createObjectURL(r.data)
      const a = document.createElement('a')
      a.href = u; a.download = `Laporan_Harian_Produksi_${dari}${banyakHari ? `_${sampai}` : ''}.xlsx`; a.click()
      setTimeout(() => URL.revokeObjectURL(u), 1000)
    } catch { showError('Excel gagal diunduh') }
  }
  const cetak = async () => {
    const w = window.open('', '_blank')
    if (!w) { showError('Jendela cetak diblokir browser. Izinkan pop-up untuk halaman ini.'); return }
    w.document.write('<p style="font-family:Arial;padding:24px">Menyiapkan laporan...</p>')
    const pt = await axiosInstance.get('/api/settings/company/public').then((r) => r.data?.company?.name || r.data?.name || '').catch(() => '')
    w.document.open()
    w.document.write(halamanCetak(lembarLaporan(rows, dari, sampai, batas, pt)))
    w.document.close(); w.focus(); w.print()
  }
  const hapus = async (r: Laporan) => {
    if (!await confirmDialog(`Hapus laporan ${r.mesin} shift ${r.shift} tanggal ${tgl(r.tanggal)} untuk ${r.produk}? Laporan yang dihapus tidak bisa dikembalikan.`, { title: 'Hapus laporan', confirmText: 'Hapus laporan' })) return
    try { await axiosInstance.delete(`${API}/${r.id}`); showSuccess('Laporan dihapus'); muat() } catch (e) { showError(pesan(e, 'Laporan gagal dihapus')) }
  }

  return (
    <div className="space-y-4 p-4 sm:p-6">
      <PageHeader eyebrow="PRODUKSI · LAPORAN" title="Laporan Harian Produksi" subtitle="Hasil, waste, dan trouble per mesin. Tidak mengubah stok maupun jurnal."
        actions={<><button type="button" className="btn-secondary disabled:opacity-50" disabled={!rows.length} onClick={unduh}>Excel</button>
          <button type="button" className="btn-secondary disabled:opacity-50" disabled={!rows.length} onClick={cetak}>Cetak PDF</button>
          {bolehIsi && <Link className="btn-primary" to={`${HALAMAN}/isi`}>Isi laporan</Link>}</>} />
      <div className="fn-card grid grid-cols-2 gap-4 p-4 lg:grid-cols-4">
        <Isi label="Dari tanggal"><input type="date" className={ISI} value={dari} onChange={(e) => { const v = e.target.value; if (!v) return; setDari(v); if (sampai < v) setSampai(v) }} /></Isi>
        <Isi label="Sampai tanggal"><input type="date" className={ISI} value={sampai} onChange={(e) => { const v = e.target.value; if (!v) return; setSampai(v); if (dari > v) setDari(v) }} /></Isi>
      </div>
      {gagal && <p role="alert" className="rounded-md bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-900/30 dark:text-red-300">{gagal}</p>}

      <Kotak judul="Hasil dan waste per mesin">
        <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr>
            {banyakHari && <th className={TH}>Tanggal</th>}<th className={TH}>Mesin</th><th className={TH}>Shift</th><th className={TH}>Produk</th>
            {OUTPUT.map((o) => <th key={o.kode} className={`${TH} text-right`}>{o.label}</th>)}
            {KELOMPOK.map((k) => <th key={k.kode} className={`${TH} text-right`}>Waste {k.label.toLowerCase()}</th>)}
            <th className={`${TH} text-right`}>Trouble</th>{bolehIsi && <th className={TH}><span className="sr-only">Aksi</span></th>}</tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {!data && !gagal && <Kosong kolom={13}>Memuat...</Kosong>}
            {data && !rows.length && <Kosong kolom={13}>Belum ada laporan pada tanggal ini</Kosong>}
            {rows.map((r) => (
              <tr key={r.id} className="hover:bg-gray-50 dark:hover:bg-gray-700/40">
                {banyakHari && <td className={`${TD} whitespace-nowrap`}>{tgl(r.tanggal)}</td>}
                <td className={`${TD} whitespace-nowrap font-medium`}>{r.mesin}</td><td className={TD}>{r.shift}</td>
                <td className={`${TD} min-w-[180px]`}>{r.produk}<div className="text-xs text-gray-500 dark:text-gray-400">{[r.nomor_spk, r.operator && `Operator ${r.operator}`, r.mtc && `MTC ${r.mtc}`].filter(Boolean).join(' · ')}</div></td>
                {OUTPUT.map((o) => <td key={o.kode} className={KANAN}>{angka(r[o.kode], 2)}</td>)}
                {KELOMPOK.map((k) => {
                  const b = r.bahan[k.kode]
                  return <td key={k.kode} className={KANAN}>
                    {b.persen !== null ? <span className={b.persen > batas ? 'font-semibold text-red-600 dark:text-red-400' : ''}>{persen(b.persen)}</span>
                      : <span className="text-xs text-gray-500 dark:text-gray-400">{b.kebutuhan === null ? 'Tanpa acuan BOM' : '-'}</span>}
                    {b.konsumsi !== null && <div className="text-xs text-gray-500 dark:text-gray-400">{angka(b.konsumsi, 2)} {b.satuan}</div>}
                  </td>
                })}
                <td className={KANAN}>{angka(r.trouble_menit)} mnt</td>
                {bolehIsi && <td className={`${TD} whitespace-nowrap`}><Link className="mr-3 font-medium text-primary-700 hover:underline dark:text-primary-400" to={`${HALAMAN}/${r.id}/ubah`}>Ubah</Link>
                  <button type="button" className="text-red-600 hover:underline dark:text-red-400" onClick={() => hapus(r)}>Hapus</button></td>}
              </tr>))}
          </tbody>
        </table></div>
        <p className="border-t border-gray-200/70 px-4 py-3 text-xs text-gray-500 dark:border-gray-700/70 dark:text-gray-400">Waste = konsumsi dikurangi kebutuhan menurut BOM untuk Grade A. Merah = di atas {angka(batas)}%. Packaging hanya kemasan utama.</p>
      </Kotak>

      {rows.length > 0 && <div className="grid gap-4 xl:grid-cols-3">
        <div className="xl:col-span-2"><Kotak judul="Trouble">
          <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
            <thead className="bg-gray-50 dark:bg-gray-900"><tr>{banyakHari && <th className={TH}>Tanggal</th>}<th className={TH}>Mesin</th><th className={TH}>Waktu</th><th className={`${TH} text-right`}>Menit</th><th className={TH}>Issue</th><th className={TH}>PIC (bagian)</th></tr></thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {!trouble.length && <Kosong kolom={6}>Tidak ada trouble</Kosong>}
              {trouble.map(({ r, t }, i) => <tr key={i}>{banyakHari && <td className={`${TD} whitespace-nowrap`}>{tgl(r.tanggal)}</td>}<td className={`${TD} whitespace-nowrap`}>{r.mesin}</td><td className={`${TD} whitespace-nowrap`}>{t.awal} - {t.akhir}</td><td className={KANAN}>{angka(t.menit)}</td><td className={TD}>{t.issue}</td><td className={TD}>{t.bagian}</td></tr>)}
            </tbody></table></div>
        </Kotak></div>
        <Kotak judul="Trouble per bagian"><div className="p-4">
          {!trouble.length && <p className="text-sm text-gray-500 dark:text-gray-400">Tidak ada trouble</p>}
          {troublePerBagian(rows).map(([b, m]) => <div key={b} className="flex justify-between py-1.5 text-sm"><span className="text-gray-600 dark:text-gray-300">{b}</span><b className="tabular-nums text-gray-900 dark:text-white">{angka(m)} menit</b></div>)}
        </div></Kotak>
      </div>}
    </div>
  )
}
