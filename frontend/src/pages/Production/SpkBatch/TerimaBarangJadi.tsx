import { useState } from 'react'
import axiosInstance from '../../../utils/axiosConfig'
import { KpiStrip, PageHeader } from '../../../components/ui/PageKit'
import NumberInput from '../../../components/ui/NumberInput'
import { showError, showSuccess } from '../../../components/ui'
import { API, DialogAlasan, ISI, Kosong, Kotak, TD, TH, angka, n, pesan, tgl, useAmbil } from './kit'

interface TO { id: number; nomor: string; batch_number: string; nomor_spk: string; product_name: string; tanggal: string; shift: string; karton: number; quantity: number; isi_karton: number | null; uom: string; fisik_karton: number | null; status: string; catatan: string | null; lokasi: string | null; confirmed_at: string | null; confirmed_by: string | null }

export default function TerimaBarangJadi() {
  const { data, memuat, muat } = useAmbil<{ transfer_order: TO[] }>('/transfer-order')
  const { data: selesai, muat: muatSelesai } = useAmbil<{ transfer_order: TO[] }>('/transfer-order', { status: 'selesai' })
  const [fisik, setFisik] = useState<Record<number, string>>({})
  const [batal, setBatal] = useState<TO | null>(null)
  const [proses, setProses] = useState<number | null>(null)
  const daftar = data?.transfer_order || []

  const kirim = async (t: TO, aksi: string, isi: object, teks: string) => {
    setProses(t.id)
    try { await axiosInstance.post(`${API}/transfer-order/${t.id}/${aksi}`, isi); showSuccess(teks); muat(); muatSelesai(); return true } catch (e) { showError(pesan(e, 'Tindakan gagal')); return false } finally { setProses(null) }
  }

  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="GUDANG · TERIMA BARANG JADI" title="Terima barang jadi" subtitle="Hitung fisik di Staging FG, lalu konfirmasi. Stok baru masuk gudang setelah dikonfirmasi." />
      <KpiStrip items={[
        { label: 'Menunggu dihitung', value: daftar.filter((t) => t.status === 'menunggu').length, hint: 'Transfer dari produksi' },
        { label: 'Menunggu tambahan', value: daftar.filter((t) => t.status === 'kurang').length, hint: 'Fisik kurang dari catatan', tone: daftar.some((t) => t.status === 'kurang') ? 'warn' : null },
        { label: 'Karton di staging', value: daftar.reduce((s, t) => s + t.karton, 0), hint: 'Belum masuk gudang' },
      ]} />
      <Kotak judul="Transfer dari produksi">
        <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH}>Transfer</th><th className={TH}>Produk</th><th className={TH}>Batch</th><th className={TH}>Tanggal / shift</th><th className={`${TH} text-right`}>Catatan produksi</th><th className={TH}>Hitung fisik (karton)</th><th className={TH}>Tindakan</th></tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {memuat && !data && <Kosong kolom={7}>Memuat...</Kosong>}
            {data && daftar.length === 0 && <Kosong kolom={7}>Tidak ada barang jadi yang menunggu diterima</Kosong>}
            {daftar.map((t) => {
              const v = fisik[t.id] ?? '', ada = v !== '', beda = ada ? n(v) - t.karton : 0
              return (
                <tr key={t.id} className="align-top">
                  <td className={`${TD} whitespace-nowrap font-medium`}>{t.nomor}<div className="text-xs font-normal text-gray-500">{t.nomor_spk}</div></td><td className={`${TD} min-w-[180px]`}>{t.product_name}</td><td className={`${TD} whitespace-nowrap`}>{t.batch_number}</td><td className={`${TD} whitespace-nowrap`}>{tgl(t.tanggal)} / {t.shift}</td>
                  <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(t.karton)} karton<div className="text-xs text-gray-500">{angka(t.quantity)} {t.uom}</div></td>
                  <td className={TD}><NumberInput aria-label={`Hitung fisik ${t.nomor}`} className={`${ISI} !w-28 text-right`} min={0} decimals={0} value={v} onChange={(e) => { const x = e.target.value; setFisik((f) => ({ ...f, [t.id]: x })) }} />
                    {ada && beda !== 0 && <div className="mt-1 text-xs text-red-600 dark:text-red-400">{beda < 0 ? `Kurang ${angka(-beda)} karton` : `Lebih ${angka(beda)} karton`}</div>}
                    {t.status === 'kurang' && <div className="mt-1 text-xs text-amber-700 dark:text-amber-400">Hitungan lalu {angka(t.fisik_karton)}, menunggu tambahan</div>}</td>
                  <td className={TD}><div className="flex flex-wrap gap-2">
                    {(!ada || beda === 0) && <button type="button" className="btn-primary disabled:opacity-50" disabled={!ada || proses === t.id} onClick={() => kirim(t, 'konfirmasi', { fisik_karton: v }, `${t.nomor} diterima, stok masuk karantina`)}>Konfirmasi</button>}
                    {ada && beda < 0 && <button type="button" className="btn-primary disabled:opacity-50" disabled={proses === t.id} onClick={() => kirim(t, 'kurang', { fisik_karton: v }, 'Produksi diminta menambah')}>Minta tambah</button>}
                    <button type="button" className="btn-secondary" onClick={() => setBatal(t)}>Batalkan</button></div></td>
                </tr>)
            })}
          </tbody></table></div>
      </Kotak>
      <Kotak judul="Terakhir dikonfirmasi">
        <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH}>Transfer</th><th className={TH}>Produk</th><th className={TH}>Batch</th><th className={`${TH} text-right`}>Jumlah</th><th className={TH}>Lokasi</th><th className={TH}>Dikonfirmasi</th></tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {selesai?.transfer_order.length === 0 && <Kosong kolom={6}>Belum ada</Kosong>}
            {selesai?.transfer_order.slice(0, 50).map((t) => <tr key={t.id}><td className={`${TD} font-medium`}>{t.nomor}</td><td className={TD}>{t.product_name}</td><td className={TD}>{t.batch_number}</td><td className={`${TD} text-right tabular-nums`}>{angka(t.karton)} karton</td><td className={TD}>{t.lokasi || '-'}</td><td className={TD}>{t.confirmed_at ? new Date(t.confirmed_at).toLocaleString('id-ID', { dateStyle: 'short', timeStyle: 'short' }) : '-'}<div className="text-xs text-gray-500">{t.confirmed_by}</div></td></tr>)}
          </tbody></table></div>
      </Kotak>
      {batal && <DialogAlasan judul={`Batalkan ${batal.nomor}`} keterangan="Dipakai kalau catatan produksinya salah, misalnya fisik lebih banyak. Produksi memperbaiki isiannya lalu transfer baru terbit." tombol="Batalkan transfer" onTutup={() => setBatal(null)}
        onKirim={async (alasan) => { const v = fisik[batal.id]; if (await kirim(batal, 'batal', { alasan, fisik_karton: v === '' || v === undefined ? null : v }, `${batal.nomor} dibatalkan`)) setBatal(null) }} />}
    </div>
  )
}
