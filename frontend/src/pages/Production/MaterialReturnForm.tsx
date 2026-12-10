import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import axiosInstance from '../../utils/axiosConfig'
import { PageHeader } from '../../components/ui/PageKit'
import { showError, showSuccess } from '../../components/ui'
import NumberInput from '../../components/ui/NumberInput'

interface Area { id: number; label: string; item_count: number }
interface Loc { id: number; label?: string; location_code: string; zone_name?: string; zone_type?: string }
interface Line {
  material_id: number | null; product_id: number | null; item_code: string | null
  item_name: string; uom: string | null; quantity: number; batch_number: string | null
  stock_status?: string | null
}

const hariIni = () => new Date().toISOString().slice(0, 10)
const angka = (n: number) => n.toLocaleString('id-ID', { maximumFractionDigits: 4 })

export default function MaterialReturnForm() {
  const navigate = useNavigate()
  const [areas, setAreas] = useState<Area[]>([])
  const [locs, setLocs] = useState<Loc[]>([])
  const [area, setArea] = useState('')
  const [tujuan, setTujuan] = useState('')
  const [tanggal, setTanggal] = useState(hariIni())
  const [form, setForm] = useState('')
  const [notes, setNotes] = useState('')
  const [lines, setLines] = useState<Line[]>([])
  const [memuat, setMemuat] = useState(false)
  const [qty, setQty] = useState<Record<number, string>>({})
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    axiosInstance.get('/api/material-usages/pilihan')
      .then((r) => {
        const a: Area[] = r.data.area_produksi || []
        setAreas(a)
        if (a.length === 1) setArea(String(a[0].id))
      })
      .catch(() => showError('Daftar area produksi gagal dimuat'))
    axiosInstance.get('/api/stock-transfers/locations')
      .then((r) => setLocs(r.data.locations || []))
      .catch(() => showError('Daftar gudang gagal dimuat'))
  }, [])

  useEffect(() => {
    if (!area) { setLines([]); setQty({}); return }
    setMemuat(true)
    axiosInstance.get(`/api/stock-transfers/location-stock/${area}`)
      .then((r) => { setLines(r.data.lines || []); setQty({}) })
      .catch(() => showError('Isi area produksi gagal dimuat'))
      .finally(() => setMemuat(false))
  }, [area])

  // Pengembalian bermuara di gudang penyimpanan - area produksi lain bukan tujuan.
  const gudang = useMemo(() => locs.filter((l) => l.zone_type !== 'production'), [locs])
  const locLabel = (l: Loc) => l.label || `${l.zone_name ? l.zone_name + ' / ' : ''}${l.location_code}`
  const dikembalikan = useMemo(
    () => lines.map((l, i) => ({ l, i, q: Number(qty[i]) || 0 })).filter((x) => x.q > 0), [lines, qty])

  const submit = async () => {
    if (!area) return showError('Pilih area produksi asal barangnya')
    if (!tujuan) return showError('Pilih gudang tujuan pengembalian')
    if (!form.trim()) return showError('Tulis nomor form pengembalian yang diserahkan ke gudang')
    if (!dikembalikan.length) return showError('Isi jumlah pada barang yang dikembalikan')
    const lebih = dikembalikan.find((x) => x.q > x.l.quantity + 0.0001)
    if (lebih) return showError(`${lebih.l.item_name}: di area ini hanya ada ${angka(lebih.l.quantity)} ${lebih.l.uom || ''}`)
    setBusy(true)
    try {
      const r = await axiosInstance.post('/api/stock-transfers', {
        source_type: 'production_return', handover_reference: form.trim(),
        from_location_id: Number(area), to_location_id: Number(tujuan),
        transfer_date: tanggal, notes,
        lines: dikembalikan.map((x) => ({ ...x.l, quantity: x.q })),
      })
      showSuccess(`Pengembalian ${r.data.transfer_number} dibuat — serahkan barang dan formnya ke gudang`)
      navigate(`/app/warehouse/transfers/${r.data.id}`)
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Gagal membuat pengembalian')
    } finally { setBusy(false) }
  }

  const sel = 'w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white'
  const lbl = 'mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400'
  const th = 'px-3 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400'
  return (
    <div className="space-y-4 p-6">
      <PageHeader
        eyebrow="PRODUKSI · PENGEMBALIAN"
        title="Pengembalian Barang ke Gudang"
        subtitle="Bahan sisa dari Area Produksi dikembalikan ke gudang penyimpanan"
      />

      <div className="rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-900 dark:border-blue-900 dark:bg-blue-900/20 dark:text-blue-100">
        Dokumen ini belum memindahkan stoknya. Barangnya baru masuk gudang setelah produksi
        menyerahkan <span className="font-medium">fisik barang beserta form pengembaliannya</span> dan
        gudang menerimanya di layar Penerimaan Barang — sama seperti pengiriman biasa, supaya tidak
        ada barang yang tercatat masuk gudang tanpa ada yang menerimanya.
      </div>

      <div className="fn-card space-y-4 p-4">
        <div className="grid gap-3 md:grid-cols-2">
          <div>
            <label className={lbl}>Area produksi (asal barang)</label>
            <select className={sel} value={area} onChange={(e) => setArea(e.target.value)}>
              <option value="">Pilih...</option>
              {areas.map((a) => (
                <option key={a.id} value={a.id}>{a.label}{a.item_count > 0 ? ` — ${a.item_count} barang` : ' — kosong'}</option>
              ))}
            </select>
          </div>
          <div>
            <label className={lbl}>Gudang tujuan</label>
            <select className={sel} value={tujuan} onChange={(e) => setTujuan(e.target.value)}>
              <option value="">Pilih...</option>
              {gudang.map((l) => <option key={l.id} value={l.id}>{locLabel(l)}</option>)}
            </select>
          </div>
          <div>
            <label className={lbl}>No. form pengembalian</label>
            <input className={sel} value={form} onChange={(e) => setForm(e.target.value)}
                   placeholder="Nomor form yang diserahkan ke gudang" />
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">Dokumen pendukung yang dipegang gudang untuk mencocokkan fisiknya.</p>
          </div>
          <div>
            <label className={lbl}>Tanggal pengembalian</label>
            <input type="date" className={sel} value={tanggal} max={hariIni()}
                   onChange={(e) => setTanggal(e.target.value)} />
          </div>
        </div>

        {area && (
          memuat ? <p className="text-sm text-gray-500 dark:text-gray-400">Memuat isi area produksi...</p>
          : lines.length === 0 ? (
            <p className="text-sm text-amber-700 dark:text-amber-300">
              Area ini kosong — tidak ada bahan sisa yang bisa dikembalikan.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200 text-sm dark:divide-gray-700">
                <thead className="bg-gray-50 dark:bg-gray-900"><tr>
                  <th className={th}>Barang</th><th className={th}>Batch</th>
                  <th className={`${th} text-right`}>Ada di area</th>
                  <th className={`${th} text-right`}>Dikembalikan</th>
                </tr></thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {lines.map((l, i) => {
                    const q = Number(qty[i]) || 0
                    const lebih = q > l.quantity + 0.0001
                    return (
                      <tr key={i} className={q > 0 ? 'bg-emerald-50/40 dark:bg-emerald-900/10' : ''}>
                        <td className="px-3 py-2 text-gray-800 dark:text-gray-200">
                          {l.item_code ? `${l.item_code} - ` : ''}{l.item_name}
                          {l.stock_status && l.stock_status !== 'available' && (
                            <span className="ml-2 rounded-full bg-amber-50 px-2 py-0.5 text-xs text-amber-700 dark:bg-amber-900/30 dark:text-amber-300"
                                  title="Status ini ikut pulang ke gudang">{l.stock_status}</span>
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
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )
        )}

        <div>
          <label className={lbl}>Catatan</label>
          <textarea className={sel} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)}
                    placeholder="Mis. sisa batch, salah ambil, bahan tidak terpakai" />
        </div>
        <div className="flex flex-wrap justify-end gap-2">
          <Link to="/app/warehouse/transfers" className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-gray-600 dark:text-gray-200">Batal</Link>
          <button type="button" disabled={busy || !dikembalikan.length} onClick={submit}
                  className="rounded-md bg-emerald-700 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-800 disabled:opacity-50">
            {busy ? 'Menyimpan...' : 'Buat pengembalian'}
          </button>
        </div>
      </div>
    </div>
  )
}
