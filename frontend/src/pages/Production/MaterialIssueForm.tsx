/**
 * Permintaan Barang - disamakan dengan Accurate Online, dari tangkapan layar
 * Accurate milik PT Falmaco (2026-12-10), bukan dari ingatan.
 *
 * Bentuk aslinya di sana:
 *
 *   Tanggal *  [__________]                 Nomor # * [saklar] [_________]
 *   Tipe Permintaan [Kirim Barang] [GUDANG EPD]              [Ambil v]
 *   ------------------------------------------------------------------
 *   [Cari/Pilih Barang & Jasa...  ]            Q   1 Barang (6) *
 *   | Nama Barang | Kode # | Kuantitas | Satuan | Tgl Diminta |
 *
 * Tiga hal yang buatan saya sebelumnya salah dan dibetulkan di sini:
 *
 * 1. BARANGNYA DICARI DI SATU KOTAK DI ATAS TABEL, dan hasil pilihannya jadi
 *    baris. Sebelumnya tiap baris punya pemilihnya sendiri - itu bentuk lain
 *    sama sekali, dan itu yang paling terasa "bukan Accurate".
 * 2. Kolomnya persis: Nama Barang, Kode #, Kuantitas, Satuan, Tgl Diminta.
 *    Tanggal diminta ada PER BARIS, bukan satu untuk seluruh dokumen.
 * 3. Gudang yang diminta mengirim ada di KEPALA dokumen, sebelah Tipe
 *    Permintaan - bukan kolom per baris.
 *
 * Yang sengaja beda, dan alasannya: Tipe Permintaan di sini tetap "Kirim
 * Barang" karena pembelian punya modulnya sendiri (Permintaan Pembelian/PR);
 * SPK boleh kosong seperti Accurate, tapi kalau diisi tombol Ambil bisa
 * mengisikan barisnya dari BOM SPK itu - penghematan yang tidak ada di
 * Accurate karena Accurate memang tidak mengenal SPK.
 */
import { faktorSatuan, kunciSatuan, useSatuanBarang } from '../../hooks/useSatuanBarang'
import { useEffect, useMemo, useState } from 'react'
import { reloadList, useItemsChanged } from '../../utils/itemsChanged';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { MagnifyingGlassIcon, TrashIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import SearchableSelect from '../../components/SearchableSelect'
import NumberInput from '../../components/ui/NumberInput'
import { PageHeader } from '../../components/ui/PageKit'
import { showError, showSuccess } from '../../components/ui'

/** Bahan, atau barang setengah jadi (kain/roll buatan sendiri) yang tercatat sebagai produk. */
interface Bahan { id: number; produk?: boolean; code: string; name: string; uom: string | null; stock_available: number }
interface Spk { id: number; wo_number: string; product_code: string | null; product_name: string | null }
interface Gudang { id: number; code: string; name: string; zone_type: string | null }

/** Bon harian yang sudah ada untuk gudang -> area produksi hari ini. */
interface BonHariIni {
  id: number
  issue_number: string
  items: { line_number: number; description: string; required_quantity: number; uom: string
    entered_qty: number | null; entered_uom: string | null; issued_quantity: number }[]
}

interface Baris {
  material_id: number | null
  product_id?: number | null
  item_code: string
  item_name: string
  spesifikasi: string
  /** Satuan dasar (satuan stok) barangnya. */
  uom: string
  /** Satuan yang dipilih saat mengisi - hanya dari master barangnya. */
  satuan: string
  /** Kuantitas dalam `satuan`. */
  quantity: string
  tgl_diminta: string
  /** Kebutuhan menurut BOM, dicetak kecil kalau angkanya diubah tangan. */
  bom_quantity?: number
}

const susunBahan = (d: any): Bahan[] => [...(d.materials || []),
  ...(d.products || []).map((p: any) => ({ ...p, produk: true }))]
const kunciBahan = (b: Bahan) => `${b.produk ? 'p' : 'm'}:${b.id}`

const hariIni = () => new Date().toISOString().slice(0, 10)
const angka = (n: number, d = 4) => n.toLocaleString('id-ID', { maximumFractionDigits: d })

export default function MaterialIssueForm() {
  const navigate = useNavigate()
  // Mode ubah: /material-issues/:id/edit. Hanya yang masih draft ('pending')
  // yang boleh - setelah di-approve stoknya sudah dipesan FIFO, dan server
  // menolaknya (409). Lihat update_material_issue() di routes/material_issue.py.
  const { id: idUbah } = useParams()
  const ubahMode = !!idUbah

  const [bahan, setBahan] = useState<Bahan[]>([])
  const [spks, setSpks] = useState<Spk[]>([])
  const [gudang, setGudang] = useState<Gudang[]>([])
  const [memuat, setMemuat] = useState(true)

  const [tanggal, setTanggal] = useState(hariIni())
  const [nomorOtomatis, setNomorOtomatis] = useState(true)
  const [nomor, setNomor] = useState('')
  const [nomorManual, setNomorManual] = useState('')
  const [dariGudang, setDariGudang] = useState<number | null>(null)
  const [keGudang, setKeGudang] = useState<number | null>(null)

  const [spk, setSpk] = useState<number | null>(null)
  const [prioritas, setPrioritas] = useState('normal')
  const [catatan, setCatatan] = useState('')
  const [infoLain, setInfoLain] = useState(false)

  const [baris, setBaris] = useState<Baris[]>([])
  // Satu bon per hari untuk tiap gudang -> Area Produksi (keputusan pemilik
  // 2026-12-14): produksi meminta berulang sepanjang hari, jadi isian berikutnya
  // DITAMBAHKAN ke bon hari itu. `?tambah=<id>` datang dari tombol di detail bon.
  const [params] = useSearchParams()
  const [bonAda, setBonAda] = useState<BonHariIni | null>(null)
  const [ambilBusy, setAmbilBusy] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    axiosInstance.get('/api/production/material-issues/pilihan')
      .then((r) => {
        setBahan(susunBahan(r.data))
        setSpks(r.data.work_orders || [])
        setGudang(r.data.zones || [])
      })
      .catch(() => showError('Daftar barang dan gudang gagal dimuat'))
      .finally(() => setMemuat(false))
  }, [])

  // Items added while this screen is open show up right away.
  useItemsChanged(() => reloadList('/api/production/material-issues/pilihan', (d) => setBahan(susunBahan(d))));

  // Nomornya kelihatan sejak formulirnya dibuka dan ikut periode tanggalnya.
  // Dalam mode ubah nomornya sudah ada - tidak boleh ditimpa nomor berikutnya.
  useEffect(() => {
    if (ubahMode) return
    axiosInstance.get('/api/production/material-issues/next-number', { params: { tanggal } })
      .then((r) => setNomor(r.data.next_number || ''))
      .catch(() => setNomor(''))
  }, [tanggal, ubahMode])

  useEffect(() => {
    if (!ubahMode) return
    axiosInstance.get(`/api/production/material-issues/${idUbah}`)
      .then((r) => {
        const d = r.data?.data || r.data?.material_issue || r.data
        if (d.status && d.status !== 'pending') {
          showError('Permintaan ini sudah diproses — hanya yang masih draft yang bisa diubah')
          return navigate(`/app/production/material-issues/${idUbah}`)
        }
        setNomor(d.issue_number || '')
        setTanggal((d.issue_date || '').slice(0, 10) || hariIni())
        setDariGudang(d.from_zone_id ?? null)
        setKeGudang(d.to_zone_id ?? null)
        setSpk(d.work_order_id ?? null)
        setPrioritas(d.priority || 'normal')
        setCatatan(d.notes || '')
        setBaris((d.items || []).map((i: any) => ({
          material_id: i.material_id, product_id: i.product_id, item_code: i.item_code || '',
          item_name: i.description || i.material_name || '',
          spesifikasi: i.specification || '', uom: i.uom || '',
          satuan: i.entered_uom || i.uom || '',
          quantity: String(i.entered_uom ? i.entered_qty : (i.required_quantity ?? '')),
          tgl_diminta: (i.required_date || d.issue_date || '').slice(0, 10),
        })))
      })
      .catch(() => showError('Permintaan gagal dimuat'))
  }, [idUbah, ubahMode, navigate])

  useEffect(() => {
    const id = params.get('tambah')
    if (!id || ubahMode) return
    axiosInstance.get(`/api/production/material-issues/${id}`)
      .then((r) => {
        const d = r.data?.data || r.data?.material_issue || r.data
        setDariGudang(d.from_zone_id ?? null)
        setKeGudang(d.to_zone_id ?? null)
      })
      .catch(() => showError('Bon yang mau ditambah gagal dimuat'))
  }, [params, ubahMode])

  const cariBon = () => {
    const tujuan = gudang.find((g) => g.id === keGudang)
    if (ubahMode || !dariGudang || !keGudang || tanggal !== hariIni() || tujuan?.zone_type !== 'production') {
      setBonAda(null); return
    }
    axiosInstance.get('/api/production/material-issues/bon-hari-ini',
      { params: { from_zone_id: dariGudang, to_zone_id: keGudang } })
      .then((r) => setBonAda(r.data.bon || null))
      .catch(() => setBonAda(null))
  }
  useEffect(cariBon, [dariGudang, keGudang, tanggal, gudang, ubahMode]) // eslint-disable-line react-hooks/exhaustive-deps

  const petaBahan = useMemo(() => new Map(bahan.map((b) => [kunciBahan(b), b])), [bahan])
  const spkDipilih = useMemo(() => spks.find((s) => s.id === spk) || null, [spks, spk])
  // Stok ikut tertulis di pilihannya - Accurate tidak punya kolom stok di
  // tabelnya, tapi yang meminta tetap perlu tahu barangnya ada atau tidak.
  const pilihanBahan = useMemo(() => bahan.map((b) => ({
    id: kunciBahan(b), code: b.code,
    name: `${b.name}${b.stock_available > 0 ? `  ·  stok ${angka(b.stock_available)} ${b.uom || ''}` : '  ·  stok kosong'}`,
  })), [bahan])

  /** Kotak "Cari/Pilih Barang & Jasa": yang dipilih jadi baris baru di bawah. */
  const tambahBaris = (id: number | string | null) => {
    const b = id ? petaBahan.get(String(id)) : undefined
    if (!b) return
    // Barang yang sudah ada = baris tambahan (mis. per roll), ditaruh di bawah kembarannya.
    const kembar = baris.map((x) => kunciSatuan(x) === kunciBahan(b)).lastIndexOf(true)
    if (kembar >= 0) return pecah(kembar)
    setBaris((lama) => [...lama, {
      material_id: b.produk ? null : b.id, product_id: b.produk ? b.id : null, item_code: b.code, item_name: b.name, spesifikasi: '',
      uom: b.uom || '', satuan: b.uom || '', quantity: '', tgl_diminta: tanggal,
    }])
  }

  const ubah = (i: number, isi: Partial<Baris>) =>
    setBaris((lama) => lama.map((b, n) => (n === i ? { ...b, ...isi } : b)))
  /** Baris baru di bawah baris `i`: barang sama, kuantitasnya diisi sendiri. */
  const pecah = (i: number) => setBaris((lama) => [...lama.slice(0, i + 1),
    { ...lama[i], quantity: '', bom_quantity: undefined }, ...lama.slice(i + 1)])
  const hapus = (i: number) => setBaris((lama) => lama.filter((_, n) => n !== i))

  /** Ambil: mengisi barisnya dari BOM SPK, bukan membuat dokumen sendiri. */
  const ambilBom = async () => {
    if (!spk) return showError('Pilih SPK dulu di Info lainnya - barisnya diambil dari BOM SPK itu')
    setAmbilBusy(true)
    try {
      const r = await axiosInstance.get(`/api/production/material-issues/bom-lines/${spk}`)
      const garis = (r.data.lines || []).filter((l: any) => l.required_quantity > 0)
      if (!garis.length) {
        return showError(r.data.message
          || 'Tidak ada sisa kebutuhan BOM untuk SPK ini - semuanya sudah pernah diminta')
      }
      setBaris(garis.map((l: any) => ({
        material_id: l.material_id, item_code: l.item_code || '', item_name: l.description,
        spesifikasi: '', uom: l.uom || '', satuan: l.uom || '', quantity: String(l.required_quantity),
        tgl_diminta: tanggal, bom_quantity: l.bom_quantity,
      })))
      showSuccess(`${garis.length} barang diambil dari BOM ${r.data.bom_name || ''}`.trim())
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Gagal mengambil baris dari BOM')
    } finally { setAmbilBusy(false) }
  }

  // Pilihan satuan per baris, dari master barangnya.
  const opsiSatuan = useSatuanBarang(baris)
  const faktor = (b: Baris) => faktorSatuan(opsiSatuan[kunciSatuan(b)], b.satuan)

  const terisi = useMemo(() => baris.filter((b) => Number(b.quantity) > 0), [baris])
  const jumlahBarang = new Set(baris.map(kunciSatuan)).size
  /** Jumlah dasar barang ini dari baris pertama sampai baris `i`: stoknya dipakai bersama. */
  const sampaiBaris = (i: number) => baris.slice(0, i + 1)
    .filter((b) => kunciSatuan(b) === kunciSatuan(baris[i]))
    .reduce((t, b) => t + (Number(b.quantity) || 0) * faktor(b), 0)
  const totalQty = terisi.reduce((t, b) => t + Number(b.quantity || 0), 0)

  const simpan = async (lanjutBaru: boolean) => {
    if (!dariGudang) return showError('Pilih gudang yang diminta mengirim barangnya')
    if (!baris.length) return showError('Belum ada barang. Cari barangnya di kotak pencarian di atas tabel.')
    const kosong = baris.find((b) => !(Number(b.quantity) > 0))
    if (kosong) return showError(`${kosong.item_name}: kuantitasnya belum diisi`)
    if (!ubahMode && !bonAda && !nomorOtomatis && !nomorManual.trim()) return showError('Nomor permintaannya belum diisi')
    setBusy(true)
    try {
      const isi = {
        from_zone_id: dariGudang, to_zone_id: keGudang || undefined,
        issue_date: tanggal, work_order_id: spk || undefined,
        priority: prioritas, notes: catatan || undefined,
        items: baris.map((b) => ({
          material_id: b.material_id || undefined, product_id: b.material_id ? undefined : b.product_id,
          description: b.item_name.trim() || petaBahan.get(kunciSatuan(b))?.name,
          // Jumlah dasar dikirim juga untuk server lama; server menghitung ulang
          // dari entered_* dan tidak mempercayai angka ini.
          required_quantity: Number(b.quantity) * faktor(b), uom: b.uom,
          ...(b.satuan && b.satuan.toLowerCase() !== (b.uom || '').toLowerCase()
            ? { entered_qty: Number(b.quantity), entered_uom: b.satuan } : {}),
          specification: b.spesifikasi || undefined,
          required_date: b.tgl_diminta || undefined,
        })),
      }
      const r = ubahMode
        ? await axiosInstance.put(`/api/production/material-issues/${idUbah}`, isi)
        : bonAda
          ? await axiosInstance.post(`/api/production/material-issues/${bonAda.id}/tambah`, { items: isi.items })
          : await axiosInstance.post('/api/production/material-issues', {
            issue_number: nomorOtomatis ? undefined : nomorManual.trim(), ...isi })
      const nomorBaru = r.data?.data?.issue_number || r.data?.issue_number || ''
      showSuccess(r.data?.message || `Permintaan ${nomorBaru} disimpan`.replace('  ', ' '))
      if (ubahMode) {
        navigate(`/app/production/material-issues/${idUbah}`)
      } else if (lanjutBaru) {
        setBaris([]); setCatatan(''); setNomorManual('')
        cariBon()
        axiosInstance.get('/api/production/material-issues/next-number', { params: { tanggal } })
          .then((n) => setNomor(n.data.next_number || '')).catch(() => setNomor(''))
      } else {
        const id = r.data?.data?.id || r.data?.id
        navigate(id ? `/app/production/material-issues/${id}` : '/app/production/material-issues')
      }
    } catch (e: any) {
      // Bon hari itu ternyata baru saja dibuat orang lain: pakai bon itu.
      if (e?.response?.status === 409 && e?.response?.data?.bon_id) cariBon()
      showError(e?.response?.data?.error || e?.response?.data?.message
        || 'Permintaan gagal disimpan')
    } finally { setBusy(false) }
  }

  const kotak = 'w-full rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white'
  const mati = 'w-full rounded-md border border-gray-200 bg-gray-50 px-3 py-1.5 text-sm text-gray-600 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-300'
  const lbl = 'text-sm text-gray-600 dark:text-gray-300'
  const th = 'px-3 py-2 text-xs font-medium text-white'

  return (
    <div className="space-y-4 p-6">
      <PageHeader
        eyebrow="PERSEDIAAN · PERMINTAAN BARANG"
        title={ubahMode ? `Ubah Permintaan ${nomor}` : bonAda ? `Tambah ke Bon ${bonAda.issue_number}` : 'Permintaan Barang'}
        subtitle={ubahMode
          ? 'Masih draft, jadi isinya boleh dibetulkan. Setelah disetujui stoknya sudah dipesan dan tidak bisa diubah lagi.'
          : 'Minta barang dikirim dari gudang lain. Permintaan belum menggerakkan stok — gudang mengirimnya lewat Pemindahan Barang.'}
      />

      {/* Kepala dokumen - tata letaknya mengikuti Accurate: tanggal & tipe di
          kiri, nomor di kanan, tombol Ambil di kanan bawah kepala. */}
      <div className="fn-card p-4">
        <div className="grid gap-x-8 gap-y-3 lg:grid-cols-2">
          <div className="grid grid-cols-[9rem_1fr] items-center gap-3">
            <label className={lbl}>Tanggal <span className="text-rose-500">*</span></label>
            <input type="date" className={kotak} value={tanggal} max={hariIni()}
                   onChange={(e) => setTanggal(e.target.value)} />

            <label className={lbl}>Tipe Permintaan</label>
            <div className="grid grid-cols-2 gap-2">
              <input className={mati} value="Kirim Barang" readOnly
                     title="Pembelian barang dicatat di Permintaan Pembelian (PR), bukan di sini" />
              <select className={kotak} value={dariGudang ?? ''}
                      onChange={(e) => setDariGudang(e.target.value ? Number(e.target.value) : null)}>
                <option value="">{memuat ? 'Memuat gudang...' : 'Gudang pengirim *'}</option>
                {gudang.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-[9rem_1fr] items-center gap-3">
            <label className={lbl}>Nomor # <span className="text-rose-500">*</span></label>
            <div className="flex items-center gap-2">
              {bonAda && !ubahMode ? (
                <input className={mati} value={bonAda.issue_number} readOnly
                       title="Permintaan hari ini untuk area ini masuk ke bon yang sama" />
              ) : ubahMode ? (
                <input className={mati} value={nomor} readOnly
                       title="Nomor dokumen tidak diganti dari layar; kalau tanggalnya pindah bulan, nomor otomatis ikut disesuaikan server" />
              ) : (<>
              <button type="button" role="switch" aria-checked={nomorOtomatis}
                      onClick={() => setNomorOtomatis((v) => !v)}
                      title={nomorOtomatis ? 'Nomor otomatis. Klik untuk menulis sendiri.' : 'Nomor ditulis sendiri. Klik untuk kembali otomatis.'}
                      className={`relative h-5 w-10 shrink-0 rounded-full transition-colors ${nomorOtomatis ? 'bg-blue-600' : 'bg-gray-300 dark:bg-gray-600'}`}>
                <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white transition-all ${nomorOtomatis ? 'left-[1.375rem]' : 'left-0.5'}`} />
              </button>
              {nomorOtomatis ? (
                <input className={mati} value={nomor} readOnly />
              ) : (
                <input className={kotak} value={nomorManual} placeholder="Tulis nomornya"
                       onChange={(e) => setNomorManual(e.target.value)} />
              )}
              </>)}
            </div>

            <label className={lbl}>Gudang tujuan</label>
            <select className={kotak} value={keGudang ?? ''}
                    onChange={(e) => setKeGudang(e.target.value ? Number(e.target.value) : null)}>
              <option value="">Belum ditentukan</option>
              {gudang.filter((g) => g.id !== dariGudang).map((g) => (
                <option key={g.id} value={g.id}>{g.name}{g.zone_type === 'production' ? ' (area produksi)' : ''}</option>
              ))}
            </select>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-end gap-2">
          <button type="button" onClick={() => setInfoLain((v) => !v)}
                  className="rounded-md border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700">
            Info lainnya {infoLain ? '▴' : '▾'}
          </button>
          <button type="button" onClick={ambilBom} disabled={ambilBusy}
                  title="Isi barisnya dari BOM SPK yang dipilih di Info lainnya"
                  className="rounded-md border border-blue-500 px-3 py-1.5 text-sm font-medium text-blue-700 hover:bg-blue-50 disabled:opacity-50 dark:border-blue-600 dark:text-blue-300 dark:hover:bg-blue-900/20">
            {ambilBusy ? 'Mengambil...' : 'Ambil ▾'}
          </button>
        </div>

        {bonAda && (
          <div className="mt-3 rounded-md border border-blue-200 bg-blue-50 p-3 text-sm dark:border-blue-800 dark:bg-blue-900/20">
            <p className="font-medium text-blue-900 dark:text-blue-100">
              Bon hari ini untuk area ini sudah ada: {bonAda.issue_number}. Barang yang Anda isi di bawah
              DITAMBAHKAN ke bon itu.
            </p>
            <ul className="mt-2 space-y-0.5 text-xs text-blue-900/80 dark:text-blue-200/80">
              {bonAda.items.map((it) => (
                <li key={it.line_number} className="tabular-nums">
                  {it.line_number}. {it.description} - {(it.entered_uom ? it.entered_qty : it.required_quantity)?.toLocaleString('id-ID')} {it.entered_uom || it.uom}
                  {it.issued_quantity >= it.required_quantity - 0.0001 ? ' (sudah diterima)' : it.issued_quantity > 0 ? ' (diterima sebagian)' : ''}
                </li>
              ))}
            </ul>
          </div>
        )}

        {infoLain && (
          <div className="mt-3 grid gap-3 border-t border-gray-200 pt-3 dark:border-gray-700 md:grid-cols-3">
            <div>
              <label className="mb-1 block text-xs text-gray-500 dark:text-gray-400">SPK (boleh kosong)</label>
              <SearchableSelect
                options={spks.map((s) => ({ id: s.id, code: s.wo_number, name: s.product_name || '' }))}
                value={spk}
                onChange={(v) => setSpk(v ? Number(v) : null)}
                placeholder="Tanpa SPK"
              />
              {spkDipilih && (
                <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                  Tombol Ambil akan mengisi barisnya dari BOM SPK ini.
                </p>
              )}
            </div>
            <div>
              <label className="mb-1 block text-xs text-gray-500 dark:text-gray-400">Prioritas</label>
              <select className={kotak} value={prioritas} onChange={(e) => setPrioritas(e.target.value)}>
                <option value="low">Rendah</option>
                <option value="normal">Normal</option>
                <option value="high">Tinggi</option>
                <option value="urgent">Sangat mendesak</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs text-gray-500 dark:text-gray-400">Keterangan</label>
              <input className={kotak} value={catatan} onChange={(e) => setCatatan(e.target.value)} />
            </div>
          </div>
        )}
      </div>

      {/* Rincian barang */}
      <div className="fn-card p-0">
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="min-w-[18rem] flex-1">
            <SearchableSelect
              options={pilihanBahan}
              value={null}
              onChange={tambahBaris}
              placeholder={memuat ? 'Memuat barang...' : 'Cari/Pilih Barang & Jasa...'}
            />
          </div>
          <div className="flex items-center gap-2">
            <MagnifyingGlassIcon className="h-5 w-5 text-gray-400" />
            {/* Kosong: "Rincian Barang". Terisi: "1 Barang (6)" - persis
                seperti Accurate menuliskannya di atas tabel. */}
            <span className="text-lg font-semibold text-gray-900 dark:text-white">
              {baris.length === 0
                ? 'Rincian Barang'
                : `${jumlahBarang} Barang${totalQty > 0 ? ` (${angka(totalQty)})` : ''}`}
            </span>
            <span className="text-rose-500">*</span>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="bg-slate-600 dark:bg-slate-700"><tr>
              <th className={`${th} text-left`}>Nama Barang</th>
              <th className={`${th} text-left`}>Kode #</th>
              <th className={`${th} text-left`}>Spesifikasi</th>
              <th className={`${th} text-right`}>Jumlah Diminta</th>
              <th className={`${th} text-left`}>Satuan</th>
              <th className={`${th} text-right`} title="Stok barang ini di gudang pengirim">Opening Balance</th>
              <th className={`${th} text-right`} title="Sisa stok gudang kalau permintaan ini dipenuhi penuh">Closing Balance</th>
              <th className={`${th} text-left`}>Tgl Diminta</th>
              <th className={`${th} w-10`}></th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {baris.length === 0 && (
                <tr><td colSpan={9} className="px-4 py-10 text-center text-sm text-gray-500 dark:text-gray-400">
                  Belum ada data
                </td></tr>
              )}
              {baris.map((b, i) => {
                const m = petaBahan.get(kunciSatuan(b))
                const opsi = opsiSatuan[kunciSatuan(b)] || []
                const f = faktor(b)
                const q = (Number(b.quantity) || 0) * f
                const terpakai = sampaiBaris(i)
                const kurang = m ? q > 0 && terpakai > m.stock_available + 0.0001 : false
                return (
                  <tr key={`${kunciSatuan(b)}-${i}`} className="hover:bg-gray-50 dark:hover:bg-gray-700/40">
                    <td className="min-w-[14rem] px-3 py-2">
                      {/* Nama boleh diubah seperti di PO; barangnya tetap kode master yang sama. */}
                      <input className="w-full rounded-md border border-gray-300 px-2 py-1 text-sm text-gray-800 dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200"
                             value={b.item_name}
                             title={m && m.name !== b.item_name ? `Nama di master: ${m.name}` : undefined}
                             onChange={(e) => ubah(i, { item_name: e.target.value })} />
                      <button type="button" onClick={() => pecah(i)}
                              className="mt-1 text-xs text-primary-700 hover:underline dark:text-primary-300">+ Pecah baris</button>
                    </td>
                    <td className="px-3 py-2 tabular-nums text-gray-600 dark:text-gray-300">{b.item_code || '-'}</td>
                    <td className="w-40 px-3 py-2">
                      <input className="w-full rounded-md border border-gray-300 px-2 py-1 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white"
                             value={b.spesifikasi}
                             placeholder="ukuran / warna"
                             onChange={(e) => ubah(i, { spesifikasi: e.target.value })} />
                    </td>
                    <td className="w-36 px-3 py-2">
                      <NumberInput
                        className={`w-full rounded-md border px-2 py-1 text-right dark:bg-gray-800 ${kurang ? 'border-amber-400' : 'border-gray-300 dark:border-gray-600'}`}
                        value={b.quantity}
                        onChange={(e: any) => ubah(i, { quantity: e.target.value })} />
                      {kurang && m && (
                        <p className="mt-0.5 text-[11px] text-amber-700 dark:text-amber-300">
                          kurang {angka(terpakai - m.stock_available)}
                        </p>
                      )}
                      {f !== 1 && Number(b.quantity) > 0 && (
                        <p className="mt-0.5 text-[11px] text-gray-500 dark:text-gray-400">= {angka(q)} {b.uom}</p>
                      )}
                      {b.bom_quantity !== undefined && b.bom_quantity !== q && (
                        <p className="mt-0.5 text-[11px] text-gray-400">BOM: {angka(b.bom_quantity)}</p>
                      )}
                    </td>
                    <td className="px-3 py-2 text-gray-600 dark:text-gray-300">
                      {opsi.length > 1 ? (
                        <select className="rounded-md border border-gray-300 px-1 py-1 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white"
                                value={b.satuan || b.uom} onChange={(e) => ubah(i, { satuan: e.target.value })}
                                aria-label={`Satuan ${b.item_name}`}>
                          {opsi.map((o) => <option key={o.code} value={o.code}>{o.code}</option>)}
                        </select>
                      ) : (b.uom || '-')}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-gray-600 dark:text-gray-300">
                      {m ? angka(m.stock_available) : '-'}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">
                      {m ? (
                        <span className={kurang ? 'text-amber-700 dark:text-amber-300' : 'text-gray-600 dark:text-gray-300'}>
                          {angka(m.stock_available - terpakai)}
                        </span>
                      ) : '-'}
                    </td>
                    <td className="w-44 px-3 py-2">
                      <input type="date" value={b.tgl_diminta} min={tanggal}
                             onChange={(e) => ubah(i, { tgl_diminta: e.target.value })}
                             className="w-full rounded-md border border-gray-300 px-2 py-1 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white" />
                    </td>
                    <td className="px-3 py-2">
                      <button type="button" onClick={() => hapus(i)} title="Hapus baris"
                              className="text-gray-400 hover:text-rose-600">
                        <TrashIcon className="h-4 w-4" />
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      <p className="text-xs text-gray-500 dark:text-gray-400">
        Setelah disimpan, gudang pengirim memprosesnya lewat Pemindahan Barang (Kirim Barang),
        lalu gudang tujuan mencatat Terima Barang. Stoknya bergerak di sana, bukan di dokumen ini.
      </p>

      <div className="flex flex-wrap justify-end gap-2">
        <Link to="/app/production/material-issues"
              className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-gray-600 dark:text-gray-200">Batal</Link>
        {!ubahMode && (
        <button type="button" disabled={busy} onClick={() => simpan(true)}
                className="rounded-md border border-blue-600 px-4 py-2 text-sm font-medium text-blue-700 hover:bg-blue-50 disabled:opacity-50 dark:border-blue-500 dark:text-blue-300 dark:hover:bg-blue-900/20">
          Simpan &amp; buat lagi
        </button>
        )}
        <button type="button" disabled={busy} onClick={() => simpan(false)}
                className="rounded-md bg-blue-700 px-4 py-2 text-sm font-medium text-white hover:bg-blue-800 disabled:opacity-50">
          {busy ? 'Menyimpan...' : 'Simpan'}
        </button>
      </div>
    </div>
  )
}
