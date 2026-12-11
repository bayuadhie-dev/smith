/**
 * Master Batch Record (MBR) - cetakan terkendali per produk.
 *
 * Pemilik 2026-12-11: "MBR itu master batch record". Kodenya berpola, dan
 * awalannya ditentukan tahapnya:
 *
 *   MBR-<produk>-<no urut>   cetakan mixing/produksi
 *   PBR-<produk>-<no urut>   cetakan pengemasan
 *
 * Segmen tengahnya produk atau mereknya ("IDM itu indomaret", "MBF =
 * Mahakam Beta Farma", merek Octenic) - jadi MBR-IDM-01 dan PBR-MBF-01 itu
 * dua produk yang berbeda, "yg kamu lihat bukan pasangannya". Satu cetakan
 * punya Revision No sendiri.
 *
 * Formulanya diketik sekali: persentase DAN jumlah kiloan untuk ukuran bets
 * baku (pemilik: "sudah diketik juga jumlah kiloan dalam ukuran batch yang
 * baku"). Kopian per bets tinggal menyalin dan menskalakannya, dan identitas
 * tiap kopian itu NOMOR BATCH-nya.
 */
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { TrashIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import { PageHeader, Panel } from '../../components/ui/PageKit'
import { showError, showSuccess } from '../../components/ui'
import NumberInput from '../../components/ui/NumberInput'
import SearchableSelect from '../../components/SearchableSelect'

interface Bahan { id: number; code: string; name: string; uom: string | null }
interface Baris { material_id: number | null; item_name: string; percentage: string; quantity_std: string; uom: string }
interface Langkah { text: string; parameter: string }

const KOSONG_BARIS: Baris = { material_id: null, item_name: '', percentage: '', quantity_std: '', uom: '' }

export default function MasterBatchRecordPage() {
  const [daftar, setDaftar] = useState<any[]>([])
  const [bahan, setBahan] = useState<Bahan[]>([])
  const [pilih, setPilih] = useState<number | 'baru' | null>(null)

  const [form, setForm] = useState<any>(null)
  const [items, setItems] = useState<Baris[]>([])
  const [clearance, setClearance] = useState<Langkah[]>([])
  const [procedure, setProcedure] = useState<Langkah[]>([])
  const [busy, setBusy] = useState(false)

  const muatDaftar = () => axiosInstance.get('/api/batch-records/master?aktif=semua')
    .then((r) => setDaftar(r.data.master || []))
    .catch(() => showError('Daftar MBR gagal dimuat'))

  useEffect(() => {
    muatDaftar()
    axiosInstance.get('/api/production/material-issues/pilihan')
      .then((r) => setBahan((r.data.materials || []).map((m: any) => ({
        id: m.id, code: m.code, name: m.name, uom: m.uom }))))
      .catch(() => undefined)
  }, [])

  const kosong = () => {
    setForm({ code: '', title: '', base_code: '', revision_no: '0', stage: 'mixing',
              batch_size: '', batch_uom: 'LTR', spec_text: '', adjustment_note: '', is_active: true })
    setItems([{ ...KOSONG_BARIS }])
    setClearance([{ text: '', parameter: '' }])
    setProcedure([{ text: '', parameter: '' }])
  }

  const buka = (id: number | 'baru') => {
    setPilih(id)
    if (id === 'baru') return kosong()
    axiosInstance.get(`/api/batch-records/master/${id}`).then((r) => {
      const d = r.data
      setForm({ ...d, batch_size: String(d.batch_size ?? ''),
                spec_text: d.spec_text || '', adjustment_note: d.adjustment_note || '',
                base_code: d.base_code || '', stage: d.stage || 'mixing' })
      setItems((d.items || []).map((i: any) => ({
        material_id: i.material_id, item_name: i.item_name,
        percentage: i.percentage === null ? '' : String(i.percentage),
        quantity_std: String(i.quantity_std ?? ''), uom: i.uom || '' })))
      setClearance((d.clearance || []).map((s: any) => ({ text: s.text, parameter: s.parameter || '' })))
      setProcedure((d.procedure || []).map((s: any) => ({ text: s.text, parameter: s.parameter || '' })))
    }).catch(() => showError('MBR gagal dibuka'))
  }

  // MBR untuk mixing, PBR untuk kemasan - server menolak yang tidak cocok,
  // jadi polanya ditunjukkan di muka supaya tidak ketahuan belakangan.
  const awalan = form?.stage === 'kemasan' ? 'PBR' : 'MBR'
  const petaBahan = useMemo(() => new Map(bahan.map((b) => [b.id, b])), [bahan])
  const totalPersen = items.reduce((t, i) => t + (Number(i.percentage) || 0), 0)
  const totalJumlah = items.reduce((t, i) => t + (Number(i.quantity_std) || 0), 0)
  const ukuran = Number(form?.batch_size) || 0
  const jumlahCocok = ukuran > 0 && Math.abs(totalJumlah - ukuran) < 0.001

  const ubahBaris = (i: number, isi: Partial<Baris>) =>
    setItems((l) => {
      const baru = l.map((x, n) => (n === i ? { ...x, ...isi } : x))
      const akhir = baru[baru.length - 1]
      if (akhir.material_id || akhir.item_name.trim()) baru.push({ ...KOSONG_BARIS })
      return baru
    })

  const simpan = async () => {
    const isi = items.filter((i) => (i.material_id || i.item_name.trim()) && Number(i.quantity_std) > 0)
    if (!isi.length) return showError('MBR ini belum berisi bahan apa pun')
    setBusy(true)
    try {
      const body = {
        ...form, batch_size: Number(form.batch_size),
        items: isi.map((i) => ({
          material_id: i.material_id, item_name: i.item_name || petaBahan.get(i.material_id!)?.name,
          percentage: i.percentage === '' ? null : Number(i.percentage),
          quantity_std: Number(i.quantity_std), uom: i.uom || petaBahan.get(i.material_id!)?.uom })),
        clearance: clearance.filter((s) => s.text.trim()),
        procedure: procedure.filter((s) => s.text.trim()),
      }
      const r = pilih === 'baru'
        ? await axiosInstance.post('/api/batch-records/master', body)
        : await axiosInstance.put(`/api/batch-records/master/${pilih}`, body)
      showSuccess(`MBR ${r.data.code} tersimpan`)
      await muatDaftar()
      buka(r.data.id)
    } catch (e: any) {
      showError(e?.response?.data?.error || 'MBR gagal disimpan')
    } finally { setBusy(false) }
  }

  const kotak = 'w-full rounded-md border border-gray-300 bg-white px-2 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white'
  const th = 'px-2 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400'
  const daftarLangkah = (judul: string, nilai: Langkah[], set: (v: Langkah[]) => void, pakaiParam: boolean) => (
    <Panel title={judul}>
      {nilai.map((s, i) => (
        <div key={i} className="mb-2 flex gap-2">
          <span className="w-6 pt-1.5 text-right text-xs text-gray-400">{i + 1}</span>
          <input className={kotak} value={s.text} placeholder="isi langkahnya"
                 onChange={(e) => set(nilai.map((x, n) => (n === i ? { ...x, text: e.target.value } : x)))} />
          {pakaiParam && (
            <input className={`${kotak} w-32`} value={s.parameter} placeholder="parameter"
                   onChange={(e) => set(nilai.map((x, n) => (n === i ? { ...x, parameter: e.target.value } : x)))} />
          )}
          <button type="button" onClick={() => set(nilai.filter((_, n) => n !== i))}
                  className="text-gray-400 hover:text-rose-600"><TrashIcon className="h-4 w-4" /></button>
        </div>
      ))}
      <button type="button" onClick={() => set([...nilai, { text: '', parameter: '' }])}
              className="text-sm text-emerald-700 hover:underline dark:text-emerald-400">+ tambah baris</button>
    </Panel>
  )

  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="PRODUKSI · BATCH RECORD" title="Master Batch Record (MBR)"
                  subtitle="Cetakan terkendali per produk — persentase dan jumlah untuk ukuran bets baku"
                  actions={<>
                    <Link to="/app/production/batch-records/lembar"
                          className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-gray-600 dark:text-gray-200">Lembar batch record</Link>
                    <button type="button" onClick={() => buka('baru')} className="btn-primary">Formula baru</button>
                  </>} />

      <div className="grid gap-4 lg:grid-cols-[20rem_1fr]">
        <div className="fn-card divide-y divide-gray-100 p-0 dark:divide-gray-700">
          {daftar.length === 0 && <p className="p-4 text-sm text-gray-500 dark:text-gray-400">Belum ada MBR.</p>}
          {daftar.map((m) => (
            <button key={m.id} type="button" onClick={() => buka(m.id)}
                    className={`block w-full px-4 py-3 text-left hover:bg-gray-50 dark:hover:bg-gray-700/40 ${
                      pilih === m.id ? 'bg-emerald-50 dark:bg-emerald-900/20' : ''}`}>
              <p className="text-sm font-medium text-gray-900 dark:text-white">{m.code}</p>
              <p className="text-xs text-gray-500 dark:text-gray-400">
                {m.title} · {m.stage === 'kemasan' ? 'kemasan' : 'mixing'} · {m.batch_size.toLocaleString('id-ID')} {m.batch_uom} · {m.item_count} bahan
                {!m.is_active && ' · nonaktif'}
              </p>
            </button>
          ))}
        </div>

        {!form ? (
          <div className="fn-card p-10 text-center text-sm text-gray-500 dark:text-gray-400">
            Pilih MBR di kiri, atau buat yang baru.
          </div>
        ) : (
          <div className="space-y-4">
            <div className="fn-card grid gap-3 p-4 md:grid-cols-3">
              <label className="text-sm">
                <span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">
                  Kode ({awalan}-&lt;produk&gt;-&lt;no urut&gt;)
                </span>
                <input className={kotak} value={form.code || ''} placeholder={`${awalan}-IDM-01`}
                       onChange={(e) => setForm({ ...form, code: e.target.value.toUpperCase() })} />
                {form.code && !form.code.toUpperCase().startsWith(`${awalan}-`) && (
                  <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">
                    Cetakan {form.stage === 'kemasan' ? 'kemasan' : 'mixing'} diawali {awalan}-
                  </p>
                )}
              </label>
              {([['title', 'Judul'], ['base_code', 'BASE CODE'],
                 ['revision_no', 'Revision No'], ['batch_uom', 'Satuan bets'],
                 ['spec_text', 'Spesifikasi']] as const).map(([k, t]) => (
                <label key={k} className="text-sm">
                  <span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">{t}</span>
                  <input className={kotak} value={form[k] || ''}
                         onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
                </label>
              ))}
              <label className="text-sm">
                <span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">Tahap</span>
                <select className={kotak} value={form.stage || 'mixing'}
                        onChange={(e) => setForm({ ...form, stage: e.target.value })}>
                  <option value="mixing">Mixing / produksi premix</option>
                  <option value="kemasan">Pengemasan primer dan sekunder</option>
                </select>
              </label>
              <label className="text-sm">
                <span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">Ukuran bets baku</span>
                <NumberInput className={kotak} value={form.batch_size}
                             onChange={(e: any) => setForm({ ...form, batch_size: e.target.value })} />
              </label>
              <label className="text-sm md:col-span-2">
                <span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">Catatan penyesuaian kalau di luar spesifikasi</span>
                <input className={kotak} value={form.adjustment_note || ''}
                       onChange={(e) => setForm({ ...form, adjustment_note: e.target.value })} />
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={!!form.is_active}
                       onChange={(e) => setForm({ ...form, is_active: e.target.checked })}
                       className="h-4 w-4 rounded border-gray-300 text-emerald-600" />
                Aktif
              </label>
            </div>

            <Panel title="Formulasi">
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead><tr>
                    <th className={`${th} min-w-[16rem]`}>Bahan</th>
                    <th className={`${th} w-28 text-right`}>%(v/v)</th>
                    <th className={`${th} w-32 text-right`}>Jumlah</th>
                    <th className={`${th} w-20`}>Satuan</th>
                    <th className={`${th} w-10`}></th>
                  </tr></thead>
                  <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                    {items.map((it, i) => (
                      <tr key={i}>
                        <td className="px-2 py-1.5">
                          <SearchableSelect options={bahan.map((b) => ({ id: b.id, code: b.code, name: b.name }))}
                            value={it.material_id}
                            onChange={(v) => {
                              const b = v ? petaBahan.get(Number(v)) : undefined
                              ubahBaris(i, { material_id: b ? b.id : null, item_name: b?.name || '', uom: b?.uom || '' })
                            }}
                            placeholder="Cari bahan" />
                        </td>
                        <td className="px-2 py-1.5"><NumberInput className={`${kotak} text-right`} value={it.percentage}
                              onChange={(e: any) => ubahBaris(i, { percentage: e.target.value })} /></td>
                        <td className="px-2 py-1.5"><NumberInput className={`${kotak} text-right`} value={it.quantity_std}
                              onChange={(e: any) => ubahBaris(i, { quantity_std: e.target.value })} /></td>
                        <td className="px-2 py-1.5 text-gray-600 dark:text-gray-300">{it.uom || '-'}</td>
                        <td className="px-2 py-1.5">
                          {items.length > 1 && (
                            <button type="button" onClick={() => setItems(items.filter((_, n) => n !== i))}
                                    className="text-gray-400 hover:text-rose-600"><TrashIcon className="h-4 w-4" /></button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot className="bg-gray-50 dark:bg-gray-900"><tr>
                    <td className="px-2 py-2 text-xs font-medium text-gray-500 dark:text-gray-400">Total</td>
                    <td className={`px-2 py-2 text-right tabular-nums ${Math.abs(totalPersen - 100) > 0.01 ? 'text-amber-700 dark:text-amber-300' : ''}`}>
                      {totalPersen.toLocaleString('id-ID', { maximumFractionDigits: 3 })}
                    </td>
                    <td className={`px-2 py-2 text-right tabular-nums ${ukuran > 0 && !jumlahCocok ? 'text-amber-700 dark:text-amber-300' : ''}`}>
                      {totalJumlah.toLocaleString('id-ID', { maximumFractionDigits: 3 })}
                    </td>
                    <td colSpan={2} />
                  </tr></tfoot>
                </table>
              </div>
              {(Math.abs(totalPersen - 100) > 0.01 || (ukuran > 0 && !jumlahCocok)) && (
                <p className="mt-2 text-xs text-amber-700 dark:text-amber-300">
                  Totalnya belum 100% / belum sama dengan ukuran bets ({ukuran.toLocaleString('id-ID')}).
                  Boleh disimpan — ini peringatan, bukan penghalang.
                </p>
              )}
            </Panel>

            {daftarLangkah('Line Clearance', clearance, setClearance, false)}
            {daftarLangkah('Prosedur Pembuatan', procedure, setProcedure, true)}

            <div className="flex justify-end">
              <button type="button" disabled={busy} onClick={simpan}
                      className="rounded-md bg-emerald-700 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-800 disabled:opacity-50">
                {busy ? 'Menyimpan...' : 'Simpan formula'}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
