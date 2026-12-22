import { useMemo, useState } from 'react'
import axiosInstance from '../../../utils/axiosConfig'
import { KpiStrip, PageHeader } from '../../../components/ui/PageKit'
import SearchableSelect from '../../../components/SearchableSelect'
import { showError } from '../../../components/ui'
import { useUrlFilter } from '../../../hooks/useUrlState'
import { aman, cetakSpk } from './cetakSpk'
import { API, ISI, Isi, Kosong, Kotak, Lencana, TD, TH, angka, hariIni, persen, rupiah, tgl, useAmbil, type BahanTutup, type Spk } from './kit'

interface L extends Spk { capaian: number | null; luar_toleransi: boolean; waste_tertinggi: { nama: string; persen: number; lewat: boolean } | null; output_mesin: number; efisiensi: number | null; downtime_menit: number; bahan: BahanTutup[]; tanggal_tutup: string | null; nilai_fg?: number; nilai_waste?: number }

export default function LaporanKonfirmasi() {
  const [dari, setDari] = useUrlFilter<string>('dari', `${hariIni().slice(0, 7)}-01`)
  const [sampai, setSampai] = useUrlFilter<string>('sampai', hariIni())
  const [status, setStatus] = useUrlFilter<string>('status', '')
  const [produk, setProduk] = useState<number | null>(null)
  const params = { dari, sampai, ...(status ? { status } : {}), ...(produk ? { product_id: produk } : {}) }
  const { data, memuat } = useAmbil<{ batas_waste: number; toleransi: number; spk: L[] }>('/laporan', params)
  const { data: setelan } = useAmbil<{ produk: { product_id: number; kode: string; nama: string }[] }>('/setelan')
  const [buka, setBuka] = useState<number | null>(null)
  const rows = useMemo(() => data?.spk || [], [data])
  const harga = rows.some((r) => r.nilai_waste !== undefined)
  const target = rows.reduce((t, r) => t + r.target, 0), fg = rows.reduce((t, r) => t + r.fg, 0)

  const unduh = async () => {
    try {
      const r = await axiosInstance.get(`${API}/laporan/excel`, { params, responseType: 'blob', timeout: 60000 })
      const u = URL.createObjectURL(r.data)
      const a = document.createElement('a')
      a.href = u; a.download = `Konfirmasi_SPK_${dari}_${sampai}.xlsx`; a.click()
      setTimeout(() => URL.revokeObjectURL(u), 1000)
    } catch { showError('Excel gagal diunduh') }
  }
  const cetak = () => {
    const w = window.open('', '_blank')
    if (!w) { showError('Jendela cetak diblokir browser. Izinkan pop-up untuk halaman ini.'); return }
    const baris = rows.map((r) => `<tr><td>${aman(r.nomor_spk)}</td><td>${aman(r.product_name)}</td><td>${aman(r.batch_number || '-')}</td><td>${tgl(r.tanggal_tutup)}</td><td class="k">${angka(r.target)}</td><td class="k">${angka(r.fg)}</td><td class="k ${r.luar_toleransi ? 'm' : ''}">${persen(r.capaian)}</td><td class="${r.waste_tertinggi?.lewat ? 'm' : ''}">${r.waste_tertinggi ? `${aman(r.waste_tertinggi.nama)} ${persen(r.waste_tertinggi.persen)}` : '-'}</td></tr>`).join('')
    w.document.write(`<!doctype html><html lang="id"><head><meta charset="utf-8"><title>Laporan konfirmasi SPK</title><style>@page{size:A4 landscape;margin:12mm}body{font:11px Arial,sans-serif;color:#111}h1{font-size:16px;margin:0 0 2px}table{width:100%;border-collapse:collapse;margin-top:10px}th,td{border:1px solid #999;padding:4px 6px;text-align:left}th{background:#eee}.k{text-align:right;white-space:nowrap}.m{color:#b91c1c;font-weight:bold}</style></head><body><h1>Laporan konfirmasi SPK</h1>${tgl(dari)} sampai ${tgl(sampai)}<table><tr><th>Nomor SPK</th><th>Produk</th><th>Batch</th><th>Ditutup</th><th>Target</th><th>FG</th><th>Capaian</th><th>Waste tertinggi</th></tr>${baris}</table></body></html>`)
    w.document.close(); w.focus(); w.print()
  }

  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="PRODUKSI · LAPORAN" title="Laporan konfirmasi SPK" subtitle="Hasil dan pemakaian bahan per SPK, menurut tanggal rencana mulai."
        actions={<><button type="button" className="btn-secondary disabled:opacity-50" disabled={!rows.length} onClick={cetak}>Cetak</button><button type="button" className="btn-primary disabled:opacity-50" disabled={!rows.length} onClick={unduh}>Unduh Excel</button></>} />
      <div className="fn-card grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <Isi label="Dari tanggal"><input type="date" className={ISI} value={dari} onChange={(e) => e.target.value && setDari(e.target.value)} /></Isi>
        <Isi label="Sampai tanggal"><input type="date" className={ISI} value={sampai} onChange={(e) => e.target.value && setSampai(e.target.value)} /></Isi>
        <Isi label="Produk"><SearchableSelect options={(setelan?.produk || []).map((p) => ({ id: p.product_id, code: p.kode, name: p.nama }))} value={produk} placeholder="Semua produk" onChange={(v) => setProduk(v ? Number(v) : null)} /></Isi>
        <Isi label="Status"><select className={ISI} value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Semua</option><option value="tutup">Sudah ditutup</option><option value="terbuka">Belum ditutup</option></select></Isi>
      </div>
      <KpiStrip items={[
        { label: 'SPK', value: rows.length, hint: `${rows.filter((r) => r.status === 'tutup').length} sudah ditutup` },
        { label: 'Capaian FG', value: target ? persen((fg / target) * 100) : '-', hint: `${angka(fg)} dari ${angka(target)}` },
        { label: 'Di luar toleransi', value: rows.filter((r) => r.luar_toleransi).length, hint: `Batas ${angka(data?.toleransi)}%`, tone: rows.some((r) => r.luar_toleransi) ? 'bad' : null },
        { label: 'Waste di atas batas', value: rows.filter((r) => r.waste_tertinggi?.lewat).length, hint: `Batas ${angka(data?.batas_waste)}% per bahan`, tone: rows.some((r) => r.waste_tertinggi?.lewat) ? 'bad' : null },
      ]} />
      <Kotak judul={`${rows.length} SPK`}>
        <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH}>Nomor SPK</th><th className={TH}>Produk</th><th className={TH}>Batch</th><th className={TH}>Status</th><th className={`${TH} text-right`}>FG / target</th><th className={`${TH} text-right`}>Capaian</th><th className={`${TH} text-right`}>Efisiensi</th><th className={TH}>Waste tertinggi</th>{harga && <th className={`${TH} text-right`}>Nilai waste</th>}<th /></tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {memuat && !data && <Kosong kolom={10}>Memuat...</Kosong>}
            {data && !rows.length && <Kosong kolom={10}>Tidak ada SPK pada rentang ini</Kosong>}
            {rows.flatMap((r) => [
              <tr key={r.id} className="hover:bg-gray-50 dark:hover:bg-gray-700/40">
                <td className={`${TD} whitespace-nowrap font-medium`}>{r.nomor_spk}</td><td className={TD}>{r.product_name}</td><td className={`${TD} whitespace-nowrap`}>{r.batch_number || '-'}</td><td className={TD}><Lencana s={r.status} /></td>
                <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(r.fg)} / {angka(r.target)}</td><td className={`${TD} text-right tabular-nums ${r.luar_toleransi ? 'font-semibold text-red-600 dark:text-red-400' : ''}`}>{persen(r.capaian)}</td><td className={`${TD} text-right tabular-nums`}>{persen(r.efisiensi)}</td>
                <td className={`${TD} ${r.waste_tertinggi?.lewat ? 'font-semibold text-red-600 dark:text-red-400' : ''}`}>{r.waste_tertinggi ? `${r.waste_tertinggi.nama} ${persen(r.waste_tertinggi.persen)}` : '-'}</td>{harga && <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{r.status === 'tutup' ? rupiah(r.nilai_waste || 0) : '-'}</td>}
                <td className={`${TD} whitespace-nowrap`}>{r.bahan.length > 0 && <button type="button" aria-expanded={buka === r.id} className="mr-3 font-medium text-primary-700 hover:underline dark:text-primary-400" onClick={() => setBuka(buka === r.id ? null : r.id)}>{buka === r.id ? 'Tutup rincian' : 'Rincian'}</button>}<button type="button" className="font-medium text-primary-700 hover:underline dark:text-primary-400" onClick={() => cetakSpk([r.id])}>Cetak</button></td>
              </tr>,
              buka === r.id && <tr key={`${r.id}-b`}><td colSpan={10} className="bg-gray-50 px-6 py-3 dark:bg-gray-900"><table className="min-w-full"><thead><tr><th className={TH}>Bahan</th><th className={TH}>Lot</th><th className={`${TH} text-right`}>Teoritis</th><th className={`${TH} text-right`}>Aktual</th><th className={`${TH} text-right`}>Waste</th><th className={`${TH} text-right`}>%</th></tr></thead><tbody>
                {r.bahan.map((b) => <tr key={b.nama}><td className={TD}>{b.nama}{b.tambahan ? ' (tambahan)' : ''}</td><td className={TD}>{b.lots.join(', ') || '-'}</td><td className={`${TD} text-right tabular-nums`}>{b.tambahan ? '-' : angka(b.teoritis)}</td><td className={`${TD} text-right tabular-nums`}>{angka(b.aktual)} {b.uom}</td><td className={`${TD} text-right tabular-nums`}>{b.tambahan ? '-' : angka(b.waste)}</td><td className={`${TD} text-right tabular-nums ${(b.persen || 0) > (data?.batas_waste ?? 100) ? 'font-semibold text-red-600 dark:text-red-400' : ''}`}>{persen(b.persen)}</td></tr>)}
              </tbody></table></td></tr>,
            ])}
          </tbody></table></div>
      </Kotak>
    </div>
  )
}
