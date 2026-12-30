import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import axiosInstance from '../../../utils/axiosConfig'
import SearchableSelect from '../../../components/SearchableSelect'
import NumberInput from '../../../components/ui/NumberInput'
import { PageHeader } from '../../../components/ui/PageKit'
import { Skeleton } from '../../../components/ui/Skeleton'
import { showError, showSuccess } from '../../../components/ui'
import { ISI, Isi, Kosong, Kotak, TD, TH, angka, hariIni, n, persen, pesan } from '../SpkBatch/kit'
import { API, HALAMAN, KELOMPOK, OUTPUT, hitungWaste, menit, type Kelompok, type Laporan, type Output, type Standar, type Trouble } from './kit'

interface Pilihan {
  batas_waste: number; bagian: string[]; mesin: { id: number; nama: string }[]
  produk: { id: number; kode: string; nama: string; uom: string; ada_bom: boolean }[]
  spk: { id: number; nomor: string; batch: string | null; machine_id: number; product_id: number }[]
}
type Angka = string | number
interface Form extends Record<Output, Angka> {
  tanggal: string; shift: number; machine_id: number | null; product_id: number | null; batch_id: number | null
  operator: string; mtc: string; catatan: string; konsumsi: Record<Kelompok, Angka>; trouble: Trouble[]
}
const ISIAN = { grade_a: '', grade_b: '', grade_c: '', setting_pack: '', konsumsi: { kain: '', ingredient: '', packaging: '' }, trouble: [], catatan: '' } as Pick<Form, Output | 'konsumsi' | 'trouble' | 'catatan'>
const KOSONG: Form = { tanggal: hariIni(), shift: 1, machine_id: null, product_id: null, batch_id: null, operator: '', mtc: '', ...ISIAN }

export default function IsiLaporanHarian() {
  const { id } = useParams()
  const buka = useNavigate()
  const [p, setP] = useState<Pilihan | null>(null)
  const [f, setF] = useState<Form | null>(id ? null : KOSONG)
  const [standar, setStandar] = useState<Record<Kelompok, Standar> | null>(null)
  const [adaBom, setAdaBom] = useState(true)
  const [simpan, setSimpan] = useState(false)
  const [salah, setSalah] = useState('')
  const setel = (x: Partial<Form>) => setF((l) => (l ? { ...l, ...x } : l))

  useEffect(() => { axiosInstance.get(`${API}/pilihan`).then((r) => setP(r.data)).catch((e) => setSalah(pesan(e, 'Pilihan mesin dan produk gagal dimuat'))) }, [])
  useEffect(() => {
    if (!id) return
    axiosInstance.get(`${API}/${id}`).then(({ data: r }: { data: Laporan }) => setF({
      tanggal: r.tanggal, shift: r.shift, machine_id: r.machine_id, product_id: r.product_id, batch_id: r.batch_id, operator: r.operator || '', mtc: r.mtc || '', catatan: r.catatan || '',
      grade_a: r.grade_a, grade_b: r.grade_b, grade_c: r.grade_c, setting_pack: r.setting_pack,
      konsumsi: { kain: r.bahan.kain.konsumsi ?? '', ingredient: r.bahan.ingredient.konsumsi ?? '', packaging: r.bahan.packaging.konsumsi ?? '' }, trouble: r.trouble,
    })).catch((e) => setSalah(pesan(e, 'Laporan gagal dimuat')))
  }, [id])

  const produkId = f?.product_id ?? null, batchId = f?.batch_id ?? null
  useEffect(() => {
    setStandar(null)
    if (!produkId) return
    let hidup = true
    axiosInstance.get(`${API}/standar`, { params: { product_id: produkId, ...(batchId ? { batch_id: batchId } : {}) } })
      .then((r) => { if (hidup) { setStandar(r.data.kelompok); setAdaBom(r.data.ada_bom) } }).catch((e) => { if (hidup) showError(pesan(e, 'Kebutuhan BOM gagal dimuat')) })
    return () => { hidup = false }
  }, [produkId, batchId])

  if (!f || !p) return <div className="space-y-4 p-6">{salah ? <p role="alert" className="text-sm text-red-700 dark:text-red-300">{salah}</p> : <><Skeleton className="h-10 w-72" /><Skeleton className="h-72 w-full" /></>}</div>

  const produk = p.produk.find((x) => x.id === f.product_id)
  const spk = p.spk.filter((s) => (!f.product_id || s.product_id === f.product_id) && (!f.machine_id || s.machine_id === f.machine_id) || s.id === f.batch_id)
  const uom = (produk?.uom || 'pack').toLowerCase()
  const total = f.trouble.reduce((t, x) => t + (menit(x.awal, x.akhir) || 0), 0)
  const ubahTrouble = (i: number, x: Partial<Trouble>) => setel({ trouble: f.trouble.map((t, k) => (k === i ? { ...t, ...x } : t)) })
  const pilihSpk = (v: number | null) => {
    const s = p.spk.find((x) => x.id === v)
    setel(s ? { batch_id: s.id, machine_id: s.machine_id, product_id: s.product_id } : { batch_id: null })
  }

  const kirim = async (lanjut: boolean) => {
    setSimpan(true); setSalah('')
    try {
      if (id) await axiosInstance.put(`${API}/${id}`, f)
      else await axiosInstance.post(API, f)
      showSuccess('Laporan tersimpan')
      if (!lanjut) { buka(`${HALAMAN}?dari=${f.tanggal}&sampai=${f.tanggal}`); return }
      setF({ ...KOSONG, tanggal: f.tanggal, shift: f.shift })
      window.scrollTo({ top: 0, behavior: 'smooth' })
    } catch (e) { const t = pesan(e, 'Laporan gagal disimpan'); setSalah(t); showError(t) } finally { setSimpan(false) }
  }
  const tombol = <>
    <button type="button" className="btn-primary disabled:opacity-50" disabled={simpan} onClick={() => kirim(false)}>{simpan ? 'Menyimpan...' : 'Simpan laporan'}</button>
    {!id && <button type="button" className="btn-secondary disabled:opacity-50" disabled={simpan} onClick={() => kirim(true)}>Simpan, isi mesin berikutnya</button>}
  </>

  return (
    <div className="space-y-4 p-4 sm:p-6">
      <PageHeader eyebrow="PRODUKSI · LAPORAN HARIAN" title={id ? 'Ubah Laporan Harian Produksi' : 'Isi Laporan Harian Produksi'} subtitle="Satu isian untuk satu mesin, satu produk, satu shift."
        actions={<Link className="btn-secondary" to={`${HALAMAN}?dari=${f.tanggal}&sampai=${f.tanggal}`}>Lihat laporan</Link>} />

      <Kotak judul="Umum">
        <div className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4">
          <Isi label="Tanggal"><input type="date" className={ISI} max={hariIni()} value={f.tanggal} onChange={(e) => setel({ tanggal: e.target.value })} /></Isi>
          <Isi label="Shift"><select className={ISI} value={f.shift} onChange={(e) => setel({ shift: Number(e.target.value) })}><option value={1}>1 (07.00 - 15.00)</option><option value={2}>2 (15.00 - 23.00)</option><option value={3}>3 (23.00 - 07.00)</option></select></Isi>
          <Isi label="Mesin"><select className={ISI} value={f.machine_id ?? ''} onChange={(e) => setel({ machine_id: e.target.value ? Number(e.target.value) : null, batch_id: null })}><option value="">Pilih mesin</option>{p.mesin.map((m) => <option key={m.id} value={m.id}>{m.nama}</option>)}</select></Isi>
          <Isi label="SPK / batch (boleh kosong)"><select className={ISI} value={f.batch_id ?? ''} onChange={(e) => pilihSpk(e.target.value ? Number(e.target.value) : null)}><option value="">Tanpa SPK</option>{spk.map((s) => <option key={s.id} value={s.id}>{s.nomor}{s.batch && s.batch !== s.nomor ? ` (${s.batch})` : ''}</option>)}</select></Isi>
          <div className="sm:col-span-2"><span className="mb-1 block text-xs font-medium text-gray-600 dark:text-gray-300">Produk</span>
            <SearchableSelect options={p.produk.map((x) => ({ id: x.id, code: x.kode, name: x.nama }))} value={f.product_id} placeholder="Pilih produk" onChange={(v) => setel({ product_id: v ? Number(v) : null, batch_id: null })} />
            {standar && !adaBom && <span className="mt-1 block text-xs text-amber-700 dark:text-amber-400">Produk ini belum punya BOM. Laporan tetap bisa disimpan, waste terisi setelah BOM-nya ada.</span>}</div>
          <Isi label="Nama operator"><input className={ISI} value={f.operator} onChange={(e) => setel({ operator: e.target.value })} /></Isi>
          <Isi label="Nama MTC"><input className={ISI} value={f.mtc} onChange={(e) => setel({ mtc: e.target.value })} /></Isi>
        </div>
      </Kotak>

      <Kotak judul={`Output (${uom})`}>
        <div className="grid grid-cols-2 gap-4 p-4 lg:grid-cols-4">
          {OUTPUT.map((o) => <Isi key={o.kode} label={o.label}><NumberInput className={`${ISI} text-right`} min={0} decimals={2} value={f[o.kode]} onChange={(e) => setel({ [o.kode]: e.target.value })} /></Isi>)}
        </div>
        <p className="px-4 pb-4 text-xs text-gray-500 dark:text-gray-400">Setting pack: kemasan kosong yang terpakai saat setting mesin, tanpa kain.</p>
      </Kotak>

      <Kotak judul="Konsumsi bahan">
        <div className="overflow-x-auto"><table className="min-w-full">
          <thead><tr><th className={TH}>Kelompok</th><th className={TH}>Konsumsi</th><th className={TH}>Satuan</th><th className={`${TH} text-right`}>Menurut BOM</th><th className={`${TH} text-right`}>Waste</th><th className={`${TH} text-right`}>Waste (%)</th></tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {KELOMPOK.map((k) => {
              const s = standar?.[k.kode]
              const w = hitungWaste(f.konsumsi[k.kode], s?.per_pack ?? null, n(f.grade_a))
              return <tr key={k.kode}>
                <td className={`${TD} min-w-[120px]`}>{k.label}{s && s.bahan.length > 0 && k.kode !== 'ingredient' && <div className="text-xs text-gray-500 dark:text-gray-400">{s.bahan.join(', ')}</div>}
                  {s && adaBom && s.per_pack === null && <div className="text-xs text-amber-700 dark:text-amber-400">{s.bahan.length ? 'Satuan di BOM bercampur, waste tidak bisa dihitung' : 'Tidak ada di BOM'}</div>}</td>
                <td className={TD}><NumberInput aria-label={`Konsumsi ${k.label}`} className={`${ISI} min-w-[110px] text-right`} min={0} decimals={3} value={f.konsumsi[k.kode]} onChange={(e) => setel({ konsumsi: { ...f.konsumsi, [k.kode]: e.target.value } })} /></td>
                <td className={TD}>{(s?.satuan || (k.kode === 'packaging' ? 'PCS' : 'KG')).toLowerCase()}</td>
                <td className={`${TD} text-right tabular-nums`}>{angka(w.kebutuhan, 2)}</td>
                <td className={`${TD} text-right tabular-nums`}>{angka(w.waste, 2)}</td>
                <td className={`${TD} text-right font-semibold tabular-nums ${w.persen !== null && w.persen > p.batas_waste ? 'text-red-600 dark:text-red-400' : ''}`}>{persen(w.persen)}</td>
              </tr>
            })}
          </tbody></table></div>
        <p className="px-4 py-3 text-xs text-gray-500 dark:text-gray-400">Waste dihitung dari Grade A × BOM. Merah = di atas {angka(p.batas_waste)}%. Packaging hanya kemasan utama; stiker, karton, dan isolasi tidak dihitung.</p>
      </Kotak>

      <Kotak judul="Trouble" aksi={<button type="button" className="btn-secondary" onClick={() => setel({ trouble: [...f.trouble, { awal: '', akhir: '', issue: '', bagian: '' }] })}>Tambah trouble</button>}>
        <div className="overflow-x-auto"><table className="min-w-full">
          <thead><tr><th className={TH}>Awal</th><th className={TH}>Akhir</th><th className={`${TH} text-right`}>Total menit</th><th className={TH}>Issue</th><th className={TH}>PIC (bagian)</th><th className={TH}><span className="sr-only">Hapus</span></th></tr></thead>
          <tbody>
            {!f.trouble.length && <Kosong kolom={6}>Tidak ada trouble di shift ini</Kosong>}
            {f.trouble.map((t, i) => <tr key={i}>
              <td className={TD}><input type="time" aria-label="Jam awal" className={`${ISI} min-w-[110px]`} value={t.awal} onChange={(e) => ubahTrouble(i, { awal: e.target.value })} /></td>
              <td className={TD}><input type="time" aria-label="Jam akhir" className={`${ISI} min-w-[110px]`} value={t.akhir} onChange={(e) => ubahTrouble(i, { akhir: e.target.value })} /></td>
              <td className={`${TD} text-right tabular-nums`}>{angka(menit(t.awal, t.akhir))}</td>
              <td className={TD}><input aria-label="Issue" maxLength={300} className={`${ISI} min-w-[200px]`} value={t.issue} onChange={(e) => ubahTrouble(i, { issue: e.target.value })} /></td>
              <td className={TD}><select aria-label="PIC bagian" className={`${ISI} min-w-[140px]`} value={t.bagian} onChange={(e) => ubahTrouble(i, { bagian: e.target.value })}><option value="">Pilih bagian</option>{p.bagian.map((b) => <option key={b}>{b}</option>)}</select></td>
              <td className={TD}><button type="button" className="text-sm text-red-600 hover:underline dark:text-red-400" onClick={() => setel({ trouble: f.trouble.filter((_, k) => k !== i) })}>Hapus</button></td>
            </tr>)}
          </tbody>
          {f.trouble.length > 0 && <tfoot><tr className="border-t border-gray-300 font-semibold dark:border-gray-600"><td className={TD} colSpan={2}>Jumlah</td><td className={`${TD} text-right tabular-nums`}>{angka(total)}</td><td colSpan={3} /></tr></tfoot>}
        </table></div>
      </Kotak>

      <Kotak judul="Catatan"><div className="p-4"><textarea aria-label="Catatan" rows={2} className={ISI} value={f.catatan} onChange={(e) => setel({ catatan: e.target.value })} /></div></Kotak>
      {salah && <p role="alert" className="rounded-md bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-900/30 dark:text-red-300">{salah}</p>}
      <div className="flex flex-wrap items-center gap-2">{tombol}<span className="text-xs text-gray-500 dark:text-gray-400">Laporan ini tidak mengubah stok maupun jurnal.</span></div>
    </div>
  )
}
