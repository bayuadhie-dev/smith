import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import axiosInstance from '../../../utils/axiosConfig'
import { PageHeader } from '../../../components/ui/PageKit'
import NumberInput from '../../../components/ui/NumberInput'
import SearchableSelect from '../../../components/SearchableSelect'
import { AccessibleModal, showError, showSuccess } from '../../../components/ui'
import { usePermissions } from '../../../contexts/PermissionContext'
import { useUrlFilter } from '../../../hooks/useUrlState'
import { ISI, Isi, Kosong, Kotak, TD, TH, angka, hariIni, n, persen, pesan, tgl, useAmbil, type Downtime } from './kit'

const API = '/api/efisiensi-mesin'
interface Wo { batch_id: number; nomor_wo: string; produk: string; uom: string; batch_number: string | null; machine_id: number; mesin: string | null; kapasitas?: number | null }
interface Belum extends Wo { tanggal: string; shift: number }
interface Baris extends Belum {
  id: number; jam_shift: number; output_mesin: number; speed: number | null; efisiensi: number | null
  jumlah_orang: number | null; downtime: Downtime[]; downtime_menit: number; catatan: string | null
}
type Teks = string | number
interface F { id?: number; batch_id: number | null; tanggal: string; shift: number; jam_shift: Teks; output_mesin: Teks; speed: Teks; jumlah_orang: Teks; catatan: string; downtime: Downtime[] }
const kosong = (): F => ({ batch_id: null, tanggal: hariIni(), shift: 1, jam_shift: '8', output_mesin: '', speed: '', jumlah_orang: '', catatan: '', downtime: [] })
const TAUTAN = 'font-medium text-primary-700 hover:underline dark:text-primary-400'
const terencana = (d: Downtime[]) => d.filter((x) => x.kategori === 'Terencana').reduce((t, x) => t + n(x.menit), 0)

function Form({ awal, pilihan, kategori, onTutup, onSimpan }: { awal: F; pilihan: Wo[]; kategori: string[]; onTutup: () => void; onSimpan: () => void }) {
  const [f, setF] = useState(awal)
  const [simpan, setSimpan] = useState(false)
  const setel = (x: Partial<F>) => setF((l) => ({ ...l, ...x }))
  const wo = pilihan.find((w) => w.batch_id === f.batch_id)
  const bagi = (wo?.kapasitas || 0) * n(f.jam_shift)
  const efisiensi = bagi && f.output_mesin !== '' ? (n(f.output_mesin) / bagi) * 100 : null
  const menit = f.downtime.reduce((t, x) => t + n(x.menit), 0)

  const kirim = async () => {
    setSimpan(true)
    try {
      if (f.id) await axiosInstance.put(`${API}/${f.id}`, f)
      else await axiosInstance.post(API, f)
      showSuccess('Efisiensi tersimpan')
      onSimpan()
    } catch (e) { showError(pesan(e, 'Efisiensi gagal disimpan')) } finally { setSimpan(false) }
  }

  return (
    <AccessibleModal isOpen onClose={onTutup} size="xl" title={f.id ? 'Ubah efisiensi mesin' : 'Isi efisiensi mesin'} footer={
      <div className="flex justify-end gap-2">
        <button type="button" className="btn-secondary" onClick={onTutup}>Kembali</button>
        <button type="button" className="btn-primary disabled:opacity-50" disabled={!f.batch_id || f.output_mesin === '' || simpan} onClick={kirim}>{simpan ? 'Menyimpan...' : 'Simpan'}</button>
      </div>}>
      <div className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Isi label="WO" className="sm:col-span-2 lg:col-span-4" bantu={wo ? `${wo.mesin || 'Tanpa mesin'} · ${wo.kapasitas ? `kapasitas ${angka(wo.kapasitas)} ${wo.uom} per jam` : 'kapasitas belum disetel'}` : undefined}>
            {f.id ? <input className={ISI} disabled value={wo ? `${wo.nomor_wo} · ${wo.produk}` : ''} />
              : <SearchableSelect options={pilihan.map((w) => ({ id: w.batch_id, code: w.nomor_wo, name: `${w.produk} · ${w.mesin || '-'}` }))} value={f.batch_id} placeholder="Pilih WO" onChange={(v) => setel({ batch_id: v ? Number(v) : null })} />}
          </Isi>
          <Isi label="Tanggal" className="lg:col-span-2"><input type="date" className={ISI} max={hariIni()} value={f.tanggal} onChange={(e) => setel({ tanggal: e.target.value })} /></Isi>
          <Isi label="Shift" className="lg:col-span-2"><select className={ISI} value={f.shift} onChange={(e) => setel({ shift: Number(e.target.value) })}><option value={1}>1 (07.00 - 15.00)</option><option value={2}>2 (15.00 - 23.00)</option><option value={3}>3 (23.00 - 07.00)</option></select></Isi>
          <Isi label={`Output mesin${wo ? ` (${wo.uom})` : ''}`} bantu="Angka penghitung di mesin"><NumberInput className={ISI} min={0} decimals={2} value={f.output_mesin} onChange={(e) => setel({ output_mesin: e.target.value })} /></Isi>
          <Isi label="Jam shift" bantu="Jam total, tidak dikurangi downtime"><NumberInput className={ISI} min={0} decimals={2} value={f.jam_shift} onChange={(e) => setel({ jam_shift: e.target.value })} /></Isi>
          <Isi label="Speed mesin"><NumberInput className={ISI} min={0} decimals={2} value={f.speed} onChange={(e) => setel({ speed: e.target.value })} /></Isi>
          <Isi label="Jumlah orang"><NumberInput className={ISI} min={0} decimals={0} value={f.jumlah_orang} onChange={(e) => setel({ jumlah_orang: e.target.value })} /></Isi>
        </div>
        <p className="rounded-md bg-gray-50 px-4 py-3 text-sm text-gray-700 dark:bg-gray-900 dark:text-gray-200">
          Efisiensi <b className="tabular-nums">{efisiensi === null ? '-' : persen(efisiensi)}</b>
          <span className="text-gray-500 dark:text-gray-400">{wo && !wo.kapasitas ? ' · isi kapasitas per jam di Setelan Produksi supaya bisa dihitung' : bagi ? ` · output mesin / (${angka(wo!.kapasitas)} x ${angka(n(f.jam_shift))} jam)` : ''}</span>
        </p>
        <div>
          <div className="mb-2 flex items-center justify-between"><h3 className="text-sm font-semibold text-gray-900 dark:text-white">Downtime{menit > 0 && `, ${angka(menit)} menit`}</h3>
            <button type="button" className="btn-secondary" onClick={() => setel({ downtime: [...f.downtime, { kategori: 'Mesin', keterangan: '', frekuensi: 1, menit: '', no_wo: '' }] })}>Tambah downtime</button></div>
          <div className="overflow-x-auto"><table className="min-w-full"><thead><tr><th className={TH}>Kategori</th><th className={TH}>Keterangan</th><th className={TH}>Frekuensi</th><th className={TH}>Menit</th><th className={TH}>No. WO maintenance</th><th /></tr></thead>
            <tbody>
              {f.downtime.length === 0 && <tr><td colSpan={6} className="px-3 py-4 text-sm text-gray-500 dark:text-gray-400">Tidak ada downtime di shift ini</td></tr>}
              {f.downtime.map((x, i) => {
                const u = (p: Partial<Downtime>) => setel({ downtime: f.downtime.map((y, k) => (k === i ? { ...y, ...p } : y)) })
                return <tr key={i}>
                  <td className={TD}><select aria-label="Kategori" className={`${ISI} !w-32`} value={x.kategori} onChange={(e) => u({ kategori: e.target.value })}>{kategori.map((k) => <option key={k}>{k}</option>)}</select></td>
                  <td className={TD}><input aria-label="Keterangan" className={`${ISI} min-w-[160px]`} value={x.keterangan} onChange={(e) => u({ keterangan: e.target.value })} /></td>
                  <td className={TD}><NumberInput aria-label="Frekuensi" className={`${ISI} !w-20 text-right`} min={0} decimals={0} value={x.frekuensi} onChange={(e) => u({ frekuensi: e.target.value })} /></td>
                  <td className={TD}><NumberInput aria-label="Menit" className={`${ISI} !w-20 text-right`} min={0} decimals={0} value={x.menit} onChange={(e) => u({ menit: e.target.value })} /></td>
                  <td className={TD}><input aria-label="Nomor WO maintenance" className={`${ISI} !w-32`} value={x.no_wo || ''} onChange={(e) => u({ no_wo: e.target.value })} /></td>
                  <td className={TD}><button type="button" className="text-sm text-red-600 hover:underline dark:text-red-400" onClick={() => setel({ downtime: f.downtime.filter((_, k) => k !== i) })}>Hapus</button></td>
                </tr>
              })}
            </tbody></table></div>
        </div>
        <Isi label="Catatan"><textarea rows={2} className={ISI} value={f.catatan} onChange={(e) => setel({ catatan: e.target.value })} /></Isi>
      </div>
    </AccessibleModal>
  )
}

export default function EfisiensiMesin() {
  const [dari, setDari] = useUrlFilter<string>('dari', `${hariIni().slice(0, 7)}-01`)
  const [sampai, setSampai] = useUrlFilter<string>('sampai', hariIni())
  const [mesin, setMesin] = useUrlFilter<string>('mesin', '')
  const params = { dari, sampai, ...(mesin ? { machine_id: mesin } : {}) }
  const { data, memuat, muat } = useAmbil<{ baris: Baris[]; belum: Belum[] }>(API, params)
  const { data: pilihan } = useAmbil<{ wo: Wo[]; kategori_downtime: string[] }>(`${API}/wo`)
  const { data: setelan } = useAmbil<{ mesin: { id: number; nama: string }[] }>('/setelan')
  const boleh = usePermissions().hasPermission
  const isi = boleh('work_orders.complete') || boleh('work_orders.edit')
  const [form, setForm] = useState<F | null>(null)
  const [hapus, setHapus] = useState<Baris | null>(null)
  const [url, setUrl] = useSearchParams()
  const rows = data?.baris || [], belum = data?.belum || []

  // Opened from a WO: the form starts with that WO.
  const dariWo = url.get('wo')
  useEffect(() => {
    if (!dariWo || !isi) return
    setForm({ ...kosong(), batch_id: Number(dariWo) })
    setUrl((l) => { const b = new URLSearchParams(l); b.delete('wo'); return b }, { replace: true })
  }, [dariWo, isi, setUrl])

  const daftarWo = (f: F) => {
    const ada = pilihan?.wo || []
    const b = [...rows, ...belum].find((x) => x.batch_id === f.batch_id)
    return b && !ada.some((w) => w.batch_id === b.batch_id) ? [...ada, b] : ada
  }
  const ubah = (b: Baris) => setForm({ id: b.id, batch_id: b.batch_id, tanggal: b.tanggal, shift: b.shift, jam_shift: b.jam_shift, output_mesin: b.output_mesin, speed: b.speed ?? '', jumlah_orang: b.jumlah_orang ?? '', catatan: b.catatan || '', downtime: b.downtime })
  const buang = async () => {
    try {
      await axiosInstance.delete(`${API}/${hapus!.id}`)
      showSuccess('Isian efisiensi dihapus')
      setHapus(null)
      muat()
    } catch (e) { showError(pesan(e, 'Isian gagal dihapus')) }
  }
  const unduh = async () => {
    try {
      const r = await axiosInstance.get(`${API}/excel`, { params, responseType: 'blob', timeout: 60000 })
      const u = URL.createObjectURL(r.data)
      const a = document.createElement('a')
      a.href = u; a.download = `Efisiensi_Mesin_${dari}_${sampai}.xlsx`; a.click()
      setTimeout(() => URL.revokeObjectURL(u), 1000)
    } catch { showError('Excel gagal diunduh') }
  }

  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="PRODUKSI · LAPORAN" title="Efisiensi mesin" subtitle="Output mesin dan downtime per WO per shift. Tidak mengubah stok."
        actions={<><button type="button" className="btn-secondary disabled:opacity-50" disabled={!rows.length} onClick={unduh}>Unduh Excel</button>{isi && <button type="button" className="btn-primary" onClick={() => setForm(kosong())}>Isi efisiensi</button>}</>} />
      <div className="fn-card grid gap-4 p-4 sm:grid-cols-3">
        <Isi label="Dari tanggal"><input type="date" className={ISI} value={dari} onChange={(e) => e.target.value && setDari(e.target.value)} /></Isi>
        <Isi label="Sampai tanggal"><input type="date" className={ISI} value={sampai} onChange={(e) => e.target.value && setSampai(e.target.value)} /></Isi>
        <Isi label="Mesin"><select className={ISI} value={mesin} onChange={(e) => setMesin(e.target.value)}><option value="">Semua mesin</option>{(setelan?.mesin || []).map((m) => <option key={m.id} value={m.id}>{m.nama}</option>)}</select></Isi>
      </div>
      {belum.length > 0 && <Kotak judul={`${belum.length} shift belum diisi efisiensinya`}>
        <ul className="max-h-60 divide-y divide-gray-100 overflow-y-auto dark:divide-gray-700">
          {belum.map((b) => <li key={`${b.batch_id}-${b.tanggal}-${b.shift}`} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-sm text-gray-800 dark:text-gray-200">
            <span>{tgl(b.tanggal)} shift {b.shift} · {b.mesin || '-'} · {b.nomor_wo} · {b.produk}</span>
            {isi && <button type="button" className={TAUTAN} onClick={() => setForm({ ...kosong(), batch_id: b.batch_id, tanggal: b.tanggal, shift: b.shift })}>Isi</button>}
          </li>)}
        </ul>
      </Kotak>}
      <Kotak judul={`${rows.length} isian`}>
        <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH}>Tanggal</th><th className={TH}>Mesin</th><th className={TH}>WO dan produk</th><th className={`${TH} text-right`}>Output mesin</th><th className={`${TH} text-right`}>Kapasitas x jam</th><th className={`${TH} text-right`}>Efisiensi</th><th className={TH}>Downtime</th><th /></tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {memuat && !data && <Kosong kolom={8}>Memuat...</Kosong>}
            {data && !rows.length && <Kosong kolom={8}>Belum ada isian efisiensi pada rentang ini</Kosong>}
            {rows.map((b) => (
              <tr key={b.id} className="align-top">
                <td className={`${TD} whitespace-nowrap`}>{tgl(b.tanggal)}<div className="text-xs text-gray-500">Shift {b.shift}</div></td>
                <td className={TD}>{b.mesin || '-'}</td>
                <td className={`${TD} min-w-[220px]`}><Link className={TAUTAN} to={`/app/production/wo/${b.batch_id}/hasil`}>{b.nomor_wo}</Link><div className="text-xs text-gray-500">{b.produk}</div></td>
                <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(b.output_mesin)} {b.uom}</td>
                <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{b.kapasitas ? `${angka(b.kapasitas)} x ${angka(b.jam_shift)}` : 'Belum disetel'}</td>
                <td className={`${TD} text-right font-semibold tabular-nums`}>{persen(b.efisiensi)}</td>
                <td className={TD}>{b.downtime_menit ? <>{angka(b.downtime_menit)} menit{terencana(b.downtime) > 0 && `, terencana ${angka(terencana(b.downtime))}`}<div className="text-xs text-gray-500">{b.downtime.map((x) => `${x.keterangan || x.kategori} ${angka(n(x.menit))}`).join(', ')}</div></> : 'Tidak ada'}</td>
                <td className={`${TD} whitespace-nowrap`}>{isi && <><button type="button" className={`${TAUTAN} mr-3`} onClick={() => ubah(b)}>Ubah</button><button type="button" className="text-red-600 hover:underline dark:text-red-400" onClick={() => setHapus(b)}>Hapus</button></>}</td>
              </tr>))}
          </tbody></table></div>
      </Kotak>
      {form && pilihan && <Form awal={form} pilihan={daftarWo(form)} kategori={pilihan.kategori_downtime} onTutup={() => setForm(null)} onSimpan={() => { setForm(null); muat() }} />}
      {hapus && <AccessibleModal isOpen onClose={() => setHapus(null)} title="Hapus isian efisiensi?" footer={
        <div className="flex justify-end gap-2"><button type="button" className="btn-secondary" onClick={() => setHapus(null)}>Kembali</button><button type="button" className="btn-danger" onClick={buang}>Hapus</button></div>}>
        <p className="text-sm text-gray-600 dark:text-gray-300">{hapus.nomor_wo}, {tgl(hapus.tanggal)} shift {hapus.shift}. Hasil produksi dan stoknya tidak berubah.</p>
      </AccessibleModal>}
    </div>
  )
}
