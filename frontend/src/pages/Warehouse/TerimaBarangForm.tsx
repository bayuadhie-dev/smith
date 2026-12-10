/**
 * Terima Barang - dokumen tersendiri, mengikuti layar Pemindahan Barang di
 * Accurate (tangkapan layar Falmaco, 2026-12-10):
 *
 *   Proses          [Terima Barang]  [IT-26/12/007]   No. Pemindahan # [IT-26/12/007-1]
 *   Gudang *        [GUDANG SLS]                      Tanggal *        [10/12/2026]
 *   Gudang Pengirim [GUDANG FG]                                        [Ambil v]
 *   ---------------------------------------------------------------------------
 *                                              Q   5 Barang (23.091) *
 *   | Nama Barang | Kode # | Kuantitas | Satuan | Kategori Barang |
 *
 * Sebelumnya penerimaan diisi di PANEL BAWAH halaman detail pengiriman - tidak
 * ada dokumen Terima Barang yang bisa dibuka dan diisi sendiri, jadi alurnya
 * "buka kirimannya dulu, baru bisa menerima". Di Accurate kebalikannya:
 * formulir Terima Barang dibuka duluan, lalu "Ambil" menarik kirimannya.
 *
 * Kotak hijau di sebelah Proses = nomor kiriman yang diambil, persis seperti
 * Accurate menandainya.
 */
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { MagnifyingGlassIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import NumberInput from '../../components/ui/NumberInput'
import { PageHeader } from '../../components/ui/PageKit'
import { showError, showSuccess } from '../../components/ui'

interface Kiriman {
  id: number; transfer_number: string; transfer_date: string | null
  from_label: string | null; to_label: string | null
  from_location_id: number | null; to_location_id: number | null
  line_count: number; receipt_count: number; outstanding: number
  source_number: string | null
}
interface Baris {
  id: number; item_code: string | null; item_name: string; uom: string | null
  quantity: number; received_quantity: number; outstanding: number
  batch_number: string | null; category: string | null
}
interface Lok { id: number; label?: string; location_code: string; zone_name?: string }

const hariIni = () => new Date().toISOString().slice(0, 10)
const angka = (n: number, d = 4) => (n || 0).toLocaleString('id-ID', { maximumFractionDigits: d })

export default function TerimaBarangForm() {
  const navigate = useNavigate()
  const [params] = useSearchParams()

  const [menunggu, setMenunggu] = useState<Kiriman[]>([])
  const [locs, setLocs] = useState<Lok[]>([])
  const [bukaAmbil, setBukaAmbil] = useState(false)
  const [memuat, setMemuat] = useState(true)

  const [kiriman, setKiriman] = useState<Kiriman | null>(null)
  const [baris, setBaris] = useState<Baris[]>([])
  const [qty, setQty] = useState<Record<number, string>>({})
  const [gudang, setGudang] = useState<number | null>(null)
  const [tanggal, setTanggal] = useState(hariIni())
  const [catatan, setCatatan] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    axiosInstance.get('/api/stock-transfers', { params: { pending_receipt: 1, per_page: 500 } })
      .then((r) => setMenunggu(r.data.transfers || []))
      .catch(() => showError('Daftar kiriman yang menunggu gagal dimuat'))
      .finally(() => setMemuat(false))
    axiosInstance.get('/api/stock-transfers/locations')
      .then((r) => setLocs(r.data.locations || []))
      .catch(() => undefined)
  }, [])

  /** "Ambil": menarik satu dokumen Kirim Barang ke formulir ini. */
  const ambil = async (k: Kiriman) => {
    try {
      const r = await axiosInstance.get(`/api/stock-transfers/${k.id}`)
      const garis: Baris[] = (r.data.lines || []).filter((l: Baris) => l.outstanding > 0)
      if (!garis.length) return showError(`${k.transfer_number} sudah diterima seluruhnya`)
      setKiriman({ ...k, from_location_id: r.data.from_location_id, to_location_id: r.data.to_location_id })
      setBaris(garis)
      // Sisanya diisikan penuh - penerimaan sebagian tinggal mengurangi.
      setQty(Object.fromEntries(garis.map((l) => [l.id, String(l.outstanding)])))
      setGudang(r.data.to_location_id ?? null)
      if (r.data.transfer_date && r.data.transfer_date > tanggal) setTanggal(r.data.transfer_date)
      setBukaAmbil(false)
    } catch {
      showError('Dokumen kiriman gagal dibuka')
    }
  }

  // Datang dari daftar dengan ?kirim=<id>: langsung terambil.
  useEffect(() => {
    const id = params.get('kirim')
    if (id && !kiriman && menunggu.length) {
      const k = menunggu.find((x) => String(x.id) === id)
      if (k) ambil(k)
    }
  }, [menunggu]) // eslint-disable-line react-hooks/exhaustive-deps

  const diterima = useMemo(
    () => baris.map((l) => ({ l, q: Number(qty[l.id]) || 0 })).filter((x) => x.q > 0), [baris, qty])
  const totalQty = diterima.reduce((t, x) => t + x.q, 0)
  // Nomornya turunan nomor kiriman, seperti Accurate: IT-26/12/007-1.
  const nomor = kiriman ? `${kiriman.transfer_number}-${(kiriman.receipt_count || 0) + 1}` : ''
  const locLabel = (l: Lok) => l.label || `${l.zone_name ? l.zone_name + ' / ' : ''}${l.location_code}`

  const simpan = async () => {
    if (!kiriman) return showError('Tekan Ambil dulu untuk memilih kiriman yang diterima')
    if (!gudang) return showError('Pilih gudang penerimaannya')
    if (!diterima.length) return showError('Isi kuantitas yang diterima')
    const lebih = diterima.find((x) => x.q > x.l.outstanding + 0.0001)
    if (lebih) return showError(`${lebih.l.item_name}: sisa yang belum diterima hanya ${angka(lebih.l.outstanding)} ${lebih.l.uom || ''}`)
    setBusy(true)
    try {
      const r = await axiosInstance.post(`/api/stock-transfers/${kiriman.id}/receive`, {
        to_location_id: gudang, receipt_date: tanggal, notes: catatan || undefined,
        lines: diterima.map((x) => ({ line_id: x.l.id, quantity: x.q })),
      })
      showSuccess(r.data?.message || `${nomor} tersimpan`)
      navigate(`/app/warehouse/transfers/${kiriman.id}`)
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Penerimaan gagal disimpan')
    } finally { setBusy(false) }
  }

  const kotak = 'w-full rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white'
  const mati = 'w-full rounded-md border border-gray-200 bg-gray-50 px-3 py-1.5 text-sm text-gray-600 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-300'
  const lbl = 'text-sm text-gray-600 dark:text-gray-300'
  const th = 'px-3 py-2 text-xs font-medium text-white'

  return (
    <div className="space-y-4 p-6">
      <PageHeader
        eyebrow="GUDANG · PEMINDAHAN"
        title="Terima Barang"
        subtitle="Dokumen penerimaan atas satu Kirim Barang — tekan Ambil untuk menarik kirimannya"
      />

      <div className="fn-card p-4">
        <div className="grid gap-x-8 gap-y-3 lg:grid-cols-2">
          <div className="grid grid-cols-[9rem_1fr] items-center gap-3">
            <label className={lbl}>Proses</label>
            <div className="grid grid-cols-2 gap-2">
              <input className={mati} value="Terima Barang" readOnly />
              {/* Kotak hijau = nomor kiriman yang diambil, seperti Accurate. */}
              <input readOnly value={kiriman?.transfer_number || ''}
                     placeholder="tekan Ambil"
                     className={kiriman
                       ? 'w-full rounded-md border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-sm font-medium text-emerald-800 dark:border-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-200'
                       : mati} />
            </div>

            <label className={lbl}>Gudang <span className="text-rose-500">*</span></label>
            <select className={kotak} value={gudang ?? ''}
                    onChange={(e) => setGudang(e.target.value ? Number(e.target.value) : null)}>
              <option value="">Pilih gudang penerimaan</option>
              {locs.map((l) => <option key={l.id} value={l.id}>{locLabel(l)}</option>)}
            </select>

            <label className={lbl}>Gudang Pengirim</label>
            <input className={mati} readOnly value={kiriman?.from_label || ''} />
          </div>

          <div className="grid grid-cols-[9rem_1fr] items-center gap-3">
            <label className={lbl}>No. Pemindahan # <span className="text-rose-500">*</span></label>
            <input className={mati} readOnly value={nomor}
                   title="Nomor kirimannya ditambah urutan penerimaan" />

            <label className={lbl}>Tanggal <span className="text-rose-500">*</span></label>
            <input type="date" className={kotak} value={tanggal} max={hariIni()}
                   min={kiriman?.transfer_date || undefined}
                   onChange={(e) => setTanggal(e.target.value)} />

            <label className={lbl}>Keterangan</label>
            <input className={kotak} value={catatan} onChange={(e) => setCatatan(e.target.value)} />
          </div>
        </div>

        <div className="mt-3 flex justify-end">
          <button type="button" onClick={() => setBukaAmbil((v) => !v)}
                  className="rounded-md border border-blue-500 px-3 py-1.5 text-sm font-medium text-blue-700 hover:bg-blue-50 dark:border-blue-600 dark:text-blue-300 dark:hover:bg-blue-900/20">
            Ambil ▾
          </button>
        </div>

        {bukaAmbil && (
          <div className="mt-3 rounded-md border border-gray-200 dark:border-gray-700">
            <p className="border-b border-gray-200 px-3 py-2 text-xs text-gray-500 dark:border-gray-700 dark:text-gray-400">
              Kiriman yang sudah keluar dari gudang asal dan belum diterima seluruhnya
            </p>
            <div className="max-h-64 overflow-y-auto">
              {memuat && <p className="px-3 py-4 text-sm text-gray-500">Memuat...</p>}
              {!memuat && menunggu.length === 0 && (
                <p className="px-3 py-4 text-sm text-gray-500 dark:text-gray-400">
                  Tidak ada kiriman yang menunggu diterima.
                </p>
              )}
              {menunggu.map((k) => (
                <button key={k.id} type="button" onClick={() => ambil(k)}
                        className="flex w-full flex-wrap items-center justify-between gap-2 border-b border-gray-100 px-3 py-2 text-left text-sm last:border-0 hover:bg-emerald-50 dark:border-gray-700 dark:hover:bg-emerald-900/20">
                  <span className="font-medium text-gray-900 dark:text-white">{k.transfer_number}</span>
                  <span className="text-gray-600 dark:text-gray-300">{k.from_label} → {k.to_label}</span>
                  <span className="tabular-nums text-gray-500 dark:text-gray-400">
                    sisa {angka(k.outstanding)}
                  </span>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>

      <div className="fn-card p-0">
        <div className="flex items-center justify-end gap-2 px-4 py-3">
          <MagnifyingGlassIcon className="h-5 w-5 text-gray-400" />
          <span className="text-lg font-semibold text-gray-900 dark:text-white">
            {baris.length === 0 ? 'Rincian Barang' : `${baris.length} Barang${totalQty > 0 ? ` (${angka(totalQty)})` : ''}`}
          </span>
          <span className="text-rose-500">*</span>
        </div>

        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="bg-slate-600 dark:bg-slate-700"><tr>
              <th className={`${th} text-left`}>Nama Barang</th>
              <th className={`${th} text-left`}>Kode #</th>
              <th className={`${th} text-right`}>Kuantitas</th>
              <th className={`${th} text-left`}>Satuan</th>
              <th className={`${th} text-left`}>Kategori Barang</th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {baris.length === 0 && (
                <tr><td colSpan={5} className="px-4 py-10 text-center text-sm text-gray-500 dark:text-gray-400">
                  Belum ada data
                </td></tr>
              )}
              {baris.map((l) => {
                const q = Number(qty[l.id]) || 0
                const lebih = q > l.outstanding + 0.0001
                return (
                  <tr key={l.id} className="hover:bg-gray-50 dark:hover:bg-gray-700/40">
                    <td className="px-3 py-2 text-gray-800 dark:text-gray-200">
                      {l.item_name}
                      {l.batch_number && <span className="ml-2 text-xs text-gray-400">batch {l.batch_number}</span>}
                    </td>
                    <td className="px-3 py-2 tabular-nums text-gray-600 dark:text-gray-300">{l.item_code || '-'}</td>
                    <td className="w-40 px-3 py-2">
                      <NumberInput
                        className={`w-full rounded-md border px-2 py-1 text-right dark:bg-gray-800 ${lebih ? 'border-rose-400' : 'border-gray-300 dark:border-gray-600'}`}
                        value={qty[l.id] ?? ''}
                        onChange={(e: any) => setQty((v) => ({ ...v, [l.id]: e.target.value }))} />
                      <p className="mt-0.5 text-[11px] text-gray-400">
                        dikirim {angka(l.quantity)} · sisa {angka(l.outstanding)}
                      </p>
                      {lebih && <p className="text-[11px] text-rose-600 dark:text-rose-400">melebihi sisanya</p>}
                    </td>
                    <td className="px-3 py-2 text-gray-600 dark:text-gray-300">{l.uom || '-'}</td>
                    <td className="px-3 py-2 text-gray-600 dark:text-gray-300">{l.category || '-'}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      <p className="text-xs text-gray-500 dark:text-gray-400">
        Barang masuk stok gudang penerima saat dokumen ini disimpan. Sisa yang belum diterima
        tetap tercatat di perjalanan, dan bisa diterima lagi dengan dokumen Terima Barang berikutnya.
      </p>

      <div className="flex flex-wrap justify-end gap-2">
        <Link to="/app/warehouse/transfers"
              className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-gray-600 dark:text-gray-200">Batal</Link>
        <button type="button" disabled={busy || !kiriman} onClick={simpan}
                className="rounded-md bg-blue-700 px-4 py-2 text-sm font-medium text-white hover:bg-blue-800 disabled:opacity-50">
          {busy ? 'Menyimpan...' : 'Simpan'}
        </button>
      </div>
    </div>
  )
}
