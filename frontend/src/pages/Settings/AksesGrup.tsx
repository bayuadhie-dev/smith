/**
 * Akses Grup, tata letak dan kolomnya mengikuti Accurate Online.
 * Aturannya dihitung server di backend/utils/akses.py; di sana hak Setujui, Proses,
 * dan Cetak dicatat per submenu. Di layar ini ketiganya jadi baris sendiri dengan
 * satu centang di kolom Aktif, seperti "Akses Cetakan" di Accurate.
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  ArchiveBoxIcon, BanknotesIcon, BeakerIcon, BookOpenIcon, BuildingOffice2Icon, BuildingOfficeIcon, CheckBadgeIcon, ChevronDownIcon, ChevronUpDownIcon,
  CogIcon, CubeIcon, DocumentTextIcon, InformationCircleIcon, MagnifyingGlassIcon, ShoppingBagIcon, ShoppingCartIcon, TruckIcon, UsersIcon, WrenchScrewdriverIcon,
} from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import { confirmDialog, showError, showSuccess } from '../../components/ui'
import { Skeleton } from '../../components/ui/Skeleton'
import { useCekDampak } from '../../components/Settings/CekDampak'
import RiwayatHak from '../../components/Settings/RiwayatHak'
import { BarisIsian, KartuDaftar, KepalaBuku, KotakCari, LembarData, Pemilih, TabDalam, TombolHapus, TombolPilihan, TombolSimpan, barisTabel, centang, isiTabel, kepalaTabel, kotak, useTabBuka } from '../../components/Settings/BukuData'
import { StatusPill, type Tone } from '../../components/ui/PageKit'

type Orang = { id: number; nama: string; username: string }
type Mode = 'lama' | 'uji' | 'berlaku'
interface Grup {
  id: number; nama: string; keterangan: string; mode: Mode
  jam_mulai: string | null; jam_selesai: string | null; pengguna: Orang[]; hak?: [string, string][]
}
interface Submenu { kunci: string; modul: string; bagian: string; nama: string; hak: string[]; sendiri?: boolean }
interface Katalog { submenu: Submenu[]; khusus: { hak: string; nama: string }[] }
interface Catatan { pengguna: string; fungsi: string[]; hari: number; terakhir: string }
interface Form { nama: string; keterangan: string; jam_mulai: string; jam_selesai: string; pengguna: number[]; hak: Set<string> }
interface Baris { kunci: string; nama: string; ket?: string; info?: string; kolom: Partial<Record<Kolom, string>> }
type Kolom = 'aktif' | 'buat' | 'ubah' | 'hapus' | 'lihat'

const KOLOM: [Kolom, string][] = [['aktif', 'Aktif'], ['buat', 'Buat'], ['ubah', 'Ubah'], ['hapus', 'Hapus'], ['lihat', 'Lihat']]
/** Nama modul seperti di Accurate <- nama modul di Sidebar. */
const MODUL: [string, typeof CubeIcon, string[]][] = [
  ['Perusahaan', BuildingOffice2Icon, ['Utama', 'Operations', 'Reports & Settings', 'User Manual']],
  ['Buku Besar', BookOpenIcon, ['Accounting']],
  ['Kas/Bank & Keuangan', BanknotesIcon, ['Finance']],
  ['Penjualan', ShoppingCartIcon, ['Sales', 'Sales & Purchasing']],
  ['Pembelian', ShoppingBagIcon, ['Purchasing']],
  ['Persediaan', ArchiveBoxIcon, ['Inventory']],
  ['Produk', CubeIcon, ['Products']],
  ['Produksi', CogIcon, ['Production']],
  ['Kontrol Mutu', CheckBadgeIcon, ['Quality Control']],
  ['Pengiriman', TruckIcon, ['Shipping']],
  ['Aset Tetap', BuildingOfficeIcon, ['Asset Management']],
  ['Perawatan', WrenchScrewdriverIcon, ['Maintenance', 'Maintenance & R&D']],
  ['Kepegawaian', UsersIcon, ['Human Resources']],
  ['Riset (R&D)', BeakerIcon, ['R&D']],
  ['Kendali Dokumen', DocumentTextIcon, ['Document Control']],
]
const MODE: Record<Mode, { label: string; arti: string }> = {
  lama: { label: 'Hak lama', arti: 'Centang di sini belum dipakai. Penggunanya masih memakai hak dari sistem lama.' },
  uji: { label: 'Uji coba', arti: 'Belum ada yang ditolak. Sistem mencatat apa yang akan ditolak kalau centang ini diberlakukan.' },
  berlaku: { label: 'Berlaku', arti: 'Menu dan server mengikuti centang di sini.' },
}
const g = (kunci: string, hak: string) => `${kunci}|${hak}`
const pesan = (e: any, lain: string) => e?.response?.data?.error || lain
/** Untuk pemeriksa: semua yang boleh dilihat, tanpa hak mengubah apa pun. */
const HANYA_LIHAT = ['harga.lihat', 'dashboard.finance', 'approval.view']
const pasangan = (h: [string, string][] | undefined) => new Set((h || []).map(([k, x]) => g(k, x)))

/** Susun baris satu modul (atau hasil pencarian) menjadi bagian-bagian seperti di Accurate. */
export function susunBagian(katalog: Katalog, modul: string, cari: string): [string, Baris[]][] {
  const q = cari.trim().toLowerCase()
  const milik = (m: string) => MODUL.find(([, , asal]) => asal.includes(m))?.[0] || m
  const isi = katalog.submenu.filter((s) => (q ? `${milik(s.modul)} ${s.bagian} ${s.nama}`.toLowerCase().includes(q) : milik(s.modul) === modul))
  const ket = (s: Submenu) => [q && milik(s.modul), s.bagian].filter(Boolean).join(' > ') || undefined
  const menu = isi.map((s) => ({
    kunci: s.kunci, nama: s.nama, ket: ket(s),
    info: s.sendiri ? 'Tanpa centang Lihat, pengguna hanya melihat transaksi yang dibuatnya sendiri. Yang boleh menyetujui atau memproses tetap melihat semua.' : undefined,
    kolom: Object.fromEntries(KOLOM.filter(([k]) => k !== 'aktif' && s.hak.includes(k)).map(([k]) => [k, g(s.kunci, k)])),
  }))
  const saklar = (hak: string, awal: string, info: string): Baris[] => isi.filter((s) => s.hak.includes(hak))
    .map((s) => ({ kunci: `${s.kunci}-${hak}`, nama: `${awal} ${s.nama}`, ket: ket(s), info, kolom: { aktif: g(s.kunci, hak) } }))
  const khusus: Baris[] = katalog.khusus.filter((x) => (q ? x.nama.toLowerCase().includes(q) : modul === 'Perusahaan'))
    .map((x) => ({ kunci: x.hak, nama: x.nama, kolom: { aktif: g('khusus', x.hak) } }))
  return ([
    ['Akses Menu', menu],
    ['Akses Lainnya', [
      ...khusus,
      ...saklar('setujui', 'Menyetujui', 'Menyetujui, menolak, atau meninjau dokumen ini'),
      ...saklar('proses', 'Memproses', 'Tindakan lanjutan atas dokumen yang sudah ada, misalnya mengirim, menerima, atau menutup'),
    ]],
    ['Akses Cetakan', saklar('cetak', 'Mencetak', 'Mencetak atau mengunduh PDF dokumen ini')],
  ] as [string, Baris[]][]).filter(([, b]) => b.length)
}

function TabelHak({ bagian, hak, onPasang }: { bagian: [string, Baris[]][]; hak: Set<string>; onPasang: (k: string[], nyala: boolean) => void }) {
  const semua = (k: Kolom) => bagian.flatMap(([, b]) => b.map((x) => x.kolom[k]).filter((x): x is string => !!x))
  return (
    <div className="max-h-[62vh] overflow-auto rounded-xl border border-gray-200 dark:border-gray-700">
      <table className="w-full min-w-[36rem] text-sm">
        <thead className="sticky top-0 z-10">
          <tr className={kepalaTabel}><th className="px-4 py-2.5 font-medium">Hak Akses</th>{KOLOM.map(([k, t]) => <th key={k} className="w-[4.5rem] px-1 py-2 text-center font-medium">{t}</th>)}</tr>
          <tr className="bg-gray-50 dark:bg-gray-900"><td className="border-b border-gray-200 px-4 pb-2.5 text-xs text-gray-500 dark:border-gray-700 dark:text-gray-400">Centang satu kolom</td>
            {KOLOM.map(([k, t]) => { const s = semua(k); return (
              <td key={k} className="border-b border-gray-200 pb-2.5 text-center dark:border-gray-700">{s.length > 0 && <input type="checkbox" className={centang} aria-label={`${t} semua baris`}
                checked={s.every((x) => hak.has(x))} onChange={(e) => onPasang(s, e.target.checked)} />}</td>) })}</tr>
        </thead>
        {bagian.map(([judul, baris]) => (
          <tbody key={judul} className={isiTabel}>
            <tr><th colSpan={6} className="px-4 pb-2 pt-4 text-left font-semibold text-gray-900 dark:text-white">{judul}</th></tr>
            {baris.map((b) => (
              <tr key={b.kunci} className={barisTabel}>
                <td className="px-4 py-2">{b.nama}
                  {b.info && <InformationCircleIcon className="ml-1 inline h-4 w-4 text-gray-400" title={b.info} />}
                  {b.ket && <span className="ml-2 text-xs text-gray-500 dark:text-gray-400">{b.ket}</span>}</td>
                {KOLOM.map(([k, t]) => { const x = b.kolom[k]; return (
                  <td key={k} className="py-2 text-center">{x && <input type="checkbox" className={centang} aria-label={`${t} ${b.nama}`} checked={hak.has(x)} onChange={(e) => onPasang([x], e.target.checked)} />}</td>) })}
              </tr>
            ))}
          </tbody>
        ))}
      </table>
      {!bagian.length && <p className="p-8 text-center text-sm text-gray-500">Tidak ada hak yang cocok.</p>}
    </div>
  )
}

function SalinHak({ daftar, onSalin, bolehLama }: { daftar: Grup[]; onSalin: (dari: number | 'sekarang' | 'lihat') => void; bolehLama: boolean }) {
  return <TombolPilihan label="Salin Hak" pilihan={[
    { label: 'Hanya melihat, semua modul', ket: 'Untuk pemeriksa. Tidak bisa mengubah apa pun.', onClick: () => onSalin('lihat') },
    ...(bolehLama ? [{ label: 'Hak lama grup ini', ket: 'Dari sistem sebelum Akses Grup.', onClick: () => onSalin('sekarang') }] : []),
    ...daftar.map((x) => ({ label: x.nama, onClick: () => onSalin(x.id) })),
  ]} />
}

const NADA: Record<Mode, Tone> = { berlaku: 'ok', uji: 'warn', lama: 'muted' }
type TabGrup = 'umum' | 'hak' | 'uji' | 'riwayat'
const KOSONG: Form = { nama: '', keterangan: '', jam_mulai: '', jam_selesai: '', pengguna: [], hak: new Set() }

function FormGrup({ id, grup, orang, katalog, onStatus, onTersimpan, onHapus }: {
  id: number | null; grup: Grup[]; orang: Orang[]; katalog: Katalog
  onStatus: (judul: string, berubah: boolean) => void; onTersimpan: (g: Grup) => void; onHapus: () => void
}) {
  const [form, setForm] = useState<Form | null>(id === null ? KOSONG : null)
  const [data, setData] = useState<Grup | null>(null)
  const [berubah, setBerubah] = useState(false)
  const [sibuk, setSibuk] = useState(false)
  const [tab, setTab] = useState<TabGrup>('umum')
  const [versi, setVersi] = useState(0)
  const { cek, jendela } = useCekDampak()
  const [modul, setModul] = useState(MODUL[0][0])
  const [cari, setCari] = useState('')
  const [catatan, setCatatan] = useState<Catatan[] | null>(null)

  const terima = useCallback((x: Grup) => {
    setData(x); setBerubah(false); setVersi((v) => v + 1)
    setForm({ nama: x.nama, keterangan: x.keterangan, jam_mulai: x.jam_mulai || '', jam_selesai: x.jam_selesai || '', pengguna: x.pengguna.map((p) => p.id), hak: pasangan(x.hak) })
  }, [])
  useEffect(() => {
    if (id === null || data) return
    axiosInstance.get(`/api/akses-grup/${id}`).then((r) => terima(r.data), (e) => showError(pesan(e, 'Grup gagal dibuka')))
  }, [id, data, terima])
  useEffect(() => { if (form) onStatus(data?.nama || 'Data Baru', berubah) })

  const bagian = useMemo(() => susunBagian(katalog, modul, cari), [katalog, modul, cari])
  if (!form) return <div className="space-y-2 p-6">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-5 w-full" />)}</div>
  const mode: Mode = data?.mode || 'berlaku'
  const ubah = (x: Partial<Form>) => { setForm((f) => f && { ...f, ...x }); setBerubah(true) }
  const pasang = (k: string[], nyala: boolean) => { const hak = new Set(form.hak); k.forEach((x) => (nyala ? hak.add(x) : hak.delete(x))); ubah({ hak }) }

  const jalankan = async (kerja: () => Promise<void>, gagal: string) => {
    setSibuk(true)
    try { await kerja() } catch (e) { showError(pesan(e, gagal)) } finally { setSibuk(false) }
  }
  const simpan = () => jalankan(async () => {
    const isi = { ...form, hak: [...form.hak].map((k) => k.split('|')) }
    if (data && !(await cek({ grup_id: data.id, hak: isi.hak, pengguna: isi.pengguna }))) return
    const r = data ? await axiosInstance.put(`/api/akses-grup/${data.id}`, isi) : await axiosInstance.post('/api/akses-grup', isi)
    terima(r.data); onTersimpan(r.data); showSuccess('Grup tersimpan')
  }, 'Grup gagal disimpan')
  const salin = (dari: number | 'sekarang' | 'lihat') => jalankan(async () => {
    if (dari === 'lihat') {
      ubah({ hak: new Set([...katalog.submenu.filter((s) => s.hak.includes('lihat')).map((s) => g(s.kunci, 'lihat')), ...HANYA_LIHAT.map((h) => g('khusus', h))]) })
      showSuccess('Semua submenu dicentang Lihat saja. Periksa, lalu simpan.'); return
    }
    const r = await axiosInstance.get(dari === 'sekarang' ? `/api/akses-grup/${data?.id}/hak-sekarang` : `/api/akses-grup/${dari}`)
    ubah({ hak: pasangan(r.data.hak) }); showSuccess('Hak disalin. Periksa, lalu simpan.')
  }, 'Hak gagal disalin')
  const gantiMode = async (m: Mode) => {
    if (!data) return
    if (berubah) { showError('Simpan perubahan dulu'); return }
    if (!(await confirmDialog(`${data.nama}: ${MODE[m].label}. ${MODE[m].arti} Lanjutkan?`))) return
    await jalankan(async () => {
      if (!(await cek({ grup_id: data.id, mode: m }))) return
      const r = await axiosInstance.put(`/api/akses-grup/${data.id}/mode`, { mode: m })
      terima(r.data); onTersimpan(r.data); setTab('umum'); showSuccess(`Pemakaian: ${MODE[m].label}`)
    }, 'Pemakaian gagal diganti')
  }
  const hapus = async () => {
    if (!data || !(await confirmDialog(`Hapus grup ${data.nama}?`, { danger: true }))) return
    await jalankan(async () => { await axiosInstance.delete(`/api/akses-grup/${data.id}`); showSuccess('Grup dihapus'); onHapus() }, 'Grup gagal dihapus')
  }
  const pilihTab = (t: TabGrup) => {
    setTab(t)
    if (t !== 'uji') return
    setCatatan(null)
    axiosInstance.get(`/api/akses-grup/${data?.id}/uji`).then((r) => setCatatan(r.data.catatan), (e) => { setCatatan([]); showError(pesan(e, 'Hasil uji gagal dimuat')) })
  }
  const tabs: [TabGrup, string][] = [['umum', 'Umum'], ['hak', 'Hak Akses'], ...(mode === 'uji' ? [['uji', 'Hasil Uji'] as [TabGrup, string]] : []), ...(data ? [['riwayat', 'Riwayat'] as [TabGrup, string]] : [])]
  const namaHak = (k: string) => katalog.submenu.find((s) => s.kunci === k)?.nama || katalog.khusus.find((x) => x.hak === k)?.nama || k
  const berjam = !!(form.jam_mulai || form.jam_selesai)

  return (
    <LembarData judul={data?.nama || 'Grup baru'} status={data && <StatusPill tone={NADA[mode]}>{MODE[mode].label}</StatusPill>} tab={<TabDalam pilihan={tabs} nilai={tab} onPilih={pilihTab} />} tombol={<>
      <TombolPilihan label="Pemakaian" pilihan={data ? (Object.keys(MODE) as Mode[]).filter((m) => m !== mode).reverse().map((m) => ({
        label: { berlaku: 'Berlakukan', uji: 'Uji coba dulu', lama: 'Kembali ke hak lama' }[m], ket: MODE[m].arti, onClick: () => gantiMode(m) })) : []} />
      <TombolHapus onClick={hapus} disabled={sibuk || !data || data.pengguna.length > 0} alasan={data ? 'Grup masih punya pengguna' : 'Belum disimpan'} />
      <TombolSimpan onClick={simpan} disabled={sibuk || !berubah || !form.nama.trim()} alasan="Belum ada perubahan, atau nama grup masih kosong" />
    </>}>
      {data && mode !== 'berlaku' && (
        <p className="mx-5 mt-4 rounded-xl bg-amber-50 px-4 py-2.5 text-sm text-amber-800 dark:bg-amber-500/15 dark:text-amber-200">
          {MODE[mode].arti} Ganti lewat tombol Pemakaian.</p>
      )}
      {tab === 'umum' && (
        <div className="space-y-5 p-5">
          <BarisIsian label="Nama Grup" wajib><input className={kotak} aria-label="Nama Grup" value={form.nama} maxLength={80} onChange={(e) => ubah({ nama: e.target.value })} /></BarisIsian>
          <BarisIsian label="Keterangan"><input className={kotak} aria-label="Keterangan" value={form.keterangan} onChange={(e) => ubah({ keterangan: e.target.value })} /></BarisIsian>
          <BarisIsian label="Pembatasan Akses">
            <label className="flex items-center gap-2 py-1.5 text-sm"><input type="radio" checked={!berjam} onChange={() => ubah({ jam_mulai: '', jam_selesai: '' })} />Kapan saja</label>
            <label className="flex items-center gap-2 py-1.5 text-sm"><input type="radio" checked={berjam} onChange={() => ubah({ jam_mulai: '07:00', jam_selesai: '19:00' })} />Terbatas pada waktu</label>
            {berjam && <div className="ml-6 flex items-center gap-2 text-sm">
              <input type="time" aria-label="Jam mulai" className={`${kotak} !w-32`} value={form.jam_mulai} onChange={(e) => ubah({ jam_mulai: e.target.value })} />sampai
              <input type="time" aria-label="Jam selesai" className={`${kotak} !w-32`} value={form.jam_selesai} onChange={(e) => ubah({ jam_selesai: e.target.value })} /></div>}
          </BarisIsian>
          <BarisIsian label="Daftar Pengguna"><Pemilih label="Daftar Pengguna" nilai={form.pengguna} onUbah={(pengguna) => ubah({ pengguna })}
            pilihan={orang.map((o) => ({ id: o.id, nama: o.nama, ket: o.username !== o.nama ? o.username : undefined }))} /></BarisIsian>
        </div>
      )}
      {tab === 'hak' && (
        <div className="grid gap-5 p-5 md:grid-cols-[13rem_minmax(0,1fr)]">
          <nav aria-label="Modul" className="max-h-52 space-y-0.5 overflow-y-auto md:max-h-[67vh]">
            {MODUL.map(([nama, Ikon]) => (
              <button key={nama} type="button" onClick={() => { setModul(nama); setCari('') }} aria-current={modul === nama && !cari}
                      className={`flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm font-medium transition-colors ${modul === nama && !cari ? 'bg-cta-50 text-cta-700 dark:bg-cta-500/15 dark:text-cta-300' : 'text-gray-600 hover:bg-gray-100 dark:text-gray-300 dark:hover:bg-gray-700'}`}><Ikon className="h-5 w-5 shrink-0" />{nama}</button>
            ))}
          </nav>
          <div className="min-w-0">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <KotakCari nilai={cari} onUbah={setCari} label="Cari hak akses" className="w-full sm:w-72" />
              <SalinHak daftar={grup.filter((x) => x.id !== data?.id)} bolehLama={!!data && mode !== 'berlaku'} onSalin={salin} />
            </div>
            <TabelHak bagian={bagian} hak={form.hak} onPasang={pasang} />
          </div>
        </div>
      )}
      {tab === 'riwayat' && data && <RiwayatHak id={data.id} versi={versi} nama={namaHak}
        onPakai={(h) => { ubah({ hak: pasangan(h) }); setTab('hak'); showSuccess('Centang versi lama dimuat. Periksa, lalu simpan.') }} />}
      {tab === 'uji' && (
        <div className="p-5">
          <p className="mb-3 text-sm text-gray-600 dark:text-gray-300">Yang dilakukan pengguna selama uji coba tetapi akan ditolak oleh centang yang tersimpan sekarang.</p>
          {!catatan ? <Skeleton className="h-5 w-full" /> : !catatan.length ? <p className="text-sm text-gray-500">Belum ada yang akan ditolak.</p> : (
            <table className="w-full text-sm">
              <thead className={kepalaTabel}><tr><th className="px-3 py-2.5 font-medium">Pengguna</th><th className="px-3 font-medium">Butuh salah satu hak ini</th><th className="px-3 text-right font-medium">Hari</th><th className="px-3 text-right font-medium">Terakhir</th></tr></thead>
              <tbody className={isiTabel}>{catatan.map((c, i) => (
                <tr key={i} className={`align-top ${barisTabel}`}><td className="px-3 py-2.5">{c.pengguna}</td><td className="px-3 py-2.5">{c.fungsi.join(', ')}</td>
                  <td className="px-3 py-2.5 text-right tabular-nums">{c.hari}</td><td className="px-3 py-2.5 text-right tabular-nums">{new Date(c.terakhir).toLocaleString('id-ID', { dateStyle: 'short', timeStyle: 'short' })}</td></tr>
              ))}</tbody>
            </table>
          )}
        </div>
      )}
      {jendela}
    </LembarData>
  )
}

export default function AksesGrup() {
  const [grup, setGrup] = useState<Grup[] | null>(null)
  const [orang, setOrang] = useState<Orang[]>([])
  const [katalog, setKatalog] = useState<Katalog | null>(null)
  const [cari, setCari] = useState('')
  const [naik, setNaik] = useState(true)
  const buku = useTabBuka()

  const muat = useCallback(async () => {
    try {
      const [a, b] = await Promise.all([axiosInstance.get('/api/akses-grup'), axiosInstance.get('/api/akses-grup/katalog')])
      setGrup(a.data.grup); setOrang(a.data.pengguna); setKatalog(b.data)
    } catch (e) { setGrup((x) => x || []); showError(pesan(e, 'Daftar grup gagal dimuat')) }
  }, [])
  useEffect(() => { muat() }, [muat])
  const tampil = useMemo(() => {
    const q = cari.trim().toLowerCase()
    return (grup || []).filter((x) => !q || x.nama.toLowerCase().includes(q) || x.pengguna.some((p) => `${p.nama} ${p.username}`.toLowerCase().includes(q)))
      .sort((a, b) => a.nama.localeCompare(b.nama, 'id') * (naik ? 1 : -1))
  }, [grup, cari, naik])

  return (
    <div className="space-y-5 pb-10">
      <KepalaBuku judul="Akses Grup" ket="Siapa boleh membuka, membuat, mengubah, dan menghapus apa, per submenu." namaBaru="Grup baru"
                  onBaru={() => buku.buka(null, 'Data Baru')} buku={buku} />
      <div hidden={buku.aktif !== 'daftar'}>
        <KartuDaftar cari={cari} setCari={setCari} labelCari="Cari grup atau pengguna" jumlah={grup ? `${tampil.length} grup` : ''}>
          <table className="w-full min-w-[40rem] text-sm">
            <thead className={kepalaTabel}><tr>
              <th className="w-72 px-4 py-2.5 font-medium"><button type="button" onClick={() => setNaik(!naik)} className="flex items-center gap-1">Nama Grup<ChevronUpDownIcon className="h-4 w-4" /></button></th>
              <th className="px-4 py-2.5 font-medium">Daftar Pengguna</th><th className="w-40 px-4 py-2.5 font-medium">Pemakaian</th></tr></thead>
            <tbody className={isiTabel}>
              {!grup ? [0, 1, 2, 3].map((i) => <tr key={i}><td colSpan={3} className="px-4 py-3"><Skeleton className="h-4 w-full" /></td></tr>) : tampil.map((x) => (
                <tr key={x.id} onClick={() => buku.buka(x.id, x.nama)} className={`cursor-pointer ${barisTabel}`}>
                  <td className="px-4 py-2.5"><button type="button" className="text-left font-medium text-primary-700 hover:underline dark:text-primary-300">{x.nama}</button></td>
                  <td className="px-4 py-2.5">{x.pengguna.map((p) => p.username).join(', ') || <span className="text-gray-400">Belum ada</span>}</td>
                  <td className="px-4 py-2.5"><StatusPill tone={NADA[x.mode]}>{MODE[x.mode].label}</StatusPill></td>
                </tr>
              ))}
              {grup && !tampil.length && <tr><td colSpan={3} className="px-4 py-10 text-center text-gray-500 dark:text-gray-400">Tidak ada grup yang cocok.</td></tr>}
            </tbody>
          </table>
        </KartuDaftar>
      </div>
      {grup && katalog && buku.tabs.map((t) => (
        <div key={t.kunci} hidden={buku.aktif !== t.kunci}>
          <FormGrup id={t.id} grup={grup} orang={orang} katalog={katalog} onStatus={(judul, berubah) => buku.ubah(t.kunci, { judul, berubah })}
                    onTersimpan={(x) => { buku.ubah(t.kunci, { id: x.id }); muat() }} onHapus={() => { buku.tutup(t.kunci, true); muat() }} />
        </div>
      ))}
    </div>
  )
}
