import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import axiosInstance from '../../../utils/axiosConfig'
import { KpiStrip, PageHeader } from '../../../components/ui/PageKit'
import { AccessibleModal, confirmDialog, showError, showSuccess } from '../../../components/ui'
import { useUrlFilter } from '../../../hooks/useUrlState'
import { cetakSpk } from './cetakSpk'
import { API, DialogAlasan, ISI, Isi, Kosong, Kotak, Lencana, STATUS, TD, TH, angka, hariIni, pesan, tgl, useAmbil, type Spk, type StatusSpk } from './kit'

interface BarisAkhir { batch_id: number; nomor_spk: string; batch_number: string; product_name: string; total_fg: number; uom: string; masalah: string | null; tersimpan: boolean }

function DialogAkhirBulan({ onTutup }: { onTutup: () => void }) {
  const [tanggal, setTanggal] = useState(hariIni())
  const { data, setData, memuat } = useAmbil<{ batch: BarisAkhir[] }>('/akhir-bulan', { tanggal })
  const [kirim, setKirim] = useState(false)
  const siap = (data?.batch || []).filter((b) => !b.masalah && !b.tersimpan).length
  return (
    <AccessibleModal isOpen onClose={onTutup} size="full" title="Catat pemakaian akhir bulan" footer={
      <div className="flex justify-end gap-2">
        <button type="button" className="btn-secondary" onClick={onTutup}>Tutup jendela</button>
        <button type="button" className="btn-primary disabled:opacity-50" disabled={!siap || kirim || memuat} onClick={async () => {
          setKirim(true)
          try {
            const r = await axiosInstance.post(`${API}/akhir-bulan`, { tanggal })
            setData(r.data)
            showSuccess(`${r.data.batch.filter((b: BarisAkhir) => b.tersimpan).length} batch dicatat`)
          } catch (e) { showError(pesan(e, 'Pencatatan akhir bulan gagal')) } finally { setKirim(false) }
        }}>Catat {siap} batch</button>
      </div>}>
      <p className="mb-3 text-sm text-gray-600 dark:text-gray-300">Untuk batch yang belum ditutup saat bulan berganti. Bahan dipotong sebesar teoritis dari barang jadi yang sudah ada, lot terlama dulu. Selisihnya dicatat saat batch ditutup.</p>
      <Isi label="Sampai tanggal" className="mb-3 max-w-[200px]"><input type="date" className={ISI} max={hariIni()} value={tanggal} onChange={(e) => e.target.value && setTanggal(e.target.value)} /></Isi>
      <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
        <thead><tr><th className={TH}>WO</th><th className={TH}>Produk</th><th className={`${TH} text-right`}>FG</th><th className={TH}>Keterangan</th></tr></thead>
        <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
          {!memuat && data?.batch.length === 0 && <Kosong kolom={4}>Tidak ada batch berjalan yang perlu dicatat</Kosong>}
          {data?.batch.map((b) => (
            <tr key={b.batch_id}><td className={TD}>{b.nomor_spk}<div className="text-xs text-gray-500">{b.batch_number}</div></td><td className={TD}>{b.product_name}</td>
              <td className={`${TD} text-right tabular-nums`}>{angka(b.total_fg)} {b.uom}</td>
              <td className={`${TD} ${b.masalah ? 'text-red-600 dark:text-red-400' : ''}`}>{b.tersimpan ? 'Tercatat' : b.masalah || 'Siap dicatat'}</td></tr>
          ))}
        </tbody></table></div>
    </AccessibleModal>
  )
}

export default function DaftarWo() {
  const [bulan, setBulan] = useUrlFilter<string>('bulan', hariIni().slice(0, 7))
  const [mesin, setMesin] = useUrlFilter<string>('mesin', '')
  const [status, setStatus] = useUrlFilter<string>('status', '')
  const [cari, setCari] = useState('')
  const { data, memuat, muat } = useAmbil<{ spk: Spk[] }>('', { bulan })
  const [pilih, setPilih] = useState<Set<number>>(new Set())
  const [akhir, setAkhir] = useState(false)
  const [koreksi, setKoreksi] = useState<Spk | null>(null)

  const semua = useMemo(() => data?.spk || [], [data])
  const daftarMesin = useMemo(() => [...new Set(semua.map((s) => s.mesin).filter(Boolean))].sort() as string[], [semua])
  const tampil = useMemo(() => {
    const q = cari.trim().toLowerCase()
    return semua.filter((s) => (!status || s.status === status) && (!mesin || s.mesin === mesin)
      && (!q || [s.nomor_spk, s.spk, s.batch_number, s.product_name, s.product_code, s.sales_order].some((t) => t?.toLowerCase().includes(q))))
  }, [semua, cari, status, mesin])
  const hitung = (s: StatusSpk) => semua.filter((x) => x.status === s).length

  const jalankan = async (tanya: string, tombol: string, url: string, selesai: string) => {
    if (!(await confirmDialog(tanya, { confirmText: tombol, cancelText: 'Kembali', danger: tombol !== 'Terbitkan' }))) return
    try { await axiosInstance.post(API + url); showSuccess(selesai); muat() } catch (e) { showError(pesan(e, 'Tindakan gagal')) }
  }
  const tautan = 'font-medium text-primary-700 hover:underline dark:text-primary-400'
  const aksi = (s: Spk) => {
    if (s.status === 'dibatalkan') return null
    if (s.status === 'draft') return <button type="button" className={tautan} onClick={() => jalankan(`Terbitkan ${s.nomor_spk}?`, 'Terbitkan', `/${s.id}/terbitkan`, 'WO terbit')}>Terbitkan</button>
    if (s.status === 'tutup') return <button type="button" className={tautan} onClick={() => setKoreksi(s)}>Koreksi</button>
    return <>
      <Link className={tautan} to={`/app/production/wo/${s.id}/hasil`}>{s.perlu_koreksi ? 'Koreksi hasil' : 'Isi hasil'}</Link>
      {s.batch_number && <Link className={tautan} to={`/app/production/wo/${s.id}/tutup`}>Tutup batch</Link>}
    </>
  }

  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="PRODUKSI · WO" title="WO dan batch" subtitle="Satu WO satu batch. Isi hasilnya per shift, lalu tutup batch saat selesai."
        actions={<>
          <button type="button" className="btn-secondary" onClick={() => setAkhir(true)}>Catat akhir bulan</button>
          <button type="button" className="btn-secondary disabled:opacity-50" disabled={!pilih.size} onClick={() => cetakSpk([...pilih])}>Cetak WO{pilih.size ? ` (${pilih.size})` : ''}</button>
          <Link className="btn-primary" to="/app/production/spk">Buat WO dari SPK</Link>
        </>} />
      <KpiStrip items={[
        { label: 'Terbit', value: hitung('terbit'), hint: 'Belum ada hasil', onClick: () => setStatus('terbit') },
        { label: 'Berjalan', value: hitung('berjalan'), hint: 'Sudah ada hasil', onClick: () => setStatus('berjalan') },
        { label: 'Siap ditutup', value: hitung('siap_ditutup'), hint: 'Target sudah masuk toleransi', onClick: () => setStatus('siap_ditutup') },
        { label: 'Perlu koreksi', value: semua.filter((s) => s.perlu_koreksi).length, hint: 'Dibatalkan gudang', tone: semua.some((s) => s.perlu_koreksi) ? 'bad' : null },
      ]} />
      <Kotak judul={`${tampil.length} WO`} aksi={
        <div className="flex flex-wrap gap-2">
          <input type="search" aria-label="Cari WO" className={`${ISI} !w-56`} placeholder="Cari nomor WO, SPK, batch, produk" value={cari} onChange={(e) => setCari(e.target.value)} />
          <input type="month" aria-label="Bulan" className={`${ISI} !w-40`} value={bulan} onChange={(e) => e.target.value && setBulan(e.target.value)} />
          <select aria-label="Mesin" className={`${ISI} !w-40`} value={mesin} onChange={(e) => setMesin(e.target.value)}><option value="">Semua mesin</option>{daftarMesin.map((m) => <option key={m}>{m}</option>)}</select>
          <select aria-label="Status" className={`${ISI} !w-40`} value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Semua status</option>{Object.entries(STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</select>
        </div>}>
        <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr>
            <th className={TH}><input type="checkbox" aria-label="Pilih semua" checked={tampil.length > 0 && tampil.every((s) => pilih.has(s.id))} onChange={(e) => setPilih(e.target.checked ? new Set(tampil.map((s) => s.id)) : new Set())} /></th>
            <th className={TH}>Nomor WO</th><th className={TH}>Produk</th><th className={TH}>Mesin</th><th className={TH}>Nomor batch</th><th className={TH}>Rencana</th>
            <th className={`${TH} text-right`}>FG / target</th><th className={TH}>Status</th><th className={TH}>Tindakan</th></tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {memuat && !data && <Kosong kolom={9}>Memuat...</Kosong>}
            {data && tampil.length === 0 && <Kosong kolom={9}>{semua.length ? 'Tidak ada WO yang cocok dengan saringan' : 'Belum ada WO di bulan ini. WO dibuat dari SPK.'}</Kosong>}
            {tampil.map((s) => (
              <tr key={s.id} className="hover:bg-gray-50 dark:hover:bg-gray-700/40">
                <td className={TD}><input type="checkbox" aria-label={`Pilih ${s.nomor_spk}`} checked={pilih.has(s.id)} onChange={() => setPilih((p) => { const b = new Set(p); if (!b.delete(s.id)) b.add(s.id); return b })} /></td>
                <td className={`${TD} whitespace-nowrap font-medium`}>{s.nomor_spk}<div className="text-xs font-normal text-gray-500"><Link className="hover:underline" to={`/app/production/spk/${s.work_order_id}`}>{s.spk}</Link>{s.sales_order && ` · ${s.sales_order}`}</div></td>
                <td className={`${TD} min-w-[200px]`}>{s.product_name}{s.jenis !== 'produksi' && <div className="text-xs text-violet-700 dark:text-violet-300">{s.jenis_nama}</div>}{s.bom_alternatif && <div className="text-xs text-blue-700 dark:text-blue-300">BOM: {s.bom_alternatif}</div>}</td>
                <td className={TD}>{s.mesin || '-'}</td>
                <td className={`${TD} whitespace-nowrap`}>{s.batch_number || <span className="text-gray-400">Belum diisi</span>}</td>
                <td className={`${TD} whitespace-nowrap`}>{tgl(s.tanggal)}</td>
                <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(s.fg)} / {angka(s.target)}</td>
                <td className={TD}><Lencana s={s.status} />{s.perlu_koreksi && <div className="mt-1 text-xs text-red-600 dark:text-red-400">Dibatalkan gudang</div>}</td>
                <td className={TD}><div className="flex flex-wrap gap-x-3 gap-y-1 whitespace-nowrap">{aksi(s)}
                  {(s.status === 'draft' || s.status === 'terbit') && <button type="button" className="text-red-600 hover:underline dark:text-red-400" onClick={() => jalankan(`Batalkan ${s.nomor_spk}? Nomornya tidak dipakai lagi.`, 'Batalkan WO', `/${s.id}/batalkan-spk`, 'WO dibatalkan')}>Batalkan</button>}</div></td>
              </tr>
            ))}
          </tbody></table></div>
      </Kotak>
      {akhir && <DialogAkhirBulan onTutup={() => { setAkhir(false); muat() }} />}
      {koreksi && <DialogAlasan judul={`Koreksi ${koreksi.nomor_spk}`} tombol="Buka untuk dikoreksi" onTutup={() => setKoreksi(null)}
        keterangan="Batch yang sudah ditutup akan dibuka lagi. Pemakaian bahan dan jurnalnya dibatalkan, isiannya tetap tersimpan untuk diperbaiki. Hanya bisa di bulan yang sama dengan tanggal tutupnya."
        onKirim={async (alasan) => {
          try { await axiosInstance.post(`${API}/${koreksi.id}/koreksi`, { alasan }); showSuccess('Batch dibuka untuk dikoreksi'); setKoreksi(null); muat() } catch (e) { showError(pesan(e, 'Koreksi gagal')) }
        }} />}
    </div>
  )
}
