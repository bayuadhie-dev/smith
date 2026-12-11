/**
 * Lembar Lembar Batch Record - susunannya mengikuti kertas MBR-IDM-01:
 *
 *   kepala        Tanggal Pembuatan · BASE CODE · NO. MIXER · JUMLAH · NO. BATCH
 *   LINE CLEARANCE   4 baris, Dilakukan Oleh / Diverifikasi Oleh
 *   FORMULASI        No · Nama (Unit) · %(v/v) · Jumlah · Penimbangan ·
 *                    Batch Number · Ditimbang Oleh · Diperiksa Oleh · Spesifikasi
 *   PENAMBAHAN       kalau pH/IR di luar spesifikasi
 *   PROSEDUR         langkah, parameter, MULAI, SELESAI
 *   pengecekan wangi premiks
 *
 * Catatan proses: menyimpan lembar ini tidak menggerakkan stok apa pun.
 * Yang memotong stok tetap Pemakaian Barang, sekali, setelah pengemasan
 * sekunder (keputusan pemilik 2026-12-11).
 */
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import axiosInstance from '../../utils/axiosConfig'
import { PageHeader, Panel } from '../../components/ui/PageKit'
import { confirmDialog, showError, showSuccess } from '../../components/ui'
import { DetailSkeleton } from '../../components/ui/Skeleton'
import NumberInput from '../../components/ui/NumberInput'
import { STATUS_LEMBAR } from './BatchRecordSheetList'

interface Item {
  id: number; line_number: number; item_code: string | null; item_name: string
  percentage: number | null; quantity_std: number | null; quantity_weighed: number | null
  uom: string | null; selisih: number | null
  material_batch_number: string | null; weighed_by: string | null; checked_by: string | null
}
interface Step {
  id: number; line_number: number; text: string; parameter: string | null
  done: boolean; done_by: string | null; verified_by: string | null
  started_at: string | null; finished_at: string | null
}

const angka = (n: number | null | undefined, d = 3) =>
  n === null || n === undefined ? '' : n.toLocaleString('id-ID', { maximumFractionDigits: d })

export default function BatchRecordSheetPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const baru = id === 'baru'

  const [master, setMaster] = useState<any[]>([])
  const [mbrId, setMbrId] = useState('')
  const [tanggal, setTanggal] = useState(new Date().toISOString().slice(0, 10))
  const [ukuran, setUkuran] = useState('')
  // Identitas lembarnya. Nomor batch inilah yang menyambungkan lembar mixing
  // dengan lembar kemasan untuk bets yang sama, jadi diminta di muka.
  const [nomorBatch, setNomorBatch] = useState('')

  const [r, setR] = useState<any>(null)
  const [items, setItems] = useState<Item[]>([])
  const [steps, setSteps] = useState<Step[]>([])
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!baru) return
    axiosInstance.get('/api/batch-records/master')
      .then((x) => setMaster(x.data.master || []))
      .catch(() => showError('Daftar MBR gagal dimuat'))
  }, [baru])

  const muat = () => {
    if (baru) return
    axiosInstance.get(`/api/batch-records/${id}`)
      .then((x) => {
        setR(x.data)
        setItems(x.data.items || [])
        setSteps([...(x.data.clearance || []), ...(x.data.procedure || [])])
      })
      .catch(() => showError('Lembar batch record gagal dimuat'))
  }
  useEffect(muat, [id]) // eslint-disable-line react-hooks/exhaustive-deps

  const mbrDipilih = useMemo(() => master.find((m) => String(m.id) === mbrId), [master, mbrId])
  const clearance = steps.filter((s) => (r?.clearance || []).some((c: Step) => c.id === s.id))
  const procedure = steps.filter((s) => (r?.procedure || []).some((c: Step) => c.id === s.id))
  const terkunci = r && r.status !== 'draft'

  const terbitkan = async () => {
    if (!mbrId) return showError('Pilih MBR-nya dulu')
    if (!nomorBatch.trim()) return showError('Nomor batch wajib diisi')
    setBusy(true)
    try {
      const x = await axiosInstance.post('/api/batch-records', {
        mbr_id: Number(mbrId), made_on: tanggal,
        batch_number: nomorBatch.trim(),
        batch_size: ukuran ? Number(ukuran) : undefined,
      })
      showSuccess(`${x.data.record_number} diterbitkan`)
      navigate(`/app/production/batch-records/lembar/${x.data.id}`)
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Lembar gagal diterbitkan')
    } finally { setBusy(false) }
  }

  const simpan = async () => {
    setBusy(true)
    try {
      const x = await axiosInstance.put(`/api/batch-records/${id}`, {
        batch_number: r.batch_number, mixer_number: r.mixer_number,
        result_ph: r.result_ph, result_ir: r.result_ir,
        adjustment: r.adjustment, aroma_check: r.aroma_check, notes: r.notes,
        items: items.map((i) => ({
          id: i.id, quantity_weighed: i.quantity_weighed,
          material_batch_number: i.material_batch_number,
          weighed_by: i.weighed_by, checked_by: i.checked_by })),
        steps: steps.map((s) => ({
          id: s.id, done: s.done, done_by: s.done_by, verified_by: s.verified_by,
          started_at: s.started_at, finished_at: s.finished_at })),
      })
      setR(x.data); setItems(x.data.items || [])
      showSuccess('Lembar tersimpan')
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Gagal menyimpan')
    } finally { setBusy(false) }
  }

  const tutup = async () => {
    if (!(await confirmDialog('Tutup lembar ini? Setelah ditutup isinya tidak bisa diubah lagi.'))) return
    setBusy(true)
    try {
      await simpan()
      const x = await axiosInstance.post(`/api/batch-records/${id}/selesai`)
      showSuccess(x.data.message)
      muat()
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Gagal menutup lembar')
    } finally { setBusy(false) }
  }

  const ubahItem = (i: number, isi: Partial<Item>) =>
    setItems((l) => l.map((x, n) => (n === i ? { ...x, ...isi } : x)))
  const ubahStep = (sid: number, isi: Partial<Step>) =>
    setSteps((l) => l.map((x) => (x.id === sid ? { ...x, ...isi } : x)))

  const kotak = 'w-full rounded-md border border-gray-300 bg-white px-2 py-1 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white disabled:bg-gray-50 dark:disabled:bg-gray-900'
  const lbl = 'text-sm text-gray-600 dark:text-gray-300'
  const th = 'px-2 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400'

  // ── Lembar baru ───────────────────────────────────────────────────────────
  if (baru) {
    return (
      <div className="space-y-4 p-6">
        <PageHeader eyebrow="PRODUKSI · BATCH RECORD" title="Lembar Batch Record Baru"
                    subtitle="Pilih MBR-nya — jumlah tiap bahan diskalakan ke ukuran bets yang diisi" />
        <div className="fn-card max-w-2xl space-y-3 p-4">
          <div>
            <label className={lbl}>Master Batch Record (cetakannya)</label>
            <select className={kotak} value={mbrId} onChange={(e) => {
              setMbrId(e.target.value)
              const m = master.find((x) => String(x.id) === e.target.value)
              if (m && !ukuran) setUkuran(String(m.batch_size))
            }}>
              <option value="">Pilih MBR...</option>
              {master.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.code} — {m.title} (bets baku {angka(m.batch_size)} {m.batch_uom})
                </option>
              ))}
            </select>
            {master.length === 0 && (
              <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">
                Belum ada MBR.{' '}
                <Link to="/app/production/batch-records/master" className="underline">Buat cetakannya dulu</Link>.
              </p>
            )}
          </div>
          <div>
            <label className={lbl}>Nomor batch</label>
            <input className={kotak} value={nomorBatch} placeholder="mis. 2612001"
                   onChange={(e) => setNomorBatch(e.target.value)} />
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
              Identitas lembar ini. Nomor yang sama dipakai di lembar kemasan untuk bets yang sama.
            </p>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className={lbl}>Tanggal pembuatan</label>
              <input type="date" className={kotak} value={tanggal}
                     max={new Date().toISOString().slice(0, 10)}
                     onChange={(e) => setTanggal(e.target.value)} />
            </div>
            <div>
              <label className={lbl}>Jumlah (ukuran bets)</label>
              <NumberInput className={kotak} value={ukuran}
                           onChange={(e: any) => setUkuran(e.target.value)} />
              {mbrDipilih && (
                <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                  Bets baku {angka(mbrDipilih.batch_size)} {mbrDipilih.batch_uom} — ukuran lain diskalakan sendiri.
                </p>
              )}
            </div>
          </div>
          <div className="flex justify-end gap-2">
            <Link to="/app/production/batch-records/lembar"
                  className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-gray-600 dark:text-gray-200">Batal</Link>
            <button type="button" disabled={busy || !mbrId || !nomorBatch.trim()} onClick={terbitkan}
                    className="rounded-md bg-emerald-700 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-800 disabled:opacity-50">
              Terbitkan lembar
            </button>
          </div>
        </div>
      </div>
    )
  }

  if (!r) return <div className="p-6"><DetailSkeleton /></div>
  const st = STATUS_LEMBAR[r.status] || { label: r.status, cls: '' }

  return (
    <div className="space-y-4 p-6">
      <PageHeader
        eyebrow="PRODUKSI · BATCH RECORD"
        title={r.record_number}
        subtitle={`${r.title || ''}${r.mbr_code ? ` · ${r.mbr_code}` : ''}${r.base_code ? ` · ${r.base_code}` : ''}`}
        actions={<div className="flex flex-wrap items-center gap-2">
          <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${st.cls}`}>{st.label}</span>
          {!terkunci && <>
            <button type="button" disabled={busy} onClick={simpan}
                    className="rounded-md border border-gray-300 px-3 py-1.5 text-sm dark:border-gray-600 dark:text-gray-200">Simpan</button>
            <button type="button" disabled={busy} onClick={tutup}
                    className="rounded-md bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-800">Tutup lembar</button>
          </>}
        </div>} />

      <div className="fn-card grid gap-3 p-4 md:grid-cols-4">
        <label className="text-sm"><span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">Tanggal pembuatan</span>
          <input className={kotak} value={r.made_on || ''} disabled readOnly /></label>
        <label className="text-sm"><span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">No. Mixer</span>
          <input className={kotak} value={r.mixer_number || ''} disabled={terkunci}
                 onChange={(e) => setR({ ...r, mixer_number: e.target.value })} /></label>
        <label className="text-sm"><span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">Jumlah</span>
          <input className={kotak} value={`${angka(r.batch_size)} ${r.batch_uom}`} disabled readOnly /></label>
        <label className="text-sm"><span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">No. Batch</span>
          <input className={kotak} value={r.batch_number || ''} disabled={terkunci}
                 onChange={(e) => setR({ ...r, batch_number: e.target.value })} /></label>
      </div>

      <Panel title="Line Clearance">
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead><tr>
              <th className={`${th} w-10`}></th><th className={th}>Pemeriksaan</th>
              <th className={`${th} w-44`}>Dilakukan Oleh</th><th className={`${th} w-44`}>Diverifikasi Oleh</th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {clearance.map((s) => (
                <tr key={s.id}>
                  <td className="px-2 py-2 text-center">
                    <input type="checkbox" checked={s.done} disabled={terkunci}
                           onChange={(e) => ubahStep(s.id, { done: e.target.checked })}
                           className="h-4 w-4 rounded border-gray-300 text-emerald-600" />
                  </td>
                  <td className="px-2 py-2 text-gray-800 dark:text-gray-200">{s.text}</td>
                  <td className="px-2 py-2"><input className={kotak} value={s.done_by || ''} disabled={terkunci}
                        onChange={(e) => ubahStep(s.id, { done_by: e.target.value })} /></td>
                  <td className="px-2 py-2"><input className={kotak} value={s.verified_by || ''} disabled={terkunci}
                        onChange={(e) => ubahStep(s.id, { verified_by: e.target.value })} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      <Panel title={`Formulasi${r.spec_text ? ` — ${r.spec_text}` : ''}`}>
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead><tr>
              <th className={`${th} w-10 text-right`}>No</th>
              <th className={th}>Nama Barang</th>
              <th className={`${th} text-right`}>%(v/v)</th>
              <th className={`${th} text-right`}>Jumlah</th>
              <th className={`${th} w-32 text-right`}>Penimbangan</th>
              <th className={`${th} w-36`}>Batch Number</th>
              <th className={`${th} w-32`}>Ditimbang Oleh</th>
              <th className={`${th} w-32`}>Diperiksa Oleh</th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {items.map((it, i) => (
                <tr key={it.id}>
                  <td className="px-2 py-2 text-right text-gray-400">{it.line_number}</td>
                  <td className="px-2 py-2 text-gray-800 dark:text-gray-200">
                    {it.item_name}{it.uom ? ` (${it.uom})` : ''}
                    {it.item_code && <span className="ml-2 text-xs text-gray-400">{it.item_code}</span>}
                  </td>
                  <td className="px-2 py-2 text-right tabular-nums text-gray-600 dark:text-gray-300">{angka(it.percentage, 4)}</td>
                  <td className="px-2 py-2 text-right tabular-nums">{angka(it.quantity_std, 4)}</td>
                  <td className="px-2 py-2">
                    <NumberInput className={`${kotak} text-right`} disabled={terkunci}
                                 value={it.quantity_weighed ?? ''}
                                 onChange={(e: any) => ubahItem(i, {
                                   quantity_weighed: e.target.value === '' ? null : Number(e.target.value) })} />
                    {it.selisih !== null && it.selisih !== 0 && (
                      <p className={`mt-0.5 text-[11px] ${Math.abs(it.selisih) > (it.quantity_std || 0) * 0.02
                        ? 'text-amber-700 dark:text-amber-300' : 'text-gray-400'}`}>
                        selisih {it.selisih > 0 ? '+' : ''}{angka(it.selisih, 4)}
                      </p>
                    )}
                  </td>
                  <td className="px-2 py-2"><input className={kotak} disabled={terkunci}
                        value={it.material_batch_number || ''}
                        onChange={(e) => ubahItem(i, { material_batch_number: e.target.value })} /></td>
                  <td className="px-2 py-2"><input className={kotak} disabled={terkunci}
                        value={it.weighed_by || ''} onChange={(e) => ubahItem(i, { weighed_by: e.target.value })} /></td>
                  <td className="px-2 py-2"><input className={kotak} disabled={terkunci}
                        value={it.checked_by || ''} onChange={(e) => ubahItem(i, { checked_by: e.target.value })} /></td>
                </tr>
              ))}
            </tbody>
            <tfoot className="bg-gray-50 dark:bg-gray-900"><tr>
              <td colSpan={2} className="px-2 py-2 text-xs font-medium text-gray-500 dark:text-gray-400">Total</td>
              <td className="px-2 py-2 text-right tabular-nums">{angka(items.reduce((t, i) => t + (i.percentage || 0), 0), 3)}</td>
              <td className="px-2 py-2 text-right tabular-nums">{angka(items.reduce((t, i) => t + (i.quantity_std || 0), 0), 3)}</td>
              <td className="px-2 py-2 text-right tabular-nums font-medium">{angka(items.reduce((t, i) => t + (i.quantity_weighed || 0), 0), 3)}</td>
              <td colSpan={3} />
            </tr></tfoot>
          </table>
        </div>
      </Panel>

      <Panel title="Hasil pemeriksaan">
        {r.adjustment_note && (
          <p className="mb-3 text-xs text-gray-500 dark:text-gray-400">{r.adjustment_note}</p>
        )}
        <div className="grid gap-3 md:grid-cols-4">
          <label className="text-sm"><span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">pH</span>
            <input className={kotak} value={r.result_ph || ''} disabled={terkunci}
                   onChange={(e) => setR({ ...r, result_ph: e.target.value })} /></label>
          <label className="text-sm"><span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">IR</span>
            <input className={kotak} value={r.result_ir || ''} disabled={terkunci}
                   onChange={(e) => setR({ ...r, result_ir: e.target.value })} /></label>
          <label className="text-sm md:col-span-2"><span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">Penambahan / adjustment</span>
            <input className={kotak} value={r.adjustment || ''} disabled={terkunci}
                   placeholder="mis. Trietanolamin 0,2 kg"
                   onChange={(e) => setR({ ...r, adjustment: e.target.value })} /></label>
          <label className="text-sm md:col-span-2"><span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">Pengecekan wangi premiks</span>
            <input className={kotak} value={r.aroma_check || ''} disabled={terkunci}
                   placeholder="tangan / tangki / tissue — Ok atau Not Ok"
                   onChange={(e) => setR({ ...r, aroma_check: e.target.value })} /></label>
          <label className="text-sm md:col-span-2"><span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">Keterangan</span>
            <input className={kotak} value={r.notes || ''} disabled={terkunci}
                   onChange={(e) => setR({ ...r, notes: e.target.value })} /></label>
        </div>
      </Panel>

      <Panel title="Prosedur Pembuatan">
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead><tr>
              <th className={`${th} w-10 text-right`}>No</th><th className={th}>Prosedur</th>
              <th className={`${th} w-28`}>Parameter</th>
              <th className={`${th} w-28`}>Mulai</th><th className={`${th} w-28`}>Selesai</th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {procedure.map((s) => (
                <tr key={s.id}>
                  <td className="px-2 py-2 text-right text-gray-400">{s.line_number}</td>
                  <td className="px-2 py-2 text-gray-800 dark:text-gray-200">{s.text}</td>
                  <td className="px-2 py-2 text-gray-600 dark:text-gray-300">{s.parameter || '-'}</td>
                  <td className="px-2 py-2"><input type="time" className={kotak} disabled={terkunci}
                        value={s.started_at || ''} onChange={(e) => ubahStep(s.id, { started_at: e.target.value })} /></td>
                  <td className="px-2 py-2"><input type="time" className={kotak} disabled={terkunci}
                        value={s.finished_at || ''} onChange={(e) => ubahStep(s.id, { finished_at: e.target.value })} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      <p className="text-xs text-gray-500 dark:text-gray-400">
        Lembar ini catatan proses — menyimpannya tidak mengurangi stok kimia dan tidak menambah
        stok premiks. Pemakaian bahannya dicatat sekali lewat Pemakaian Barang setelah pengemasan
        sekunder.
      </p>
      <Link to="/app/production/batch-records/lembar"
            className="text-sm text-emerald-700 hover:underline dark:text-emerald-300">Kembali ke daftar</Link>
    </div>
  )
}
