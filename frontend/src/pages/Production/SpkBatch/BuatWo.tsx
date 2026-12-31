import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import axiosInstance from '../../../utils/axiosConfig'
import { PageHeader } from '../../../components/ui/PageKit'
import NumberInput from '../../../components/ui/NumberInput'
import { confirmDialog, showError, showSuccess } from '../../../components/ui'
import type { Setelan } from './SetelanProduksi'
import type { SpkIndukDetail } from './spkKit'
import { API, Baris, ISI, Isi, Kosong, Kotak, TD, TH, angka, hariIni, n, pesan, useAmbil } from './kit'

interface Hitungan {
  isi_karton: number | null; uom: string; volume_tangki: number | null; tangki: string | null; larutan_per_karton: number | null
  karton_dari_tangki: number | null; karton_per_batch: number; jumlah_spk: number; total_karton: number; total_fg: number
  selisih_pesanan: number; spk: { nomor_spk: string; karton: number; target: number; tanggal: string }[]
}
export default function BuatWo() {
  const { id } = useParams()
  const buka = useNavigate()
  const { data: spk } = useAmbil<SpkIndukDetail>(`/spk/${id}`)
  const { data: setelan } = useAmbil<Setelan>('/setelan')
  const [f, setF] = useState({ quantity: '' as string | number, machine_id: '' as number | string, mulai: '', karton_per_batch: '' as string | number })
  const [baris, setBaris] = useState<{ karton?: string | number; tanggal?: string }[] | null>(null)
  const [h, setH] = useState<Hitungan | null>(null)
  const [galat, setGalat] = useState('')
  const [simpan, setSimpan] = useState(false)
  const giliran = useRef(0)
  useEffect(() => {
    if (spk) setF((l) => ({ ...l, quantity: spk.sisa_wo || '', machine_id: spk.machine_id || '', mulai: spk.mulai && spk.mulai > hariIni() ? spk.mulai : hariIni() }))
  }, [spk])

  const ubah = (d: Partial<typeof f>) => { setF((l) => ({ ...l, ...d })); setBaris(null) }
  const dev = !!spk && spk.jenis !== 'produksi'

  const badan = (mode: string) => ({
    ...f, work_order_id: Number(id), quantity: n(f.quantity) || null, mode, karton_per_batch: f.karton_per_batch || null,
    baris: baris?.map((b) => ({ karton: b.karton === '' ? null : b.karton, tanggal: b.tanggal })),
  })
  const siap = !!spk && !!f.machine_id && !!f.mulai && (dev || n(f.quantity) > 0)
  const kunci = JSON.stringify(badan('simulasi'))
  useEffect(() => {
    const ini = ++giliran.current
    setGalat('')
    if (!siap) { setH(null); return }
    const t = setTimeout(async () => {
      try {
        const r = await axiosInstance.post(API, JSON.parse(kunci), { diam: true })
        if (ini === giliran.current) setH(r.data)
      } catch (e) {
        if (ini === giliran.current) { setH(null); setGalat(pesan(e, 'Hitungan WO gagal dimuat')) }
      }
    }, 350)
    return () => clearTimeout(t)
  }, [kunci, siap])

  // Begitu satu baris disentuh, seluruh baris dikunci ke yang tampil di layar.
  const ubahBaris = (i: number, d: { karton?: string | number; tanggal?: string }) =>
    setBaris((baris || h!.spk.map((s) => ({ karton: s.karton, tanggal: s.tanggal }))).map((b, k) => (k === i ? { ...b, ...d } : b)))

  const kirim = async (mode: 'draft' | 'terbit') => {
    if (mode === 'terbit' && !(await confirmDialog(`${h!.jumlah_spk} WO akan terbit dan langsung bisa diisi produksi.`, { title: 'Terbitkan WO', confirmText: 'Terbitkan', cancelText: 'Kembali', danger: false }))) return
    setSimpan(true)
    try {
      const r = await axiosInstance.post(API, badan(mode))
      showSuccess(mode === 'terbit' ? `${r.data.jumlah_spk} WO terbit` : `${r.data.jumlah_spk} WO tersimpan sebagai draft`)
      buka(`/app/production/spk/${id}`)
    } catch (e) {
      showError(pesan(e, 'WO gagal disimpan'))
    } finally {
      setSimpan(false)
    }
  }

  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow={`PRODUKSI · ${spk?.nomor || 'SPK'}`} title="Buat WO" subtitle={spk ? `${spk.product_name}. Satu WO untuk satu batch.` : undefined}
        actions={<>
          <Link className="btn-secondary" to={`/app/production/spk/${id}`}>Kembali ke SPK</Link>
          <button type="button" className="btn-secondary disabled:opacity-50" disabled={!h || simpan} onClick={() => kirim('draft')}>Simpan draft</button>
          <button type="button" className="btn-primary disabled:opacity-50" disabled={!h || simpan} onClick={() => kirim('terbit')}>{h ? `Terbitkan ${h.jumlah_spk} WO` : 'Terbitkan WO'}</button>
        </>} />
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <Kotak judul="Isi SPK yang dikerjakan">
            <div className="grid gap-4 p-4 sm:grid-cols-2">
              {!dev && <Isi label={`Jumlah${spk ? ` (${spk.uom})` : ''}`} bantu={spk ? `Belum punya WO: ${angka(spk.sisa_wo)} dari ${angka(spk.quantity)} ${spk.uom}` : undefined}><NumberInput aria-label="Jumlah" className={ISI} min={0} decimals={2} value={f.quantity} onChange={(e) => ubah({ quantity: e.target.value })} /></Isi>}
              <Isi label="Mesin"><select aria-label="Mesin" className={ISI} value={f.machine_id} onChange={(e) => ubah({ machine_id: Number(e.target.value) || '' })}><option value="">Pilih mesin</option>{(setelan?.mesin || []).map((m) => <option key={m.id} value={m.id}>{m.nama}</option>)}</select></Isi>
              <Isi label="Mulai WO pertama" bantu="WO berikutnya satu per hari kerja, bisa diubah di tabel"><input type="date" className={ISI} value={f.mulai} onChange={(e) => ubah({ mulai: e.target.value })} /></Isi>
            </div>
          </Kotak>
        </div>
        <Kotak judul="Ukuran batch">
          <div className="p-4">
            <Baris label="Volume tangki">{h?.volume_tangki ? `${angka(h.volume_tangki)} L` : 'Belum diisi'}</Baris>
            <Baris label="Larutan per karton">{h?.larutan_per_karton ? `${angka(h.larutan_per_karton, 6)} L` : 'Belum diisi'}</Baris>
            <Isi className="my-2" label="Ukuran batch (karton)" bantu={h?.karton_dari_tangki && h.volume_tangki && h.larutan_per_karton ? `${angka(h.volume_tangki)} / ${angka(h.larutan_per_karton, 6)} = ${angka(h.volume_tangki / h.larutan_per_karton, 1)}, dibulatkan ke bawah. Boleh diubah.` : 'Terisi otomatis kalau tangki dan larutan sudah disetel.'}>
              <NumberInput className={ISI} min={0} decimals={0} disabled={dev} placeholder={h?.karton_dari_tangki ? String(h.karton_dari_tangki) : ''} value={f.karton_per_batch} onChange={(e) => ubah({ karton_per_batch: e.target.value })} />
            </Isi>
            {!dev && h && <Baris label="Setara">{angka(h.karton_per_batch)} karton x {angka(h.isi_karton)} {h.uom}</Baris>}
            <Baris label="Larutan dipakai">{h?.volume_tangki ? `${angka(h.volume_tangki)} L, satu tangki penuh` : '-'}</Baris>
          </div>
        </Kotak>
      </div>
      {galat && <p role="alert" className="rounded-md bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-900/30 dark:text-red-300">{galat}</p>}
      <Kotak judul="WO yang akan terbit" aksi={h && !dev ? <span className="text-xs text-gray-500 dark:text-gray-400">{h.selisih_pesanan >= 0 ? 'Lebih' : 'Kurang'} {angka(Math.abs(h.selisih_pesanan))} {h.uom} dari sisa SPK</span> : undefined}>
        <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH}>Nomor WO</th><th className={`${TH} text-right`}>Karton</th><th className={`${TH} text-right`}>Target FG</th><th className={TH}>Rencana mulai</th><th className={TH}>Nomor batch</th></tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {!h && <Kosong kolom={5}>{galat ? 'Belum bisa dihitung' : 'Lengkapi jumlah dan mesin untuk melihat WO-nya'}</Kosong>}
            {h?.spk.map((s, i) => (
              <tr key={s.nomor_spk}>
                <td className={`${TD} font-medium`}>{s.nomor_spk}</td>
                <td className={`${TD} text-right`}>{dev ? '-' : <NumberInput aria-label={`Karton ${s.nomor_spk}`} className={`${ISI} ml-auto block !w-24 text-right`} min={1} decimals={0} value={baris?.[i]?.karton ?? s.karton} onChange={(e) => ubahBaris(i, { karton: e.target.value })} />}</td>
                <td className={`${TD} text-right tabular-nums`}>{angka(s.target)} {h.uom}</td>
                <td className={TD}><input type="date" aria-label={`Tanggal ${s.nomor_spk}`} className={`${ISI} !w-40`} value={baris?.[i]?.tanggal ?? s.tanggal} onChange={(e) => e.target.value && ubahBaris(i, { tanggal: e.target.value })} /></td>
                <td className={`${TD} text-gray-500`}>Diisi produksi</td>
              </tr>
            ))}
          </tbody>
          {h && <tfoot className="bg-gray-50 dark:bg-gray-900"><tr><td className={`${TD} font-semibold`}>{h.jumlah_spk} WO</td><td className={`${TD} text-right font-semibold tabular-nums`}>{angka(h.total_karton)}</td><td className={`${TD} text-right font-semibold tabular-nums`}>{angka(h.total_fg)} {h.uom}</td><td colSpan={2} /></tr></tfoot>}
        </table></div>
      </Kotak>
    </div>
  )
}
