/**
 * Permintaan Barang - bentuk pengisiannya mengikuti Accurate.
 *
 * Yang lama: satu KARTU bertumpuk per baris barang, dengan tombol "Tambah
 * Item" yang menerbitkan kartu baru, label besar-besar, dan daftar barang yang
 * diambil dari `/api/materials` TANPA per_page - bawaannya 20 baris, dari
 * 1.400-an barang Fengsheng. Barang yang mau diminta hampir pasti tidak ada di
 * pilihannya, dan tidak ada apa pun di layar yang memberi tahu kenapa.
 *
 * Yang sekarang, sama seperti Accurate: kepala dokumen ringkas di atas, lalu
 * SATU tabel yang diisi per sel. Baris kosong di bawah selalu ada - begitu
 * barangnya dipilih, baris kosong berikutnya muncul sendiri, jadi tidak ada
 * tombol "tambah baris" yang perlu dicari. Satuan terisi sendiri dari
 * barangnya, stok gudang tercetak di sebelahnya (Accurate menyebutnya kuantitas
 * gudang), dan tombol "Ambil" mengisi barisnya dari BOM SPK - itu idiom
 * Accurate: Ambil mengisi formulir, bukan langsung membuat dokumen.
 *
 * Diminta pemilik 2026-12-10: "cara inputnya masih ga sama dengan accurate".
 */
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowDownOnSquareIcon, TrashIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import SearchableSelect from '../../components/SearchableSelect'
import NumberInput from '../../components/ui/NumberInput'
import { PageHeader } from '../../components/ui/PageKit'
import { showError, showSuccess } from '../../components/ui'

interface Bahan { id: number; code: string; name: string; uom: string | null; category: string | null; stock_available: number }
interface Spk { id: number; wo_number: string; quantity: number; uom: string | null; product_code: string | null; product_name: string | null }
interface Lokasi { id: number; label: string; zone_type: string | null }

interface Baris {
  material_id: number | null
  description: string
  required_quantity: string
  uom: string
  warehouse_location_id: number | null
  notes: string
  /** Terisi kalau barisnya datang dari BOM - dipakai untuk catatan di layar saja. */
  bom_quantity?: number
}

const KOSONG: Baris = {
  material_id: null, description: '', required_quantity: '', uom: '',
  warehouse_location_id: null, notes: '',
}

const hariIni = () => new Date().toISOString().slice(0, 10)
const angka = (n: number, d = 4) => n.toLocaleString('id-ID', { maximumFractionDigits: d })

const JENIS = [
  { value: 'production', label: 'Produksi' },
  { value: 'maintenance', label: 'Perawatan' },
  { value: 'rework', label: 'Pengerjaan ulang' },
  { value: 'sample', label: 'Sampel / uji' },
]
const PRIORITAS = [
  { value: 'low', label: 'Rendah' },
  { value: 'normal', label: 'Normal' },
  { value: 'high', label: 'Tinggi' },
  { value: 'urgent', label: 'Sangat mendesak' },
]

export default function MaterialIssueForm() {
  const navigate = useNavigate()

  const [bahan, setBahan] = useState<Bahan[]>([])
  const [spks, setSpks] = useState<Spk[]>([])
  const [lokasi, setLokasi] = useState<Lokasi[]>([])
  const [memuat, setMemuat] = useState(true)

  const [spk, setSpk] = useState<number | null>(null)
  const [jenis, setJenis] = useState('production')
  const [prioritas, setPrioritas] = useState('normal')
  const [tanggal, setTanggal] = useState(hariIni())
  const [perlu, setPerlu] = useState('')
  const [departemen, setDepartemen] = useState('')
  const [catatan, setCatatan] = useState('')

  const [baris, setBaris] = useState<Baris[]>([{ ...KOSONG }])
  // Nomor dokumennya kelihatan sejak formulirnya dibuka, seperti Accurate - dan
  // ikut berubah kalau tanggalnya dipindah ke bulan lain, karena periode
  // nomornya mengikuti tanggal dokumen. Yang terbit sungguhan saat disimpan.
  const [nomor, setNomor] = useState('')
  const [ambilBusy, setAmbilBusy] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    axiosInstance.get('/api/production/material-issues/pilihan')
      .then((r) => {
        setBahan(r.data.materials || [])
        setSpks(r.data.work_orders || [])
        setLokasi(r.data.locations || [])
      })
      .catch(() => showError('Daftar barang dan SPK gagal dimuat'))
      .finally(() => setMemuat(false))
  }, [])

  useEffect(() => {
    axiosInstance.get('/api/production/material-issues/next-number', { params: { tanggal } })
      .then((r) => setNomor(r.data.next_number || ''))
      .catch(() => setNomor(''))
  }, [tanggal])

  const petaBahan = useMemo(() => new Map(bahan.map((b) => [b.id, b])), [bahan])
  const spkDipilih = useMemo(() => spks.find((s) => s.id === spk) || null, [spks, spk])
  const pilihanBahan = useMemo(
    () => bahan.map((b) => ({ id: b.id, code: b.code, name: b.name })), [bahan])

  /** Baris terakhir selalu kosong: begitu diisi, baris berikutnya muncul sendiri. */
  const ubah = (i: number, isi: Partial<Baris>) => {
    setBaris((lama) => {
      const baru = lama.map((b, n) => (n === i ? { ...b, ...isi } : b))
      const akhir = baru[baru.length - 1]
      if (akhir.material_id || akhir.description.trim() || akhir.required_quantity) {
        baru.push({ ...KOSONG })
      }
      return baru
    })
  }

  const pilihBahan = (i: number, id: number | string | null) => {
    const b = id ? petaBahan.get(Number(id)) : undefined
    ubah(i, {
      material_id: b ? b.id : null,
      description: b ? b.name : '',
      uom: b?.uom || '',
    })
  }

  const hapus = (i: number) => setBaris((lama) => {
    const sisa = lama.filter((_, n) => n !== i)
    return sisa.length ? sisa : [{ ...KOSONG }]
  })

  /** Idiom Accurate: "Ambil" MENGISI formulirnya, yang mengisi masih bisa mengubah. */
  const ambilBom = async () => {
    if (!spk) return showError('Pilih SPK dulu, barisnya diambil dari BOM SPK itu')
    setAmbilBusy(true)
    try {
      const r = await axiosInstance.get(`/api/production/material-issues/bom-lines/${spk}`)
      const garis = (r.data.lines || []).filter((l: any) => l.required_quantity > 0)
      if (!garis.length) {
        return showError(r.data.message
          || 'Tidak ada sisa kebutuhan BOM untuk SPK ini - semuanya sudah pernah diminta')
      }
      setBaris([
        ...garis.map((l: any) => ({
          material_id: l.material_id,
          description: l.description,
          required_quantity: String(l.required_quantity),
          uom: l.uom || '',
          warehouse_location_id: null,
          notes: '',
          bom_quantity: l.bom_quantity,
        })),
        { ...KOSONG },
      ])
      showSuccess(`${garis.length} baris diambil dari BOM ${r.data.bom_name || ''}`.trim())
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Gagal mengambil baris dari BOM')
    } finally { setAmbilBusy(false) }
  }

  const terisi = useMemo(
    () => baris.filter((b) => b.material_id && Number(b.required_quantity) > 0), [baris])
  const totalQty = terisi.reduce((t, b) => t + Number(b.required_quantity || 0), 0)
  // Satuan boleh bercampur dalam satu permintaan, jadi totalnya hanya berarti
  // kalau satuannya sama - kalau tidak, satuannya tidak ditulis.
  const satuanSama = terisi.length > 0 && terisi.every((b) => b.uom === terisi[0].uom)

  const simpan = async (lanjutBaru: boolean) => {
    if (!spk) return showError('Pilih SPK yang bahannya diminta')
    if (!terisi.length) return showError('Isi minimal satu barang beserta jumlahnya')
    const setengah = baris.find((b) => (b.material_id && !(Number(b.required_quantity) > 0))
      || (!b.material_id && Number(b.required_quantity) > 0))
    if (setengah) {
      return showError(setengah.material_id
        ? `${setengah.description}: jumlahnya belum diisi`
        : 'Ada baris berjumlah tapi barangnya belum dipilih')
    }
    setBusy(true)
    try {
      const r = await axiosInstance.post('/api/production/material-issues', {
        work_order_id: spk, issue_date: tanggal, required_date: perlu || undefined,
        issue_type: jenis, priority: prioritas, department: departemen || undefined,
        notes: catatan || undefined,
        items: terisi.map((b) => ({
          material_id: b.material_id, description: b.description,
          required_quantity: Number(b.required_quantity), uom: b.uom,
          warehouse_location_id: b.warehouse_location_id || undefined,
          notes: b.notes || undefined,
        })),
      })
      const nomorBaru = r.data?.data?.issue_number || r.data?.issue_number || ''
      showSuccess(`Permintaan ${nomorBaru} disimpan`.replace('  ', ' '))
      if (lanjutBaru) {
        setBaris([{ ...KOSONG }]); setCatatan(''); setPerlu('')
        // Nomor yang tadi ditampilkan sudah terpakai - pratinjaunya dimajukan.
        axiosInstance.get('/api/production/material-issues/next-number', { params: { tanggal } })
          .then((n) => setNomor(n.data.next_number || '')).catch(() => setNomor(''))
      } else {
        const id = r.data?.data?.id || r.data?.id
        navigate(id ? `/app/production/material-issues/${id}` : '/app/production/material-issues')
      }
    } catch (e: any) {
      showError(e?.response?.data?.error || e?.response?.data?.message
        || 'Permintaan gagal disimpan')
    } finally { setBusy(false) }
  }

  const inp = 'w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white'
  const sel = 'w-full rounded-md border border-gray-300 bg-white px-2 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white'
  const lbl = 'mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400'
  const th = 'px-2 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400'

  return (
    <div className="space-y-4 p-6">
      <PageHeader
        eyebrow="PRODUKSI · PERMINTAAN BARANG"
        title="Permintaan Barang Baru"
        subtitle="Produksi meminta bahan ke gudang — nomornya terbit sendiri saat disimpan, mengikuti tanggal dokumennya"
        actions={nomor ? (
          <span className="rounded-md bg-gray-100 px-3 py-1.5 text-sm font-medium tabular-nums text-gray-700 dark:bg-gray-700 dark:text-gray-200"
                title="Nomor yang akan dipakai. Terbit sungguhan saat disimpan.">
            {nomor}
          </span>
        ) : undefined}
      />

      <div className="fn-card space-y-3 p-4">
        <div className="grid gap-3 md:grid-cols-3">
          <div className="md:col-span-2">
            <label className={lbl}>SPK *</label>
            <SearchableSelect
              options={spks.map((s) => ({ id: s.id, code: s.wo_number, name: s.product_name || '' }))}
              value={spk}
              onChange={(v) => setSpk(v ? Number(v) : null)}
              placeholder={memuat ? 'Memuat SPK...' : 'Cari nomor SPK atau nama produk'}
            />
            {spkDipilih && (
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                {spkDipilih.product_code ? `${spkDipilih.product_code} — ` : ''}
                {spkDipilih.product_name} · rencana {angka(spkDipilih.quantity, 2)} {spkDipilih.uom}
              </p>
            )}
          </div>
          <div>
            <label className={lbl}>Tanggal *</label>
            <input type="date" className={inp} value={tanggal} max={hariIni()}
                   onChange={(e) => setTanggal(e.target.value)} />
          </div>
          <div>
            <label className={lbl}>Jenis permintaan</label>
            <select className={inp} value={jenis} onChange={(e) => setJenis(e.target.value)}>
              {JENIS.map((j) => <option key={j.value} value={j.value}>{j.label}</option>)}
            </select>
          </div>
          <div>
            <label className={lbl}>Tanggal diperlukan</label>
            <input type="date" className={inp} value={perlu} min={tanggal}
                   onChange={(e) => setPerlu(e.target.value)} />
          </div>
          <div>
            <label className={lbl}>Prioritas</label>
            <select className={inp} value={prioritas} onChange={(e) => setPrioritas(e.target.value)}>
              {PRIORITAS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
            </select>
          </div>
          <div className="md:col-span-2">
            <label className={lbl}>Keterangan</label>
            <input className={inp} value={catatan} onChange={(e) => setCatatan(e.target.value)}
                   placeholder="Mis. untuk batch pertama, bahan trial" />
          </div>
          <div>
            <label className={lbl}>Departemen / bagian</label>
            <input className={inp} value={departemen} onChange={(e) => setDepartemen(e.target.value)} />
          </div>
        </div>
      </div>

      <div className="fn-card p-0">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-gray-200 px-4 py-3 dark:border-gray-700">
          <div>
            <h2 className="text-sm font-semibold text-gray-900 dark:text-white">Barang yang diminta</h2>
            <p className="text-xs text-gray-500 dark:text-gray-400">
              Pilih barangnya, satuannya terisi sendiri. Baris baru muncul sendiri begitu baris terakhir diisi.
            </p>
          </div>
          <button type="button" onClick={ambilBom} disabled={ambilBusy || !spk}
                  title={spk ? 'Isi barisnya dari BOM SPK ini' : 'Pilih SPK dulu'}
                  className="inline-flex items-center gap-1.5 rounded-md border border-emerald-600 px-3 py-1.5 text-sm font-medium text-emerald-700 hover:bg-emerald-50 disabled:opacity-50 dark:border-emerald-700 dark:text-emerald-300 dark:hover:bg-emerald-900/20">
            <ArrowDownOnSquareIcon className="h-4 w-4" />
            {ambilBusy ? 'Mengambil...' : 'Ambil dari BOM SPK'}
          </button>
        </div>

        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 text-sm dark:divide-gray-700">
            <thead className="bg-gray-50 dark:bg-gray-900"><tr>
              <th className={`${th} w-10 text-right`}>#</th>
              <th className={`${th} min-w-[18rem]`}>Barang</th>
              <th className={`${th} w-36 text-right`}>Kuantitas</th>
              <th className={`${th} w-20`}>Satuan</th>
              <th className={`${th} w-32 text-right`}>Stok gudang</th>
              <th className={`${th} min-w-[12rem]`}>Gudang diminta</th>
              <th className={`${th} min-w-[10rem]`}>Keterangan</th>
              <th className={`${th} w-10`}></th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {baris.map((b, i) => {
                const m = b.material_id ? petaBahan.get(b.material_id) : undefined
                const q = Number(b.required_quantity) || 0
                const kurang = m ? q > m.stock_available + 0.0001 : false
                const terakhir = i === baris.length - 1
                return (
                  <tr key={i} className={terakhir ? 'bg-gray-50/60 dark:bg-gray-900/30' : ''}>
                    <td className="px-2 py-1.5 text-right text-xs text-gray-400">{terakhir ? '' : i + 1}</td>
                    <td className="px-2 py-1.5">
                      <SearchableSelect
                        options={pilihanBahan}
                        value={b.material_id}
                        onChange={(v) => pilihBahan(i, v)}
                        placeholder={memuat ? 'Memuat barang...' : 'Ketik kode atau nama barang'}
                      />
                    </td>
                    <td className="px-2 py-1.5">
                      <NumberInput className={`${sel} text-right ${kurang ? 'border-amber-400' : ''}`}
                                   value={b.required_quantity}
                                   onChange={(e: any) => ubah(i, { required_quantity: e.target.value })} />
                      {b.bom_quantity !== undefined && b.bom_quantity !== q && (
                        <p className="mt-0.5 text-[11px] text-gray-400">BOM: {angka(b.bom_quantity)}</p>
                      )}
                    </td>
                    <td className="px-2 py-1.5 text-gray-600 dark:text-gray-300">{b.uom || '-'}</td>
                    <td className="px-2 py-1.5 text-right tabular-nums">
                      {m ? (
                        <span className={kurang ? 'text-amber-700 dark:text-amber-300' : 'text-gray-600 dark:text-gray-300'}>
                          {angka(m.stock_available)}
                        </span>
                      ) : <span className="text-gray-300">-</span>}
                      {kurang && <p className="text-[11px] text-amber-700 dark:text-amber-300">kurang {angka(q - m!.stock_available)}</p>}
                    </td>
                    <td className="px-2 py-1.5">
                      <select className={sel} value={b.warehouse_location_id ?? ''}
                              onChange={(e) => ubah(i, { warehouse_location_id: e.target.value ? Number(e.target.value) : null })}>
                        <option value="">Gudang mana saja</option>
                        {lokasi.filter((l) => l.zone_type !== 'production').map((l) => (
                          <option key={l.id} value={l.id}>{l.label}</option>
                        ))}
                      </select>
                    </td>
                    <td className="px-2 py-1.5">
                      <input className={sel} value={b.notes}
                             onChange={(e) => ubah(i, { notes: e.target.value })} />
                    </td>
                    <td className="px-2 py-1.5">
                      {!terisi.length || terakhir ? null : (
                        <button type="button" onClick={() => hapus(i)} title="Hapus baris"
                                className="text-gray-400 hover:text-rose-600">
                          <TrashIcon className="h-4 w-4" />
                        </button>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
            <tfoot className="bg-gray-50 dark:bg-gray-900"><tr>
              <td colSpan={2} className="px-2 py-2 text-xs text-gray-500 dark:text-gray-400">
                {terisi.length} baris terisi
              </td>
              <td className="px-2 py-2 text-right text-sm font-semibold tabular-nums">
                {angka(totalQty)}
              </td>
              <td className="px-2 py-2 text-xs text-gray-500 dark:text-gray-400">
                {satuanSama ? terisi[0].uom : 'campuran'}
              </td>
              <td colSpan={4} />
            </tr></tfoot>
          </table>
        </div>
      </div>

      <p className="text-xs text-gray-500 dark:text-gray-400">
        Permintaan ini belum menggerakkan stok. Setelah disetujui, gudang menyerahkan bahannya
        lewat Kirim Barang ke Area Produksi, produksi menerimanya, lalu mencatat Pemakaian Barang
        atas yang benar-benar dipakai.
      </p>

      <div className="flex flex-wrap justify-end gap-2">
        <Link to="/app/production/material-issues"
              className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-gray-600 dark:text-gray-200">Batal</Link>
        <button type="button" disabled={busy} onClick={() => simpan(true)}
                className="rounded-md border border-emerald-600 px-4 py-2 text-sm font-medium text-emerald-700 hover:bg-emerald-50 disabled:opacity-50 dark:border-emerald-700 dark:text-emerald-300 dark:hover:bg-emerald-900/20">
          Simpan &amp; buat lagi
        </button>
        <button type="button" disabled={busy} onClick={() => simpan(false)}
                className="rounded-md bg-emerald-700 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-800 disabled:opacity-50">
          {busy ? 'Menyimpan...' : 'Simpan'}
        </button>
      </div>
    </div>
  )
}
