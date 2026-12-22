import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import axiosInstance from '../../../utils/axiosConfig'
import { PageHeader } from '../../../components/ui/PageKit'
import NumberInput from '../../../components/ui/NumberInput'
import { Skeleton } from '../../../components/ui/Skeleton'
import { AccessibleModal, confirmDialog, showError, showSuccess } from '../../../components/ui'
import PilihLot, { isiTerlama, type InfoLot, type Lot } from './PilihLot'
import { API, ISI, Isi, Kosong, Kotak, TD, TH, angka, bulat4, hariIni, n, persen, pesan, useAmbil, type SpkDetail } from './kit'

interface BahanAcuan { bom_key: string; material_id: number | null; product_id: number | null; nama: string; uom: string; teoritis: number; saran: number; larutan: boolean; sudah_dicatat: number; sumber: string; lots: Lot[] }
interface BarisIsi { material_id: number | null; product_id: number | null; nama: string; uom: string; bom_key: string | null; aktual: string | number; lots: Lot[]; manual?: boolean }
interface Barang { material_id: number | null; product_id: number | null; nama: string; kode: string; uom: string }

const jumlahLot = (l: Lot[]) => bulat4(l.reduce((t, x) => t + n(x.qty), 0))

function PilihBarang({ judul, onPilih, onTutup }: { judul: string; onPilih: (b: Barang) => void; onTutup: () => void }) {
  const [q, setQ] = useState('')
  const [tunda, setTunda] = useState('')
  useEffect(() => { const t = setTimeout(() => setTunda(q), 300); return () => clearTimeout(t) }, [q])
  const { data } = useAmbil<{ barang: Barang[] }>('/barang', { q: tunda })
  return (
    <AccessibleModal isOpen onClose={onTutup} size="lg" title={judul}>
      <input autoFocus type="search" aria-label="Cari bahan" className={`${ISI} mb-2`} placeholder="Cari nama atau kode bahan" value={q} onChange={(e) => setQ(e.target.value)} />
      <ul className="max-h-80 divide-y divide-gray-100 overflow-y-auto dark:divide-gray-700">
        {data?.barang.length === 0 && <li className="py-6 text-center text-sm text-gray-500">Tidak ditemukan</li>}
        {data?.barang.map((b) => <li key={`${b.material_id}-${b.product_id}`}><button type="button" className="w-full px-2 py-2 text-left text-sm text-gray-800 hover:bg-gray-50 dark:text-gray-200 dark:hover:bg-gray-700" onClick={() => onPilih(b)}>{b.nama}<span className="block text-xs text-gray-500">{b.kode} · {b.uom}</span></button></li>)}
      </ul>
    </AccessibleModal>
  )
}

export default function TutupBatch() {
  const { id } = useParams()
  const buka = useNavigate()
  const { data: d } = useAmbil<SpkDetail>(`/${id}`)
  const { data: acuan } = useAmbil<{ bom_number: string | null; bahan: BahanAcuan[]; draft: BarisIsi[] | null }>(`/${id}/konsumsi`)
  const [baris, setBaris] = useState<BarisIsi[]>([])
  const [tanggal, setTanggal] = useState(hariIni())
  const [lot, setLot] = useState<number | null>(null)
  const [ganti, setGanti] = useState<number | 'baru' | null>(null)
  const [kirim, setKirim] = useState(false)

  useEffect(() => {
    if (!acuan) return
    const dariBom = acuan.bahan.map((b): BarisIsi => ({ material_id: b.material_id, product_id: b.product_id, nama: b.nama, uom: b.uom, bom_key: b.bom_key, aktual: b.saran, lots: b.lots }))
    const draft = acuan.draft
    // BOM bisa bertambah sesudah draft disimpan; barisnya tetap harus muncul.
    setBaris(draft?.length ? [...draft.map((x) => ({ ...x, lots: x.lots || [], manual: true })), ...dariBom.filter((b) => !draft.some((x) => x.bom_key === b.bom_key))] : dariBom)
  }, [acuan])

  const dev = d ? d.jenis !== 'produksi' : false
  const info = (b: BarisIsi) => acuan?.bahan.find((x) => x.bom_key === b.bom_key)
  const sudah = (b: BarisIsi) => { const i = info(b); return i && i.material_id === b.material_id && i.product_id === b.product_id ? i.sudah_dicatat : 0 }
  const butuh = (b: BarisIsi) => bulat4(n(b.aktual) - sudah(b))
  const teoritis = (b: BarisIsi) => (dev ? 0 : info(b)?.teoritis || 0)
  const pas = (b: BarisIsi) => jumlahLot(b.lots) === Math.max(butuh(b), 0)
  const ubah = (i: number, p: Partial<BarisIsi>) => setBaris((l) => l.map((b, k) => (k === i ? { ...b, ...p } : b)))

  /** Lot diusulkan ulang dari yang terlama, kecuali sudah dipilih sendiri. */
  const usulkan = async (i: number) => {
    const b = baris[i]
    if (pas(b) || b.manual || butuh(b) <= 0) { if (butuh(b) <= 0 && b.lots.length) ubah(i, { lots: [] }); return }
    try {
      const r = (await axiosInstance.get(`${API}/lot`, { params: { material_id: b.material_id || undefined, product_id: b.product_id || undefined }, diam: true })).data as InfoLot
      setBaris((l) => l.map((x, k) => (k === i && x.aktual === b.aktual && !x.manual ? { ...x, lots: isiTerlama(r.lots, butuh(b)) } : x)))
    } catch { /* tombol lot tetap bisa dipakai */ }
  }

  const badan = () => baris.map(({ manual: _m, ...b }) => b)
  const simpan = async () => {
    setKirim(true)
    try { await axiosInstance.put(`${API}/${id}/konsumsi`, { bahan: badan() }); showSuccess('Tersimpan sementara, stok belum dipotong') } catch (e) { showError(pesan(e, 'Gagal disimpan')) } finally { setKirim(false) }
  }
  const tutup = async (abaikan = false): Promise<void> => {
    setKirim(true)
    try {
      await axiosInstance.post(`${API}/${id}/tutup`, { tanggal, bahan: badan(), abaikan_toleransi: abaikan }, { timeout: 60000 })
      showSuccess('Batch ditutup')
      buka('/app/production/spk')
    } catch (e: any) {
      if (e?.response?.data?.kode === 'toleransi') {
        if (await confirmDialog(`${e.response.data.error} Tetap tutup batch?`, { title: 'Hasil di luar toleransi', confirmText: 'Tetap tutup', cancelText: 'Periksa lagi' })) return await tutup(true)
      } else showError(pesan(e, 'Batch gagal ditutup'))
    } finally { setKirim(false) }
  }

  if (!d || !acuan) return <div className="space-y-4 p-6"><Skeleton className="h-10 w-72" /><Skeleton className="h-72 w-full" /></div>
  if (d.status === 'tutup') return <div className="p-6"><p className="mb-3 text-sm text-gray-700 dark:text-gray-200">Batch {d.nomor_spk} sudah ditutup.</p><Link className="btn-secondary" to="/app/production/spk">Daftar SPK</Link></div>
  const belumLot = baris.filter((b) => !pas(b)).length
  const aktif = lot !== null ? baris[lot] : null

  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow={`PRODUKSI · ${d.nomor_spk} · BATCH ${d.batch_number || '-'}`} title="Tutup batch dan konsumsi"
        subtitle={`${d.product_name} · ${angka(d.fg)} dari ${angka(d.target)} ${d.uom}${d.target ? ` (${persen((d.fg / d.target) * 100)})` : ''}`}
        actions={<><Link className="btn-secondary" to={`/app/production/spk/${id}/hasil`}>Kembali ke hasil</Link>
          <button type="button" className="btn-secondary disabled:opacity-50" disabled={kirim} onClick={simpan}>Simpan sementara</button>
          <button type="button" className="btn-primary disabled:opacity-50" disabled={kirim || belumLot > 0 || !baris.length} onClick={() => tutup()}>{kirim ? 'Memproses...' : 'Tutup batch'}</button></>} />
      {!acuan.bom_number && !dev && <p role="alert" className="rounded-md bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-900/30 dark:text-red-300">Produk ini belum punya BOM aktif, jadi pemakaian teoritisnya tidak bisa dihitung.</p>}
      <Kotak judul={`Pemakaian bahan${acuan.bom_number ? `, ${acuan.bom_number}` : ''}`} aksi={
        <div className="flex items-center gap-2"><label className="flex items-center gap-2 text-sm text-gray-600 dark:text-gray-300">Tanggal tutup<input type="date" className={`${ISI} !w-40`} max={hariIni()} value={tanggal} onChange={(e) => setTanggal(e.target.value)} /></label>
          <button type="button" className="btn-secondary" onClick={() => setGanti('baru')}>Tambah bahan</button></div>}>
        <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH}>Bahan</th><th className={`${TH} text-right`}>Teoritis</th><th className={`${TH} text-right`}>Aktual</th><th className={TH}>Satuan</th><th className={`${TH} text-right`}>Waste</th><th className={`${TH} text-right`}>Waste %</th><th className={TH}>Nomor lot</th><th /></tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {baris.length === 0 && <Kosong kolom={8}>Belum ada bahan. Pilih Tambah bahan.</Kosong>}
            {baris.map((b, i) => {
              const t = teoritis(b), w = b.bom_key && !dev ? bulat4(n(b.aktual) - t) : null
              const p = w !== null && t ? (w / t) * 100 : null
              const merah = p !== null && p > d.batas_waste
              const acu = info(b)
              return (
                <tr key={`${b.bom_key || 'x'}-${b.material_id}-${b.product_id}`} className="align-top">
                  <td className={`${TD} min-w-[220px]`}>{b.nama}<div className="text-xs text-gray-500">{b.bom_key ? (acu && (acu.material_id !== b.material_id || acu.product_id !== b.product_id) ? `Pengganti ${acu.nama}` : acu?.larutan ? 'Larutan, satu tangki penuh' : acu?.sumber) : 'Tambahan di luar BOM'}{sudah(b) > 0 && `. Sudah dicatat akhir bulan ${angka(sudah(b))}`}</div></td>
                  <td className={`${TD} pt-4 text-right tabular-nums`}>{b.bom_key && !dev ? angka(t) : '-'}</td>
                  <td className={TD}><NumberInput aria-label={`Aktual ${b.nama}`} className={`${ISI} ml-auto block !w-32 text-right`} min={0} decimals={4} value={b.aktual} onChange={(e) => ubah(i, { aktual: e.target.value })} onBlur={() => usulkan(i)} /></td>
                  <td className={`${TD} pt-4`}>{b.uom}</td>
                  <td className={`${TD} pt-4 text-right tabular-nums ${merah ? 'font-semibold text-red-600 dark:text-red-400' : ''}`}>{angka(w)}</td>
                  <td className={`${TD} pt-4 text-right tabular-nums ${merah ? 'font-semibold text-red-600 dark:text-red-400' : ''}`}>{persen(p)}</td>
                  <td className={`${TD} min-w-[190px]`}><button type="button" className={`${ISI} text-left ${pas(b) ? '' : '!border-red-500'}`} onClick={() => setLot(i)}>{b.lots.length ? b.lots.map((l) => <span key={`${l.location_id}|${l.lot}`} className="block">{l.lot} <span className="text-gray-500">({angka(l.qty)})</span></span>) : butuh(b) > 0 ? 'Pilih lot' : 'Tidak dipakai'}</button>
                    {!pas(b) && <span className="text-xs text-red-600 dark:text-red-400">{b.lots.length ? `Jumlah lot ${angka(jumlahLot(b.lots))}, seharusnya ${angka(butuh(b))}` : 'Lot belum dipilih'}</span>}</td>
                  <td className={`${TD} whitespace-nowrap pt-4`}>{sudah(b) === 0 && (b.bom_key && !dev ? <button type="button" className="font-medium text-primary-700 hover:underline dark:text-primary-400" onClick={() => setGanti(i)}>Ganti</button> : <button type="button" className="text-red-600 hover:underline dark:text-red-400" onClick={() => setBaris((l) => l.filter((_, k) => k !== i))}>Hapus</button>)}</td>
                </tr>)
            })}
          </tbody></table></div>
      </Kotak>
      {belumLot > 0 && <p className="text-sm text-red-600 dark:text-red-400">{belumLot} bahan belum lengkap lotnya. Batch bisa ditutup setelah semuanya pas.</p>}
      <Kotak judul="Ke mana biayanya">
        <dl className="grid gap-x-8 gap-y-3 p-4 text-sm sm:grid-cols-3">
          {(dev ? [['Seluruh bahan', `Biaya R&D (${d.jenis_nama})`]] : [['Pemakaian sesuai teoritis', d.fg > 0 ? 'Harga pokok barang jadi' : 'Beban waste, karena tidak ada barang jadi'], ['Waste (aktual di atas teoritis)', 'Beban waste produksi'], ['Tambahan di luar BOM', d.fg > 0 ? 'Harga pokok barang jadi' : 'Beban waste']]).map(([a, b]) => <div key={a}><dt className="text-gray-500 dark:text-gray-400">{a}</dt><dd className="font-medium text-gray-900 dark:text-white">{b}</dd></div>)}
        </dl>
      </Kotak>
      {aktif && <PilihLot barang={aktif} nama={aktif.nama} butuh={Math.max(butuh(aktif), 0)} awal={pas(aktif) || aktif.manual ? aktif.lots : []} onTutup={() => setLot(null)}
        onPakai={(lots) => { ubah(lot!, { lots, aktual: bulat4(jumlahLot(lots) + sudah(aktif)), manual: true }); setLot(null) }} />}
      {ganti !== null && <PilihBarang judul={ganti === 'baru' ? 'Tambah bahan' : `Ganti ${baris[ganti].nama}`} onTutup={() => setGanti(null)} onPilih={(b) => {
        if (baris.some((x, k) => k !== ganti && x.material_id === b.material_id && x.product_id === b.product_id)) { showError(`${b.nama} sudah ada di daftar`); return }
        const isi = { material_id: b.material_id, product_id: b.product_id, nama: b.nama, uom: b.uom, lots: [], manual: false }
        if (ganti === 'baru') setBaris((l) => [...l, { ...isi, bom_key: null, aktual: '' }])
        else ubah(ganti, { ...isi, aktual: '' })
        setGanti(null)
      }} />}
    </div>
  )
}
