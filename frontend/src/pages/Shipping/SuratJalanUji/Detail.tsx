import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import axiosInstance from '../../../utils/axiosConfig'
import LoadingSpinner from '../../../components/Common/LoadingSpinner'
import { PageHeader } from '../../../components/ui/PageKit'
import { confirmDialog, showError, showSuccess } from '../../../components/ui'
import { STATUS, SpandukUjiCoba, TombolCetak, angka, tgl } from './umum'

/** Satu surat jalan uji coba: gudang mengecek tiap baris dan menandai barang
 *  keluar; setelah itu penyusun mencetak dan mencentang isi amplop per PO. */

interface Baris {
  id: number; po_number: string | null; so_number: string; kode: string; barang: string; qty: number; uom: string; karton: number | null
  berat_kg: number | null; kubikasi_m3: number | null; batch: string | null; karton_dari: number | null; karton_sampai: number | null; exp: string | null; dicek: boolean
}
interface Amplop { po_number: string; so_number: string; sales_order_id: number; invoice: string[]; berkas_po: number }
interface SJ {
  id: number; nomor: string; pelanggan: string; alamat_pelanggan: string; tanggal_kirim: string; bentuk: string; ekspedisi: string | null
  alamat_tujuan: string | null; lampiran: Record<string, boolean>; catatan: string | null; status: string; alasan_kembali: string | null
  sopir: string | null; no_polisi: string | null; amplop_cek: Record<string, boolean>; baris: Baris[]; amplop: Amplop[]
}

export default function DetailSuratJalanUji() {
  const { id } = useParams()
  const [sj, setSj] = useState<SJ | null>(null)
  const [gagal, setGagal] = useState(false)
  const [sibuk, setSibuk] = useState(false)
  const [sopir, setSopir] = useState('')
  const [nopol, setNopol] = useState('')
  const [alasan, setAlasan] = useState<string | null>(null)

  const muat = useCallback(() => axiosInstance.get(`/api/surat-jalan/${id}`).then((r) => setSj(r.data)).catch(() => setGagal(true)), [id])
  useEffect(() => { muat() }, [muat])

  const aksi = async (jalur: string, isi: any, pesan: string, metode: 'post' | 'put' = 'post') => {
    setSibuk(true)
    try {
      await axiosInstance[metode](`/api/surat-jalan/${id}/${jalur}`, isi)
      if (pesan) showSuccess(pesan)
      await muat()
      return true
    } catch (e: any) {
      showError(e.response?.data?.error || 'Gagal')
      return false
    } finally {
      setSibuk(false)
    }
  }

  if (gagal) return <div className="p-6 text-sm text-red-600 dark:text-red-400">Surat jalan gagal dimuat.</div>
  if (!sj) return <LoadingSpinner />
  const diGudang = sj.status === 'di_gudang'
  const semuaDicek = sj.baris.every((b) => b.dicek)
  const amplopLengkap = sj.amplop.every((a) => sj.amplop_cek[a.po_number])

  return (
    <div className="space-y-6 p-6">
      <SpandukUjiCoba />
      <PageHeader eyebrow="PENGIRIMAN · UJI COBA" title={sj.nomor} subtitle={`${sj.pelanggan} · kirim ${tgl(sj.tanggal_kirim)}${sj.ekspedisi ? ` lewat ${sj.ekspedisi}` : ''}`}
        actions={<span className={`badge ${STATUS[sj.status]?.badge}`}>{STATUS[sj.status]?.label}</span>} />
      {sj.alasan_kembali && sj.status === 'draft' && <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-800 dark:bg-red-900/20 dark:text-red-200"><b>Dikembalikan gudang:</b> {sj.alasan_kembali}</div>}

      <div className="flex flex-wrap gap-3">
        {sj.status !== 'batal' && <TombolCetak id={sj.id} jenis="surat-jalan" label="Cetak surat jalan" />}
        {sj.status !== 'batal' && sj.lampiran.packing_list && <TombolCetak id={sj.id} jenis="packing-list" label="Cetak packing list" />}
        {sj.status === 'draft' && <>
          <Link to={`/app/shipping/surat-jalan-uji/${sj.id}/ubah`} className="btn-secondary">Ubah</Link>
          <button type="button" className="btn-primary disabled:opacity-50" disabled={sibuk} onClick={() => aksi('kirim-gudang', {}, 'Dikirim ke gudang')}>Kirim ke gudang</button>
        </>}
        {(sj.status === 'draft' || diGudang) && (
          <button type="button" className="btn-secondary text-red-700 disabled:opacity-50 dark:text-red-300" disabled={sibuk}
            onClick={async () => { if (await confirmDialog(`Batalkan surat jalan ${sj.nomor}?`)) aksi('batal', {}, 'Surat jalan dibatalkan') }}>Batalkan</button>
        )}
      </div>

      <div className="card overflow-x-auto p-6">
        <h2 className="mb-1 font-semibold text-gray-900 dark:text-white">{diGudang ? 'Cek barang di truk' : 'Isi surat jalan'}</h2>
        {diGudang && <p className="mb-3 text-sm text-gray-500 dark:text-gray-400">Centang tiap baris yang jumlah, batch, dan nomor kartonnya sudah cocok dengan yang naik ke truk.</p>}
        <table className="min-w-full text-sm">
          <thead className="text-left text-xs uppercase text-gray-500 dark:text-gray-400">
            <tr>{diGudang && <th className="p-2">Cocok</th>}<th className="p-2">PO</th><th className="p-2">Barang</th><th className="p-2 text-right">Qty</th><th className="p-2">Batch / karton</th><th className="p-2 text-right">Karton</th><th className="p-2 text-right">Berat</th><th className="p-2 text-right">Kubikasi</th></tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {sj.baris.map((b) => (
              <tr key={b.id} className="text-gray-900 dark:text-white">
                {diGudang && <td className="p-2"><input type="checkbox" aria-label={`Cocok: ${b.barang} ${b.batch || ''}`} checked={b.dicek} onChange={(e) => { const v = e.target.checked; setSj({ ...sj, baris: sj.baris.map((x) => (x.id === b.id ? { ...x, dicek: v } : x)) }); aksi('cek', { [b.id]: v }, '', 'put') }} /></td>}
                <td className="p-2 font-medium">{b.po_number || '-'}</td>
                <td className="p-2">{b.barang}<span className="block text-xs text-gray-500 dark:text-gray-400">{b.kode} · {b.so_number}</span></td>
                <td className="whitespace-nowrap p-2 text-right tabular-nums">{angka(b.qty, 2)} {b.uom}</td>
                <td className="p-2">{[b.batch && `Batch ${b.batch}`, b.karton_dari && b.karton_sampai && `${b.karton_dari}–${b.karton_sampai}`, b.exp && `Exp ${b.exp}`].filter(Boolean).join(' · ') || '-'}</td>
                <td className="p-2 text-right tabular-nums">{angka(b.karton, 2)}</td><td className="p-2 text-right tabular-nums">{b.berat_kg != null && `${angka(b.berat_kg, 2)} kg`}</td><td className="p-2 text-right tabular-nums">{b.kubikasi_m3 != null && `${angka(b.kubikasi_m3, 3)} m³`}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {sj.catatan && <p className="mt-3 text-sm text-gray-600 dark:text-gray-300">Catatan: {sj.catatan}</p>}
      </div>

      {diGudang && (
        <div className="card grid grid-cols-1 gap-4 p-6 md:grid-cols-4">
          <div><label htmlFor="sopir" className="mb-1 block text-sm font-medium text-gray-700 dark:text-gray-200">Sopir *</label><input id="sopir" className="input-field" value={sopir} onChange={(e) => setSopir(e.target.value)} /></div>
          <div><label htmlFor="nopol" className="mb-1 block text-sm font-medium text-gray-700 dark:text-gray-200">No. polisi *</label><input id="nopol" className="input-field" value={nopol} onChange={(e) => setNopol(e.target.value)} placeholder="G 1234 AB" /></div>
          <div className="flex items-end gap-3 md:col-span-2 md:justify-end">
            <button type="button" className="btn-secondary" disabled={sibuk} onClick={() => setAlasan('')}>Kembalikan ke Sales</button>
            <button type="button" className="btn-primary disabled:opacity-50" disabled={sibuk || !semuaDicek || !sopir.trim() || !nopol.trim()}
              onClick={() => aksi('keluar', { sopir, no_polisi: nopol }, 'Barang ditandai keluar')}>Barang keluar</button>
          </div>
          {!semuaDicek && <p className="text-sm text-gray-500 md:col-span-4 dark:text-gray-400">Barang keluar bisa ditekan setelah semua baris dicentang cocok. Uji coba: stok tidak dipotong.</p>}
          {alasan !== null && (
            <div className="space-y-2 md:col-span-4">
              <label htmlFor="alasan" className="block text-sm font-medium text-gray-700 dark:text-gray-200">Alasan dikembalikan</label>
              <textarea id="alasan" rows={2} className="input-field" value={alasan} onChange={(e) => setAlasan(e.target.value)} placeholder="Mis. di truk cuma 14 karton untuk batch 713" />
              <div className="flex justify-end gap-2"><button type="button" className="btn-secondary" onClick={() => setAlasan(null)}>Batal</button>
                <button type="button" className="btn-primary disabled:opacity-50" disabled={sibuk} onClick={async () => { if (await aksi('kembalikan', { alasan }, 'Dikembalikan ke Sales')) setAlasan(null) }}>Kembalikan</button></div>
            </div>
          )}
        </div>
      )}

      {sj.status === 'keluar' && (
        <div className="card p-6">
          <h2 className="font-semibold text-gray-900 dark:text-white">Isi amplop</h2>
          <p className="mb-3 text-sm text-gray-500 dark:text-gray-400">Sopir {sj.sopir} · {sj.no_polisi}. Centang tiap PO yang dokumennya sudah masuk amplop.</p>
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="text-left text-xs uppercase text-gray-500 dark:text-gray-400"><tr><th className="p-2">PO</th><th className="p-2">Surat jalan</th>{sj.lampiran.invoice && <th className="p-2">Invoice</th>}{sj.lampiran.po && <th className="p-2">PO pelanggan</th>}{sj.lampiran.packing_list && <th className="p-2">Packing list</th>}<th className="p-2">Masuk amplop</th></tr></thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {sj.amplop.map((a) => (
                  <tr key={a.po_number} className="text-gray-900 dark:text-white">
                    <td className="p-2 font-medium">{a.po_number}</td><td className="p-2">{sj.nomor}</td>
                    {sj.lampiran.invoice && <td className="p-2">{a.invoice.length ? a.invoice.join(', ') : <span className="text-amber-700 dark:text-amber-300">Belum ada invoice</span>}</td>}
                    {sj.lampiran.po && <td className="p-2">{a.berkas_po ? <Link className="text-primary-700 hover:underline dark:text-primary-300" to={`/app/sales/orders/${a.sales_order_id}`}>{a.berkas_po} berkas di {a.so_number}</Link> : <span className="text-amber-700 dark:text-amber-300">Belum dilampirkan di {a.so_number}</span>}</td>}
                    {sj.lampiran.packing_list && <td className="p-2">Ikut cetakan packing list</td>}
                    <td className="p-2"><input type="checkbox" aria-label={`${a.po_number} masuk amplop`} checked={!!sj.amplop_cek[a.po_number]}
                      onChange={(e) => { const cekBaru = { ...sj.amplop_cek, [a.po_number]: e.target.checked }; setSj({ ...sj, amplop_cek: cekBaru }); aksi('amplop', cekBaru, '', 'put') }} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className={`mt-3 text-sm ${amplopLengkap ? 'text-emerald-700 dark:text-emerald-400' : 'text-gray-500 dark:text-gray-400'}`}>
            {amplopLengkap ? 'Lengkap. Amplop siap diserahkan ke sopir.' : `${sj.amplop.filter((a) => !sj.amplop_cek[a.po_number]).length} PO belum masuk amplop.`}
          </p>
        </div>
      )}
    </div>
  )
}
