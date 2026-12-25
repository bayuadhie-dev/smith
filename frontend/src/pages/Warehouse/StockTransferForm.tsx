import { useEffect, useMemo, useRef, useState } from 'react'
import { faktorSatuan, kunciSatuan, useSatuanBarang } from '../../hooks/useSatuanBarang'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import axiosInstance from '../../utils/axiosConfig'
import { PageHeader } from '../../components/ui/PageKit'
import { showError, showSuccess } from '../../components/ui'
import NumberInput from '../../components/ui/NumberInput'

interface SrcLine { material_id: number | null; product_id: number | null; item_code: string | null; item_name: string; uom: string | null; quantity: number; batch_number: string | null; entered_uom?: string | null }
const kunci = (s: Source) => s.key || `${s.source_type}:${s.source_id}`

interface Source { source_type: string; source_id: number; key?: string; source_number: string; from_location_id: number | null; lines: SrcLine[] }
interface Loc { id: number; location_code: string; zone_name?: string; zone_type?: string; label?: string; item_count?: number; total_qty?: number }

/** Satu baris di layar. `i` menunjuk baris sumbernya; pecahan memakai kunci "i.n". */
interface Baris { l: SrcLine; i: number; k: string }

/** Isi draft dipasangkan ke baris sumber menurut barang DAN batch-nya; baris
 *  kedua dan seterusnya untuk sumber yang sama menjadi pecahan. */
function pasangDraft(sumber: SrcLine[], draft: any[], batchBebas: boolean) {
  const qty: Record<string, string> = {}, batchPilih: Record<string, string> = {}, nama: Record<string, string> = {}, pecahan: Record<number, number[]> = {}
  sumber.forEach((_, i) => { qty[i] = '' })
  for (const d of draft) {
    const sama = (l: SrcLine) => (l.material_id || null) === (d.material_id || null) && (l.product_id || null) === (d.product_id || null)
    const batch = (l: SrcLine) => sama(l) && ((l.batch_number || '') === (d.batch_number || '') || (batchBebas && !l.batch_number))
    const kosong = (i: number) => qty[i] === ''
    // Permintaan per roll punya beberapa baris barang yang sama: isi yang
    // jumlahnya pas dulu, lalu yang masih kosong, baru jadi pecahan.
    let i = sumber.findIndex((l, n) => batch(l) && kosong(n) && Math.abs(l.quantity - Number(d.quantity)) < 0.0001)
    if (i < 0) i = sumber.findIndex((l, n) => batch(l) && kosong(n))
    if (i < 0) i = sumber.findIndex(batch)
    if (i < 0) i = sumber.findIndex((l, n) => sama(l) && kosong(n))
    if (i < 0) i = sumber.findIndex(sama)
    if (i < 0) continue
    let k = String(i)
    if (qty[k] !== '') {
      const n = (pecahan[i] || []).length + 1
      pecahan[i] = [...(pecahan[i] || []), n]
      k = `${i}.${n}`
    }
    qty[k] = String(d.quantity)
    nama[k] = d.item_name
    if (!sumber[i].batch_number && d.batch_number) batchPilih[k] = d.batch_number
  }
  return { qty, nama, pecahan, batchPilih }
}

export default function StockTransferForm() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  // Mode ubah: /warehouse/transfers/:id/edit. Hanya yang masih draft - begitu
  // dikirim stoknya sudah berpindah, dan server menolaknya (409).
  const { id: idUbah } = useParams()
  const ubahMode = !!idUbah
  const [sources, setSources] = useState<Source[]>([])
  const [locs, setLocs] = useState<Loc[]>([])
  const [srcKind, setSrcKind] = useState<'material_issue' | 'grn' | 'packing_list' | 'stok'>(
    params.get('grn') ? 'grn' : params.get('material_issue') ? 'material_issue' : 'stok')
  // Isi gudang asal, dipakai kalau pemindahannya tidak berangkat dari dokumen.
  const [stokAsal, setStokAsal] = useState<SrcLine[]>([])
  const [memuatStok, setMemuatStok] = useState(false)
  const [srcKey, setSrcKey] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [notes, setNotes] = useState('')
  // Tanggal kejadiannya. Pemindahan yang terjadi kemarin harus bisa dicatat
  // bertanggal kemarin, supaya kartu stoknya cocok dengan catatan gudang.
  const [tanggal, setTanggal] = useState(new Date().toISOString().slice(0, 10))
  // qty[i] dalam satuan[i]; satuan kosong = satuan dasar barangnya.
  const [qty, setQty] = useState<Record<string, string>>({})
  const [satuan, setSatuan] = useState<Record<string, string>>({})
  // Nama barang boleh diubah per baris, seperti di PO/Pembelian.
  const [nama, setNama] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [cari, setCari] = useState('')
  /** Baris tambahan per baris sumber: barang dan batch sama, jumlahnya dibagi. */
  const [pecahan, setPecahan] = useState<Record<number, number[]>>({})
  /** Batch yang dipilih per baris, untuk dokumen yang belum menyebut batch-nya. */
  const [batch, setBatch] = useState<Record<string, string>>({})

  useEffect(() => {
    axiosInstance.get('/api/stock-transfers/sources', { params: ubahMode ? { abaikan: idUbah } : {} })
      .then((r) => setSources(r.data.sources || [])).catch(() => showError('Sumber pemindahan gagal dimuat'))
    // Lokasi BESERTA isinya: tanpa ini orang memilih gudang kosong tanpa tahu,
    // lalu layarnya diam saja dan tidak ada yang bisa dipindah.
    axiosInstance.get('/api/stock-transfers/locations').then((r) => setLocs(r.data.locations || [])).catch(() => showError('Daftar lokasi gagal dimuat'))
  }, [ubahMode, idUbah])

  useEffect(() => {
    const g = params.get('grn')
    if (g && sources.some((x) => x.source_type === 'grn' && String(x.source_id) === g)) { setSrcKind('grn'); setSrcKey(`grn:${g}`) }
    // Datang dari halaman Permintaan Barang: nomornya langsung terpilih,
    // supaya gudang tidak perlu mencarinya lagi di daftar.
    const mi = params.get('material_issue')
    if (mi && sources.some((x) => x.source_type === 'material_issue' && String(x.source_id) === mi)) {
      setSrcKind('material_issue'); setSrcKey(`material_issue:${mi}`)
    }
  }, [sources]) // eslint-disable-line react-hooks/exhaustive-deps

  // Draft yang dibuka untuk diubah: isinya dipasang dulu, barisnya menyusul
  // setelah daftar sumbernya datang (lihat efek di bawahnya).
  const [isiAwal, setIsiAwal] = useState<any>(null)
  useEffect(() => {
    if (!ubahMode) return
    axiosInstance.get(`/api/stock-transfers/${idUbah}`)
      .then((r) => {
        const d = r.data
        if (d.status !== 'draft') {
          showError('Pemindahan ini sudah diproses — hanya yang masih draft yang bisa diubah')
          return navigate(`/app/warehouse/transfers/${idUbah}`)
        }
        setFrom(String(d.from_location_id || ''))
        setTo(String(d.to_location_id || ''))
        setNotes(d.notes || '')
        setTanggal((d.transfer_date || '').slice(0, 10) || new Date().toISOString().slice(0, 10))
        setSrcKind(d.source_type === 'manual' || d.source_type === 'production_return'
          ? 'stok' : d.source_type)
        if (d.source_id) setSrcKey(`${d.source_type}:${d.source_id}`)
        setIsiAwal(d)
      })
      .catch(() => showError('Pemindahan gagal dimuat'))
  }, [idUbah, ubahMode, navigate])

  const list = useMemo(() => sources.filter((s) => s.source_type === srcKind), [sources, srcKind])
  const src = useMemo(() => {
    if (srcKind === 'stok') {
      return stokAsal.length
        ? { source_type: 'manual', source_id: 0, source_number: 'Tanpa dokumen', from_location_id: Number(from) || null, lines: stokAsal }
        : null
    }
    return list.find((s) => kunci(s) === srcKey) || null
  }, [list, srcKey, srcKind, stokAsal, from])

  // Stok gudang asal dimuat ulang tiap gudangnya diganti. Sumber dokumen juga
  // memakainya: dari sini pilihan batch per baris berasal.
  useEffect(() => {
    if (!from) { setStokAsal([]); return }
    setMemuatStok(true); setStokAsal([])
    axiosInstance.get(`/api/stock-transfers/location-stock/${from}`)
      .then((r) => setStokAsal(r.data.lines || []))
      .catch(() => showError('Isi gudang asal gagal dimuat'))
      .finally(() => setMemuatStok(false))
  }, [from])

  useEffect(() => {
    setSatuan({}); setNama({}); setPecahan({}); setBatch({}); sudahDialihkan.current = new Set()
    if (!src) { setQty({}); return }
    // Mode ubah: qty-nya dari DOKUMENNYA, bukan dari sisa sumbernya - kalau
    // diisi sisa, angka yang tadi diketik orang ikut tertimpa saat dibuka.
    if (ubahMode && isiAwal) {
      const isi = pasangDraft(src.lines, isiAwal.lines || [], src.source_type !== 'manual')
      setQty(isi.qty); setNama(isi.nama); setPecahan(isi.pecahan); setBatch(isi.batchPilih)
      return
    }
    // Dari dokumen: jumlahnya sudah jelas, diisikan. Dari stok gudang: dikosongkan,
    // karena yang dipindah biasanya sebagian - bukan seluruh isi gudang.
    setQty(srcKind === 'stok' ? {} : Object.fromEntries(src.lines.map((l, i) => [i, String(l.quantity)])))
    if (srcKind !== 'stok' && src.from_location_id) setFrom(String(src.from_location_id))
  }, [src, srcKind, ubahMode, isiAwal])

  const semua: Baris[] = src ? src.lines.flatMap((l, i) => [
    { l, i, k: String(i) }, ...(pecahan[i] || []).map((n) => ({ l, i, k: `${i}.${n}` }))]) : []
  // Disaring di tampilan saja: jumlah yang sudah diisi di baris tersembunyi tetap ikut tersimpan.
  const cocok = ({ l, k }: Baris) => {
    const teks = `${l.item_code || ''} ${nama[k] ?? l.item_name} ${l.item_name} ${l.batch_number || ''}`.toLowerCase()
    return cari.toLowerCase().split(/\s+/).every((x) => teks.includes(x))
  }
  const terisi = semua.filter((b) => Number(qty[b.k]) > 0).length
  useEffect(() => { setCari('') }, [srcKind, srcKey, from])

  const opsiSatuan = useSatuanBarang(src?.lines || [])
  const opsiBaris = (b: Baris) => opsiSatuan[kunciSatuan(b.l)] || []
  const satuanBaris = (b: Baris) => satuan[b.k] || b.l.uom || ''
  const faktorBaris = (b: Baris) => faktorSatuan(opsiBaris(b), satuanBaris(b))
  const qtyDasar = (b: Baris) => (Number(qty[b.k]) || 0) * faktorBaris(b)
  const totalSumber = (i: number) => semua.filter((b) => b.i === i).reduce((n, b) => n + qtyDasar(b), 0)
  /** Ganti satuan: jumlah yang sudah terisi ikut dikonversi, artinya tetap sama. */
  const gantiSatuan = (b: Baris, code: string) => {
    const dasar = qtyDasar(b)
    const f = faktorSatuan(opsiBaris(b), code)
    setSatuan((s) => ({ ...s, [b.k]: code }))
    if (qty[b.k] !== undefined && qty[b.k] !== '') {
      setQty((q) => ({ ...q, [b.k]: String(Math.round((dasar / f) * 10000) / 10000) }))
    }
  }
  /** Batch barang ini yang ada di gudang asal, dengan stok tersedianya. */
  const opsiBatch = (l: SrcLine) => {
    const isi = new Map<string, number>()
    for (const s of stokAsal) {
      if (s.batch_number && kunciSatuan(s) === kunciSatuan(l)) isi.set(s.batch_number, (isi.get(s.batch_number) || 0) + s.quantity)
    }
    return isi
  }
  const batchBaris = (b: Baris) => b.l.batch_number || batch[b.k] || ''
  const pecah = (b: Baris) => {
    const n = Math.max(0, ...(pecahan[b.i] || [])) + 1
    setPecahan((p) => ({ ...p, [b.i]: [...(p[b.i] || []), n] }))
    setSatuan((s) => ({ ...s, [`${b.i}.${n}`]: satuanBaris(b) }))
    if (batch[b.k]) setBatch((s) => ({ ...s, [`${b.i}.${n}`]: batch[b.k] }))
  }
  const hapusPecahan = (b: Baris) => {
    setPecahan((p) => ({ ...p, [b.i]: (p[b.i] || []).filter((n) => `${b.i}.${n}` !== b.k) }))
    const buang = (o: Record<string, string>) => { const { [b.k]: _, ...sisa } = o; return sisa }
    setQty(buang); setNama(buang); setSatuan(buang); setBatch(buang)
  }
  // Baris dari Permintaan Barang yang diminta dalam ROL: begitu pilihan satuannya
  // datang, isiannya dialihkan sekali ke ROL - sama dengan yang diminta.
  const sudahDialihkan = useRef<Set<number>>(new Set())
  useEffect(() => {
    if (!src) return
    src.lines.forEach((l, i) => {
      const eu = l.entered_uom
      const opsi = opsiSatuan[kunciSatuan(l)]
      if (!eu || !opsi || sudahDialihkan.current.has(i) || satuan[String(i)]) return
      if (!opsi.some((o) => o.code.toLowerCase() === eu.toLowerCase())) return
      sudahDialihkan.current.add(i)
      gantiSatuan({ l, i, k: String(i) }, eu)
    })
  }, [src, opsiSatuan]) // eslint-disable-line react-hooks/exhaustive-deps

  const locLabel = (l: Loc) => l.label || `${l.zone_name ? l.zone_name + ' / ' : ''}${l.location_code}`
  // Isi gudang ikut ditulis di pilihannya - "kosong" harus kelihatan sebelum dipilih.
  const locLabelIsi = (l: Loc) => `${locLabel(l)}${l.item_count === undefined ? ''
    : l.item_count > 0 ? ` — ${l.item_count} barang` : ' — kosong'}`
  const adaIsinya = locs.filter((l) => (l.item_count || 0) > 0)
  // Permintaan Barang untuk produksi bermuara di AREA PRODUKSI, bukan di gudang
  // penyimpanan lain: bahan hanya boleh dipakai dari sana. Tujuannya dipisah
  // supaya yang mengisi tidak perlu hafal gudang mana yang area produksi.
  const areaProduksi = useMemo(() => locs.filter((l) => l.zone_type === 'production'), [locs])
  const keProduksi = srcKind === 'material_issue'
  useEffect(() => {
    if (keProduksi && !to && areaProduksi.length === 1) setTo(String(areaProduksi[0].id))
  }, [keProduksi, areaProduksi, to])

  const submit = async () => {
    if (!src) return showError('Pilih sumber pemindahan')
    if (!from || !to) return showError('Pilih gudang/lokasi asal dan tujuan')
    const lines = semua.map((b) => {
      const { l, k } = b
      const dipilih = satuanBaris(b)
      const lain = dipilih && dipilih.toLowerCase() !== (l.uom || '').toLowerCase()
      return {
        ...l, item_name: (nama[k] ?? l.item_name).trim() || l.item_name,
        batch_number: batchBaris(b) || null,
        quantity: qtyDasar(b),
        ...(lain ? { entered_qty: Number(qty[k]) || 0, entered_uom: dipilih } : { entered_uom: undefined }),
      }
    }).filter((l) => l.quantity > 0)
    if (!lines.length) return showError('Isi qty minimal satu barang')
    // Permintaan Barang dibatasi per BARANG, bukan per baris: berat roll yang
    // datang boleh sedikit beda dari bonnya selama totalnya tidak lebih.
    const sekelompok = (a: SrcLine, i: number, n: number) => (src.source_type === 'material_issue'
      ? kunciSatuan(a) === kunciSatuan(src.lines[n]) : i === n)
    const batas = (n: number) => src.lines.reduce((t, l, i) => t + (sekelompok(l, i, n) ? l.quantity : 0), 0)
    const isiTotal = (n: number) => src.lines.reduce((t, l, i) => t + (sekelompok(l, i, n) ? totalSumber(i) : 0), 0)
    const lebih = src.lines.findIndex((_, n) => isiTotal(n) > batas(n) + 0.0001)
    if (lebih >= 0) return showError(`${src.lines[lebih].item_name}: maksimal ${batas(lebih).toLocaleString('id-ID')} ${src.lines[lebih].uom || ''}`)
    // Batch yang dipilih sendiri tidak boleh melebihi stok batch itu di gudang asal.
    const perBatch = new Map<string, { b: Baris; n: number }>()
    for (const b of semua) {
      if (b.l.batch_number || !batch[b.k] || !(qtyDasar(b) > 0)) continue
      const id = `${kunciSatuan(b.l)}|${batch[b.k]}`
      perBatch.set(id, { b, n: (perBatch.get(id)?.n || 0) + qtyDasar(b) })
    }
    for (const { b, n } of perBatch.values()) {
      const ada = opsiBatch(b.l).get(batch[b.k]) || 0
      if (n > ada + 0.0001) {
        return showError(`Batch ${batch[b.k]}: diisi ${n.toLocaleString('id-ID')}, stoknya hanya ${ada.toLocaleString('id-ID')} ${b.l.uom || ''}`)
      }
    }
    setBusy(true)
    try {
      const isi = {
        from_location_id: Number(from), to_location_id: Number(to),
        transfer_date: tanggal, notes, lines,
      }
      const r = ubahMode
        ? await axiosInstance.put(`/api/stock-transfers/${idUbah}`, isi)
        : await axiosInstance.post('/api/stock-transfers', {
          source_type: src.source_type, source_id: src.source_id || undefined, ...isi })
      showSuccess(r.data.message || `Pemindahan ${r.data.transfer_number} dibuat`)
      navigate(`/app/warehouse/transfers/${r.data.id || idUbah}`)
    } catch (e: any) {
      showError(e?.response?.data?.error
        || (ubahMode ? 'Gagal menyimpan perubahan' : 'Gagal membuat pemindahan'))
    } finally { setBusy(false) }
  }

  const sel = 'w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white'
  const lbl = 'mb-1 block text-xs font-medium text-gray-500 dark:text-gray-400'
  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="GUDANG · PEMINDAHAN"
        title={ubahMode ? `Ubah Pemindahan ${isiAwal?.transfer_number || ''}`.trim() : 'Pemindahan Barang Baru'}
        subtitle={ubahMode
          ? 'Masih draft, jadi isinya boleh dibetulkan. Dokumen sumbernya tidak bisa diganti — batalkan lalu buat yang baru kalau memang salah sumber.'
          : 'Pilih gudang asalnya untuk memindahkan barang yang sudah ada di sana, atau berangkat dari dokumen (Permintaan Barang / Penerimaan Barang / Packing List)'} />
      <div className="fn-card space-y-4 p-4">
        <div className="grid gap-3 md:grid-cols-2">
          <div>
            <label className={lbl}>Ambil dari</label>
            <div className="flex gap-2">
              {([['material_issue', 'Permintaan Barang'], ['grn', 'Penerimaan Barang'], ['packing_list', 'Packing List (FG)'], ['stok', 'Stok Gudang']] as const).map(([k, t]) => (
                <button key={k} type="button" onClick={() => { setSrcKind(k); setSrcKey('') }}
                  className={`rounded-md border px-3 py-2 text-sm ${srcKind === k ? 'border-emerald-600 bg-emerald-50 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-200' : 'border-gray-300 text-gray-600 dark:border-gray-600 dark:text-gray-300'}`}>{t}</button>
              ))}
            </div>
          </div>
          <div className={srcKind === 'stok' ? 'hidden' : ''}>
            <label className={lbl}>{srcKind === 'grn' ? 'No. Penerimaan Barang' : srcKind === 'packing_list' ? 'Packing List (No. SPK)' : 'No. Permintaan Barang'}</label>
            <select className={sel} value={srcKey} onChange={(e) => setSrcKey(e.target.value)}>
              <option value="">Pilih...</option>
              {list.map((s) => <option key={kunci(s)} value={kunci(s)}>{s.source_number} ({s.lines.length} barang)</option>)}
            </select>
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
              {list.length === 0
                ? `Tidak ada ${srcKind === 'grn' ? 'penerimaan' : srcKind === 'packing_list' ? 'Packing List' : 'permintaan'} yang masih punya qty belum dipindahkan.`
                : `${list.length} dokumen siap dipindah — pilih nomornya, barangnya muncul di bawah.`}
            </p>
          </div>
          {srcKind === 'stok' && (
            <div className="self-end">
              <p className="text-xs text-gray-500 dark:text-gray-400">
                Tanpa dokumen: pilih gudang asal, lalu isi jumlah pada barang yang mau dipindah.
                {memuatStok && ' Memuat isi gudang...'}
                {!memuatStok && from && !stokAsal.length && (
                  <span className="text-amber-700 dark:text-amber-300">
                    {' '}Gudang ini kosong, tidak ada yang bisa dipindah.
                    {adaIsinya.length > 0 && ` Yang ada isinya: ${adaIsinya.slice(0, 5).map((l) => `${locLabel(l)} (${l.item_count} barang)`).join(', ')}.`}
                  </span>
                )}
              </p>
            </div>
          )}
          <div>
            <label className={lbl}>Tanggal pemindahan</label>
            <input type="date" className={sel} value={tanggal} max={new Date().toISOString().slice(0, 10)}
                   onChange={(e) => setTanggal(e.target.value)} />
          </div>
          <div>
            <label className={lbl}>Gudang/lokasi asal</label>
            <select className={sel} value={from} onChange={(e) => setFrom(e.target.value)}>
              <option value="">Pilih...</option>
              {locs.map((l) => <option key={l.id} value={l.id}>{locLabelIsi(l)}</option>)}
            </select>
          </div>
          <div>
            <label className={lbl}>Gudang/lokasi tujuan</label>
            <select className={sel} value={to} onChange={(e) => setTo(e.target.value)}>
              <option value="">Pilih...</option>
              {keProduksi ? (<>
                <optgroup label="Area Produksi (bahan boleh dipakai dari sini)">
                  {areaProduksi.filter((l) => String(l.id) !== from).map((l) => <option key={l.id} value={l.id}>{locLabel(l)}</option>)}
                </optgroup>
                <optgroup label="Gudang lain (bahannya belum bisa dipakai produksi)">
                  {locs.filter((l) => l.zone_type !== 'production' && String(l.id) !== from).map((l) => <option key={l.id} value={l.id}>{locLabel(l)}</option>)}
                </optgroup>
              </>) : locs.filter((l) => String(l.id) !== from).map((l) => <option key={l.id} value={l.id}>{locLabel(l)}</option>)}
            </select>
            {keProduksi && (
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                {areaProduksi.length === 0
                  ? <span className="text-amber-700 dark:text-amber-300">Belum ada lokasi berjenis Area Produksi — buat dulu di Master Gudang dengan jenis zona production, kalau tidak bahannya tidak akan bisa dicatat sebagai dipakai.</span>
                  : to && !areaProduksi.some((l) => String(l.id) === to)
                    ? <span className="text-amber-700 dark:text-amber-300">Tujuan ini bukan Area Produksi. Bahan di sana belum bisa dicatat sebagai dipakai produksi.</span>
                    : 'Setelah diterima di Area Produksi, produksi mencatat Pemakaian Barang atas yang benar-benar dipakai.'}
              </p>
            )}
          </div>
        </div>

        {src && (
          <div className="flex flex-wrap items-center gap-3">
            <input type="search" className={`${sel} max-w-md`} value={cari} onChange={(e) => setCari(e.target.value)}
                   placeholder="Cari kode, nama, atau batch..." aria-label="Cari barang" />
            <span className="text-xs text-gray-500 dark:text-gray-400">
              {semua.filter(cocok).length} dari {semua.length} baris · {terisi} sudah diisi jumlahnya
            </span>
          </div>
        )}
        {src && (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-gray-200 text-sm dark:divide-gray-700">
              <thead className="bg-gray-50 dark:bg-gray-900"><tr>
                <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400">Barang</th><th className="px-3 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400">Batch</th><th className="px-3 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400">Status</th>
                <th className="px-3 py-2 text-right text-xs font-medium text-gray-500 dark:text-gray-400">{srcKind === 'stok' ? 'Stok tersedia' : 'Diminta'}</th><th className="px-3 py-2 text-right text-xs font-medium text-gray-500 dark:text-gray-400">Dipindahkan</th><th className="px-3 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400">Satuan</th>
              </tr></thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {!semua.some(cocok) && (
                  <tr><td colSpan={6} className="px-3 py-6 text-center text-gray-500 dark:text-gray-400">Tidak ada barang yang cocok di gudang atau dokumen ini.</td></tr>
                )}
                {semua.filter(cocok).map((b) => { const { l, i, k } = b; return (
                  <tr key={k}>
                    <td className="min-w-[16rem] px-3 py-2">
                      {l.item_code && <p className="text-[11px] tabular-nums text-gray-500 dark:text-gray-400">{l.item_code}</p>}
                      <input className="w-full rounded-md border border-gray-300 px-2 py-1 text-sm text-gray-800 dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200"
                             value={nama[k] ?? l.item_name} aria-label="Nama barang"
                             onChange={(e) => setNama((n) => ({ ...n, [k]: e.target.value }))} />
                      {k === String(i)
                        ? <button type="button" className="mt-1 text-xs text-primary-700 hover:underline dark:text-primary-300" onClick={() => pecah(b)}>+ Pecah baris</button>
                        : <button type="button" className="mt-1 text-xs text-red-600 hover:underline dark:text-red-400" onClick={() => hapusPecahan(b)}>Hapus baris</button>}
                    </td>
                    <td className="px-3 py-2 text-gray-600 dark:text-gray-300">
                      {l.batch_number || (src.source_type !== 'manual' && (opsiBatch(l).size > 0 || batch[k]) ? (
                        <select className="rounded-md border border-gray-300 px-1 py-1 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white"
                                value={batch[k] || ''} aria-label={`Batch ${l.item_name}`}
                                onChange={(e) => setBatch((s) => ({ ...s, [k]: e.target.value }))}>
                          <option value="">Otomatis (stok terlama)</option>
                          {batch[k] && !opsiBatch(l).has(batch[k]) && <option value={batch[k]}>{batch[k]} (tidak ada di gudang ini)</option>}
                          {[...opsiBatch(l)].map(([no, n]) => (
                            <option key={no} value={no}>{no} ({n.toLocaleString('id-ID', { maximumFractionDigits: 4 })} {l.uom})</option>
                          ))}
                        </select>
                      ) : '-')}
                    </td>
                    <td className="px-3 py-2 text-xs">
                      {(l as any).stock_status && (l as any).stock_status !== 'available' ? (
                        <span className="rounded-full bg-amber-50 px-2 py-0.5 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300"
                              title="Status ini ikut pindah ke gudang tujuan">{(l as any).stock_status}</span>
                      ) : <span className="text-gray-400">tersedia</span>}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">{k !== String(i) ? <span className="text-xs text-gray-400">bagian dari baris di atas</span> : <>
                      {l.quantity.toLocaleString('id-ID', { maximumFractionDigits: 4 })} {l.uom}
                      {!!pecahan[i]?.length && (
                        <p className={`text-[11px] ${totalSumber(i) > l.quantity + 0.0001 ? 'text-red-600 dark:text-red-400' : 'text-gray-500 dark:text-gray-400'}`}>
                          terisi {totalSumber(i).toLocaleString('id-ID', { maximumFractionDigits: 4 })} {l.uom}
                        </p>
                      )}</>}</td>
                    <td className="w-40 px-3 py-2">
                      <NumberInput className="w-full rounded-md border border-gray-300 px-2 py-1 text-right dark:border-gray-600 dark:bg-gray-800" value={qty[k] ?? ''} onChange={(e: any) => setQty((q) => ({ ...q, [k]: e.target.value }))} />
                      {faktorBaris(b) !== 1 && Number(qty[k]) > 0 && (
                        <p className="mt-0.5 text-right text-[11px] text-gray-500 dark:text-gray-400">
                          = {qtyDasar(b).toLocaleString('id-ID', { maximumFractionDigits: 4 })} {l.uom}
                        </p>
                      )}
                    </td>
                    <td className="px-3 py-2 text-gray-600 dark:text-gray-300">
                      {opsiBaris(b).length > 1 ? (
                        <select className="rounded-md border border-gray-300 px-1 py-1 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white"
                                value={satuanBaris(b)} onChange={(e) => gantiSatuan(b, e.target.value)}
                                aria-label={`Satuan ${l.item_name}`}>
                          {opsiBaris(b).map((o) => <option key={o.code} value={o.code}>{o.code}</option>)}
                        </select>
                      ) : (l.uom || '-')}
                    </td>
                  </tr>
                ) })}
              </tbody>
            </table>
          </div>
        )}

        <div>
          <label className={lbl}>Catatan</label>
          <textarea className={sel} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        <div className="flex justify-end gap-2 flex-wrap">
          <button type="button" onClick={() => navigate('/app/warehouse/transfers')} className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-gray-600 dark:text-gray-200">Batal</button>
          <button type="button" disabled={busy} onClick={submit} className="rounded-md bg-emerald-700 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-800 disabled:opacity-50">Simpan draft</button>
        </div>
      </div>
    </div>
  )
}
