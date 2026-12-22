import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import axiosInstance from '../../utils/axiosConfig'
import { PageHeader } from '../../components/ui/PageKit'
import { showError, showSuccess } from '../../components/ui'
import NumberInput from '../../components/ui/NumberInput'

interface Area { id: number; label: string; item_count: number; total_qty?: number }
interface Spk { id: number; wo_number: string; status: string; product_name: string | null; batches: { id: number; batch_number: string | null }[] }
interface StokLine {
  inventory_id: number; material_id: number | null; product_id: number | null
  item_code: string | null; item_name: string | null; uom: string | null
  batch_number: string | null; stock_status: string | null; quantity: number; unit_cost: number
}

const hariIni = () => new Date().toISOString().slice(0, 10)
const angka = (n: number, d = 4) => n.toLocaleString('id-ID', { maximumFractionDigits: d })
const rupiah = (n: number) => `Rp ${n.toLocaleString('id-ID', { maximumFractionDigits: 0 })}`

export default function MaterialUsageForm() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const [areas, setAreas] = useState<Area[]>([])
  // Kimia dipakai langsung dari gudangnya, tidak lewat staging - jadi isiannya
  // bukan cuma area produksi (keputusan pemilik 2026-12-11).
  const [gudangKimia, setGudangKimia] = useState<Area[]>([])
  // Development (sampel stabilitas, trial): langsung ke beban R&D, boleh dari stok
  // barang jadi, terpisah dari biaya produksi (pemilik 2026-12-21).
  const [gudangDev, setGudangDev] = useState<Area[]>([])
  const [sumber, setSumber] = useState<'area' | 'kimia' | 'development'>(params.get('tujuan') === 'development' ? 'development' : 'area')
  const development = sumber === 'development'
  const [spks, setSpks] = useState<Spk[]>([])
  const [memuatPilihan, setMemuatPilihan] = useState(true)

  const [area, setArea] = useState('')
  const [tanggal, setTanggal] = useState(hariIni())
  const [spk, setSpk] = useState(params.get('work_order_id') || '')
  const [batch, setBatch] = useState('')
  const [notes, setNotes] = useState('')

  const [stok, setStok] = useState<StokLine[]>([])
  const [memuatStok, setMemuatStok] = useState(false)
  const [qty, setQty] = useState<Record<number, string>>({})
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    axiosInstance.get('/api/material-usages/pilihan')
      .then((r) => {
        const a: Area[] = r.data.area_produksi || []
        setAreas(a)
        setGudangKimia(r.data.gudang_kimia || [])
        setGudangDev(r.data.gudang_development || [])
        setSpks(r.data.work_orders || [])
        // Satu area saja: langsung dipilih, tidak ada gunanya menyuruh memilih
        // dari daftar berisi satu baris.
        if (a.length === 1 && params.get('tujuan') !== 'development') setArea(String(a[0].id))
      })
      .catch(() => showError('Daftar area produksi gagal dimuat'))
      .finally(() => setMemuatPilihan(false))
  }, [])

  // Isi area dimuat ulang tiap areanya diganti - inilah satu-satunya yang boleh dipakai.
  useEffect(() => {
    if (!area) { setStok([]); setQty({}); return }
    setMemuatStok(true)
    axiosInstance.get(`/api/material-usages/stok/${area}`, { params: development ? { tujuan: 'development' } : {} })
      .then((r) => { setStok(r.data.lines || []); setQty({}) })
      .catch((e: any) => showError(e?.response?.data?.error || 'Isi area produksi gagal dimuat'))
      .finally(() => setMemuatStok(false))
  }, [area, development])

  const spkDipilih = useMemo(() => spks.find((s) => String(s.id) === spk) || null, [spks, spk])
  useEffect(() => { setBatch('') }, [spk])

  const terpakai = useMemo(
    () => stok.map((l, i) => ({ l, i, q: Number(qty[i]) || 0 })).filter((x) => x.q > 0),
    [stok, qty])
  const perkiraanBiaya = useMemo(
    () => terpakai.reduce((t, x) => t + x.q * (x.l.unit_cost || 0), 0), [terpakai])

  const submit = async () => {
    if (!area) return showError(development ? 'Pilih gudang asal barangnya' : 'Pilih area produksi tempat bahannya dipakai')
    if (!terpakai.length) return showError('Isi jumlah pada bahan yang dipakai')
    const lebih = terpakai.find((x) => x.q > x.l.quantity + 0.0001)
    if (lebih) return showError(`${lebih.l.item_name}: di area ini hanya ada ${angka(lebih.l.quantity)} ${lebih.l.uom || ''}`)
    setBusy(true)
    try {
      const r = await axiosInstance.post('/api/material-usages', {
        from_location_id: Number(area), usage_date: tanggal,
        tujuan: development ? 'development' : 'produksi',
        work_order_id: spk ? Number(spk) : undefined,
        production_batch_id: batch ? Number(batch) : undefined,
        notes,
        items: terpakai.map((x) => ({
          material_id: x.l.material_id, product_id: x.l.product_id,
          item_name: x.l.item_name, batch_number: x.l.batch_number,
          uom: x.l.uom, quantity: x.q,
          from_location_id: Number(area),
        })),
      })
      showSuccess(`Pemakaian ${r.data.usage_number} tercatat`)
      navigate(`/app/production/material-usages/${r.data.id}`)
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Gagal mencatat pemakaian')
    } finally { setBusy(false) }
  }

  const sel = 'w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white'
  const lbl = 'mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400'
  const th = 'px-3 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400'
  return (
    <div className="space-y-4 p-6">
      <PageHeader
        eyebrow="PRODUKSI · PEMAKAIAN BAHAN"
        title="Pemakaian Barang Baru"
        subtitle="Yang benar-benar dipakai produksi, diambil dari isi Area Produksi — bukan dari stok gudang penyimpanan"
      />

      {!memuatPilihan && areas.length === 0 && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-900/20 dark:text-amber-100">
          Belum ada satu pun lokasi berjenis <span className="font-medium">Area Produksi</span>, jadi
          belum ada tempat yang bahannya boleh dipakai. Buat dulu gudangnya di{' '}
          <Link to="/app/warehouse/zones" className="font-medium underline">Master Gudang</Link>{' '}
          dengan jenis zona <span className="font-mono text-xs">production</span> (mis. satu per lini:
          Spunlace, EPD, Packing), lalu gudang menyerahkan bahannya ke sana lewat Kirim Barang.
        </div>
      )}

      <div className="fn-card space-y-4 p-4">
        <div className="grid gap-3 md:grid-cols-2">
          <div>
            <label className={lbl}>Bahan diambil dari</label>
            <div className="mb-2 flex gap-2">
              {([['area', 'Area Produksi'], ['kimia', 'Gudang Chemical'], ['development', 'Development / sampel']] as const).map(([k, t]) => (
                <button key={k} type="button"
                        onClick={() => { setSumber(k); setArea('') }}
                        className={`rounded-md border px-3 py-1.5 text-sm ${sumber === k
                          ? 'border-emerald-600 bg-emerald-50 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-200'
                          : 'border-gray-300 text-gray-600 dark:border-gray-600 dark:text-gray-300'}`}>{t}</button>
              ))}
            </div>
            <select className={sel} value={area} onChange={(e) => setArea(e.target.value)}>
              <option value="">Pilih...</option>
              {(sumber === 'area' ? areas : sumber === 'kimia' ? gudangKimia : gudangDev).map((a) => (
                <option key={a.id} value={a.id}>
                  {a.label}{a.item_count > 0 ? ` — ${a.item_count} barang` : ' — kosong'}
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
              {development
                ? 'Untuk sampel stabilitas, trial, validasi: boleh dari gudang mana pun termasuk barang jadi yang sudah dilepas QC. Biayanya langsung ke Biaya Research & Development, bukan ke produksi.'
                : sumber === 'kimia'
                ? 'Hanya bahan kimia yang boleh dipakai langsung dari gudang — kain dan kemasan diserahkan gudang dulu lewat Kirim Barang.'
                : 'Kain dan kemasan dipakai dari area produksi, sesudah diterima dari gudang.'}
            </p>
          </div>
          <div>
            <label className={lbl}>Tanggal pemakaian</label>
            <input type="date" className={sel} value={tanggal} max={hariIni()}
                   onChange={(e) => setTanggal(e.target.value)} />
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">Tanggal kejadiannya — jurnal dan kartu stoknya ikut tanggal ini.</p>
          </div>
          <div>
            <label className={lbl}>SPK</label>
            <select className={sel} value={spk} onChange={(e) => setSpk(e.target.value)}>
              <option value="">Tanpa SPK</option>
              {spks.map((s) => (
                <option key={s.id} value={s.id}>{s.wo_number}{s.product_name ? ` — ${s.product_name}` : ''}</option>
              ))}
            </select>
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">Diisi supaya biaya bahannya menempel pada SPK itu.</p>
          </div>
          <div>
            <label className={lbl}>Batch</label>
            <select className={sel} value={batch} onChange={(e) => setBatch(e.target.value)}
                    disabled={!spkDipilih?.batches?.length}>
              <option value="">{spkDipilih?.batches?.length ? 'Tanpa batch tertentu' : 'Pilih SPK dulu'}</option>
              {(spkDipilih?.batches || []).map((b) => (
                <option key={b.id} value={b.id}>{b.batch_number || `Batch #${b.id}`}</option>
              ))}
            </select>
          </div>
        </div>

        {area && (
          memuatStok ? (
            <p className="text-sm text-gray-500 dark:text-gray-400">Memuat isi area produksi...</p>
          ) : stok.length === 0 && sumber === 'kimia' ? (
            <p className="text-sm text-amber-700 dark:text-amber-300">
              Tidak ada bahan kimia berstok di gudang ini.
            </p>
          ) : stok.length === 0 ? (
            <div className="rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-900 dark:border-blue-900 dark:bg-blue-900/20 dark:text-blue-100">
              Area ini kosong — belum ada bahan yang diserahkan gudang ke sini, jadi belum ada yang
              bisa dipakai. Alurnya: produksi membuat{' '}
              <Link to="/app/production/material-issues/new" className="font-medium underline">Permintaan Barang</Link>,
              gudang mengirim lewat{' '}
              <Link to="/app/warehouse/transfers/new" className="font-medium underline">Kirim Barang</Link>,
              area produksi menerimanya, baru pemakaiannya dicatat di sini.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200 text-sm dark:divide-gray-700">
                <thead className="bg-gray-50 dark:bg-gray-900"><tr>
                  <th className={th}>Barang</th>
                  <th className={th}>Batch</th>
                  <th className={`${th} text-right`}>Ada di area</th>
                  <th className={`${th} text-right`}>Dipakai</th>
                  <th className={`${th} text-right`}>Perkiraan biaya</th>
                </tr></thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {stok.map((l, i) => {
                    const q = Number(qty[i]) || 0
                    const lebih = q > l.quantity + 0.0001
                    return (
                      <tr key={l.inventory_id} className={q > 0 ? 'bg-emerald-50/40 dark:bg-emerald-900/10' : ''}>
                        <td className="px-3 py-2 text-gray-800 dark:text-gray-200">
                          {l.item_code ? `${l.item_code} - ` : ''}{l.item_name}
                          {l.stock_status && l.stock_status !== 'available' && (
                            <span className="ml-2 rounded-full bg-amber-50 px-2 py-0.5 text-xs text-amber-700 dark:bg-amber-900/30 dark:text-amber-300">{l.stock_status}</span>
                          )}
                        </td>
                        <td className="px-3 py-2 text-gray-600 dark:text-gray-300">{l.batch_number || '-'}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{angka(l.quantity)} {l.uom}</td>
                        <td className="w-40 px-3 py-2">
                          <NumberInput
                            className={`w-full rounded-md border px-2 py-1 text-right dark:bg-gray-800 ${lebih ? 'border-rose-400' : 'border-gray-300 dark:border-gray-600'}`}
                            value={qty[i] ?? ''}
                            onChange={(e: any) => setQty((v) => ({ ...v, [i]: e.target.value }))} />
                          {lebih && <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">Maksimal {angka(l.quantity)}</p>}
                        </td>
                        <td className="px-3 py-2 text-right tabular-nums text-gray-600 dark:text-gray-300">
                          {q > 0 ? rupiah(q * (l.unit_cost || 0)) : '-'}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
                {terpakai.length > 0 && (
                  <tfoot className="bg-gray-50 dark:bg-gray-900"><tr>
                    <td colSpan={4} className="px-3 py-2 text-right text-xs font-medium text-gray-500 dark:text-gray-400">
                      {terpakai.length} baris dipakai — perkiraan biaya (harga pastinya dari FIFO saat disimpan)
                    </td>
                    <td className="px-3 py-2 text-right font-medium tabular-nums">{rupiah(perkiraanBiaya)}</td>
                  </tr></tfoot>
                )}
              </table>
            </div>
          )
        )}

        <div>
          <label className={lbl}>Catatan</label>
          <textarea className={sel} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        <p className="text-xs text-gray-500 dark:text-gray-400">
          {development
            ? 'Begitu disimpan, stoknya langsung berkurang dan jurnalnya terbentuk (Biaya Research & Development bertambah, Persediaan berkurang).'
            : 'Begitu disimpan, stoknya langsung berkurang di area produksi dan jurnalnya terbentuk (Barang Dalam Proses bertambah, Persediaan berkurang).'}
          {' '}Salah catat dibetulkan dengan membatalkan dokumennya, bukan dengan mengubah angkanya.
        </p>
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" onClick={() => navigate('/app/production/material-usages')}
                  className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-gray-600 dark:text-gray-200">Batal</button>
          <button type="button" disabled={busy || !terpakai.length} onClick={submit}
                  className="rounded-md bg-emerald-700 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-800 disabled:opacity-50">
            {busy ? 'Menyimpan...' : 'Catat pemakaian'}
          </button>
        </div>
      </div>
    </div>
  )
}
