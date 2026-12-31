/**
 * Akses Grup, tata letaknya mengikuti Accurate Online: daftar grup, tab Umum
 * (nama, jam, pengguna), dan tab Hak Akses (modul di kiri, tabel centang di
 * kanan). Aturannya dihitung server di backend/utils/akses.py.
 */
import { useEffect, useMemo, useState } from 'react'
import { ArrowPathIcon, MagnifyingGlassIcon, PlusIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import { PageHeader, StatusPill } from '../../components/ui/PageKit'
import { confirmDialog, showError, showSuccess } from '../../components/ui'
import { Skeleton } from '../../components/ui/Skeleton'

type Orang = { id: number; nama: string; username: string }
type Mode = 'lama' | 'uji' | 'berlaku'
interface Grup {
  id: number; nama: string; keterangan: string; mode: Mode
  jam_mulai: string | null; jam_selesai: string | null; pengguna: Orang[]; hak?: [string, string][]
}
interface Submenu { kunci: string; modul: string; bagian: string; nama: string; hak: string[] }
interface Catatan { pengguna: string; fungsi: string[]; hari: number; terakhir: string }
interface Form { id: number | null; nama: string; keterangan: string; jam_mulai: string; jam_selesai: string; pengguna: number[]; hak: Set<string> }

const KOLOM = [['buat', 'Buat'], ['ubah', 'Ubah'], ['hapus', 'Hapus'], ['lihat', 'Lihat']] as const
const SAKLAR = [['setujui', 'Setujui'], ['proses', 'Proses'], ['cetak', 'Cetak']] as const
const MODE: Record<Mode, { label: string; tone: 'muted' | 'info' | 'ok'; arti: string }> = {
  lama: { label: 'Hak lama', tone: 'muted', arti: 'Centang di sini baru rancangan. Yang dipakai masih hak akses lama.' },
  uji: { label: 'Uji coba', tone: 'info', arti: 'Belum ada yang ditolak. Sistem mencatat apa yang akan ditolak kalau centang ini diberlakukan.' },
  berlaku: { label: 'Berlaku', tone: 'ok', arti: 'Menu dan server mengikuti centang di sini.' },
}
const KHUSUS = 'Hak Khusus'
const gabung = (kunci: string, hak: string) => `${kunci}|${hak}`
const pesan = (e: any, lain: string) => e?.response?.data?.error || lain
const kotak = 'w-full rounded-md border border-gray-300 bg-white px-2 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white'
const tombol = 'rounded-md border border-gray-300 px-3 py-1.5 text-sm disabled:opacity-50 dark:border-gray-600 dark:text-gray-200'
const centang = 'h-4 w-4 rounded border-gray-300 text-primary-600'

export default function AksesGrup() {
  const [grup, setGrup] = useState<Grup[]>([])
  const [orang, setOrang] = useState<Orang[]>([])
  const [submenu, setSubmenu] = useState<Submenu[]>([])
  const [khusus, setKhusus] = useState<{ hak: string; nama: string }[]>([])
  const [memuat, setMemuat] = useState(true)
  const [sibuk, setSibuk] = useState(false)
  const [cari, setCari] = useState('')
  const [form, setForm] = useState<Form | null>(null)
  const [berubah, setBerubah] = useState(false)
  const [tab, setTab] = useState<'umum' | 'hak' | 'uji'>('umum')
  const [modul, setModul] = useState('')
  const [cariHak, setCariHak] = useState('')
  const [catatan, setCatatan] = useState<Catatan[] | null>(null)

  const muat = async () => {
    try {
      const [a, b] = await Promise.all([axiosInstance.get('/api/akses-grup'), axiosInstance.get('/api/akses-grup/katalog')])
      setGrup(a.data.grup); setOrang(a.data.pengguna)
      setSubmenu(b.data.submenu); setKhusus(b.data.khusus)
      setModul((m) => m || b.data.submenu[0]?.modul || KHUSUS)
    } catch (e) {
      showError(pesan(e, 'Daftar grup gagal dimuat'))
    } finally {
      setMemuat(false)
    }
  }
  useEffect(() => { muat() }, [])

  const aktif = grup.find((g) => g.id === form?.id)
  const mode: Mode = aktif?.mode || 'berlaku'
  const daftarModul = useMemo(() => [...new Set(submenu.map((s) => s.modul)), KHUSUS], [submenu])
  const tampil = useMemo(() => {
    const q = cari.trim().toLowerCase()
    return grup.filter((g) => !q || g.nama.toLowerCase().includes(q) || g.pengguna.some((p) => p.nama.toLowerCase().includes(q)))
  }, [grup, cari])
  const baris = useMemo(() => {
    const q = cariHak.trim().toLowerCase()
    return submenu.filter((s) => (q ? `${s.modul} ${s.bagian} ${s.nama}`.toLowerCase().includes(q) : s.modul === modul))
  }, [submenu, modul, cariHak])
  const jumlah = useMemo(() => {
    const n: Record<string, number> = {}
    submenu.forEach((s) => { if (form && s.hak.some((h) => form.hak.has(gabung(s.kunci, h)))) n[s.modul] = (n[s.modul] || 0) + 1 })
    return n
  }, [submenu, form])

  const isiForm = (g: Grup) => {
    setForm({
      id: g.id, nama: g.nama, keterangan: g.keterangan, jam_mulai: g.jam_mulai || '', jam_selesai: g.jam_selesai || '',
      pengguna: g.pengguna.map((p) => p.id), hak: new Set((g.hak || []).map(([k, h]) => gabung(k, h))),
    })
    setBerubah(false)
  }
  const bolehTinggalkan = async () => !berubah || confirmDialog('Perubahan belum disimpan. Tinggalkan grup ini?')
  const buka = async (g: Grup) => {
    if (g.id === form?.id || !(await bolehTinggalkan())) return
    try {
      isiForm((await axiosInstance.get(`/api/akses-grup/${g.id}`)).data)
      setCatatan(null); setTab((t) => (t === 'uji' ? 'umum' : t))
    } catch (e) {
      showError(pesan(e, 'Grup gagal dibuka'))
    }
  }
  const baru = async () => {
    if (!(await bolehTinggalkan())) return
    setForm({ id: null, nama: '', keterangan: '', jam_mulai: '', jam_selesai: '', pengguna: [], hak: new Set() })
    setTab('umum'); setBerubah(true); setCatatan(null)
  }
  const ubah = (x: Partial<Form>) => { setForm((f) => f && { ...f, ...x }); setBerubah(true) }
  const pasang = (kunci: string[], nyala: boolean) => {
    if (!form) return
    const hak = new Set(form.hak)
    kunci.forEach((k) => (nyala ? hak.add(k) : hak.delete(k)))
    ubah({ hak })
  }

  const simpan = async () => {
    if (!form) return
    setSibuk(true)
    try {
      const isi = { ...form, hak: [...form.hak].map((k) => k.split('|')) }
      const { data } = form.id ? await axiosInstance.put(`/api/akses-grup/${form.id}`, isi) : await axiosInstance.post('/api/akses-grup', isi)
      isiForm(data); await muat(); showSuccess('Grup tersimpan')
    } catch (e) {
      showError(pesan(e, 'Grup gagal disimpan'))
    } finally {
      setSibuk(false)
    }
  }
  const salin = async (dari: string) => {
    if (!form || !dari) return
    try {
      const url = dari === 'sekarang' ? `/api/akses-grup/${form.id}/hak-sekarang` : `/api/akses-grup/${dari}`
      const { data } = await axiosInstance.get(url)
      ubah({ hak: new Set((data.hak as [string, string][]).map(([k, h]) => gabung(k, h))) })
      showSuccess('Hak disalin. Periksa, lalu simpan.')
    } catch (e) {
      showError(pesan(e, 'Hak gagal disalin'))
    }
  }
  const gantiMode = async (m: Mode) => {
    if (!aktif || m === mode) return
    if (berubah) { showError('Simpan perubahan dulu sebelum mengganti mode'); return }
    if (!(await confirmDialog(`${aktif.nama}: ${MODE[m].label}. ${MODE[m].arti} Lanjutkan?`))) return
    setSibuk(true)
    try {
      isiForm((await axiosInstance.put(`/api/akses-grup/${aktif.id}/mode`, { mode: m })).data)
      await muat(); showSuccess(`Mode sekarang: ${MODE[m].label}`)
    } catch (e) {
      showError(pesan(e, 'Mode gagal diganti'))
    } finally {
      setSibuk(false)
    }
  }
  const hapus = async () => {
    if (!aktif || !(await confirmDialog(`Hapus grup ${aktif.nama}?`, { danger: true }))) return
    try {
      await axiosInstance.delete(`/api/akses-grup/${aktif.id}`)
      setForm(null); setBerubah(false); await muat(); showSuccess('Grup dihapus')
    } catch (e) {
      showError(pesan(e, 'Grup gagal dihapus'))
    }
  }
  const bukaUji = async () => {
    setTab('uji'); setCatatan(null)
    try {
      setCatatan((await axiosInstance.get(`/api/akses-grup/${form?.id}/uji`)).data.catatan)
    } catch (e) {
      setCatatan([]); showError(pesan(e, 'Hasil uji gagal dimuat'))
    }
  }

  const kotakHak = (s: Submenu, hak: string, label: string) => {
    if (!form || !s.hak.includes(hak)) return null
    const k = gabung(s.kunci, hak)
    return <input type="checkbox" className={centang} aria-label={`${label} ${s.nama}`} checked={form.hak.has(k)}
                  onChange={(e) => pasang([k], e.target.checked)} />
  }
  const kotakKolom = (hak: string, label: string) => {
    const k = baris.filter((s) => s.hak.includes(hak)).map((s) => gabung(s.kunci, hak))
    if (!form || !k.length) return null
    return <input type="checkbox" className={centang} aria-label={`${label} semua baris`} checked={k.every((x) => form.hak.has(x))}
                  onChange={(e) => pasang(k, e.target.checked)} />
  }

  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="PENGATURAN" title="Akses Grup" subtitle="Pengguna mengikuti hak grupnya. Super admin selalu boleh semuanya." />
      {memuat ? (
        <div className="fn-card space-y-2 p-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-5 w-full" />)}</div>
      ) : (
        <div className="grid items-start gap-4 xl:grid-cols-[18rem_minmax(0,1fr)]">
          <div className="fn-card p-0">
            <div className="flex items-center gap-2 border-b border-gray-200 p-3 dark:border-gray-700">
              <button type="button" onClick={baru} className="btn-primary p-2" aria-label="Grup baru" title="Grup baru"><PlusIcon className="h-4 w-4" /></button>
              <button type="button" onClick={muat} className={tombol} aria-label="Muat ulang" title="Muat ulang"><ArrowPathIcon className="h-4 w-4" /></button>
              <input className={kotak} value={cari} onChange={(e) => setCari(e.target.value)} placeholder="Cari grup atau pengguna" aria-label="Cari grup" />
            </div>
            <div className="max-h-[70vh] overflow-y-auto">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-gray-50 text-left text-xs text-gray-500 dark:bg-gray-800 dark:text-gray-400">
                  <tr><th className="px-3 py-2 font-medium">Nama Grup</th><th className="px-3 py-2 font-medium">Daftar Pengguna</th></tr>
                </thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {tampil.map((g) => (
                    <tr key={g.id} onClick={() => buka(g)}
                        className={`cursor-pointer align-top hover:bg-gray-50 dark:hover:bg-gray-700/40 ${form?.id === g.id ? 'bg-primary-50 dark:bg-primary-900/20' : ''}`}>
                      <td className="px-3 py-2">
                        <button type="button" className="text-left font-medium text-gray-900 dark:text-white">{g.nama}</button>
                        <div className="mt-1"><StatusPill tone={MODE[g.mode].tone}>{MODE[g.mode].label}</StatusPill></div>
                      </td>
                      <td className="px-3 py-2 text-gray-600 dark:text-gray-300">{g.pengguna.map((p) => p.nama).join(', ') || '-'}</td>
                    </tr>
                  ))}
                  {!tampil.length && <tr><td colSpan={2} className="px-3 py-6 text-center text-gray-500">Tidak ada grup yang cocok.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>

          {!form ? (
            <div className="fn-card p-10 text-center text-sm text-gray-500 dark:text-gray-400">Pilih grup di daftar, atau buat grup baru.</div>
          ) : (
            <div className="fn-card min-w-0 p-0">
              <div className="flex flex-wrap items-center gap-2 border-b border-gray-200 px-4 py-2 dark:border-gray-700">
                <div role="tablist" className="flex gap-1">
                  {([['umum', 'Umum'], ['hak', 'Hak Akses'], ...(mode === 'uji' ? [['uji', 'Hasil Uji']] : [])] as ['umum' | 'hak' | 'uji', string][]).map(([k, t]) => (
                    <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => (k === 'uji' ? bukaUji() : setTab(k))}
                            className={`rounded-md px-3 py-1.5 text-sm ${tab === k ? 'bg-primary-600 text-white' : 'text-gray-600 hover:bg-gray-100 dark:text-gray-300 dark:hover:bg-gray-700'}`}>{t}</button>
                  ))}
                </div>
                <div className="ml-auto flex items-center gap-2">
                  {berubah && <span className="text-xs text-amber-700 dark:text-amber-300">Belum disimpan</span>}
                  {aktif && <button type="button" onClick={hapus} disabled={sibuk || aktif.pengguna.length > 0} className={tombol}
                                    title={aktif.pengguna.length ? 'Masih ada penggunanya' : undefined}>Hapus grup</button>}
                  <button type="button" onClick={simpan} disabled={sibuk || !berubah || !form.nama.trim()} className="btn-primary disabled:opacity-50">
                    {sibuk ? 'Menyimpan...' : 'Simpan'}
                  </button>
                </div>
              </div>

              {tab === 'umum' && (
                <div className="grid gap-4 p-4 md:grid-cols-2">
                  <label className="text-sm"><span className="mb-1 block text-xs text-gray-500">Nama Grup *</span>
                    <input className={kotak} value={form.nama} maxLength={80} onChange={(e) => ubah({ nama: e.target.value })} /></label>
                  <label className="text-sm"><span className="mb-1 block text-xs text-gray-500">Keterangan</span>
                    <input className={kotak} value={form.keterangan} onChange={(e) => ubah({ keterangan: e.target.value })} /></label>
                  <fieldset className="text-sm">
                    <legend className="mb-1 text-xs text-gray-500">Pembatasan Akses</legend>
                    <label className="flex items-center gap-2"><input type="radio" name="jam" checked={!form.jam_mulai && !form.jam_selesai}
                      onChange={() => ubah({ jam_mulai: '', jam_selesai: '' })} />Kapan saja</label>
                    <label className="mt-1 flex items-center gap-2"><input type="radio" name="jam" checked={!!(form.jam_mulai || form.jam_selesai)}
                      onChange={() => ubah({ jam_mulai: '07:00', jam_selesai: '19:00' })} />Terbatas pada waktu</label>
                    {(form.jam_mulai || form.jam_selesai) && (
                      <div className="mt-2 flex items-center gap-2">
                        <input type="time" aria-label="Jam mulai" className={kotak} value={form.jam_mulai} onChange={(e) => ubah({ jam_mulai: e.target.value })} />
                        <span>sampai</span>
                        <input type="time" aria-label="Jam selesai" className={kotak} value={form.jam_selesai} onChange={(e) => ubah({ jam_selesai: e.target.value })} />
                      </div>
                    )}
                  </fieldset>
                  {aktif && (
                    <fieldset className="text-sm">
                      <legend className="mb-1 text-xs text-gray-500">Pemakaian</legend>
                      <div className="flex flex-wrap gap-2">
                        {(Object.keys(MODE) as Mode[]).map((m) => (
                          <button key={m} type="button" aria-pressed={mode === m} disabled={sibuk} onClick={() => gantiMode(m)}
                                  className={mode === m ? 'btn-primary' : tombol}>{MODE[m].label}</button>
                        ))}
                      </div>
                      <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">{MODE[mode].arti}</p>
                    </fieldset>
                  )}
                  <div className="md:col-span-2">
                    <p className="mb-1 text-xs text-gray-500">Daftar Pengguna</p>
                    <div className="grid gap-1 sm:grid-cols-2 lg:grid-cols-3">
                      {orang.map((o) => (
                        <label key={o.id} className="flex items-center gap-2 text-sm text-gray-700 dark:text-gray-200">
                          <input type="checkbox" className={centang} checked={form.pengguna.includes(o.id)}
                                 onChange={(e) => ubah({ pengguna: e.target.checked ? [...form.pengguna, o.id] : form.pengguna.filter((i) => i !== o.id) })} />
                          {o.nama} <span className="text-xs text-gray-400">{o.username}</span>
                        </label>
                      ))}
                    </div>
                    <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">
                      Pengguna di beberapa grup mendapat gabungan haknya. Selama salah satu grupnya belum berlaku, hak lama yang dipakai.
                    </p>
                  </div>
                </div>
              )}

              {tab === 'hak' && (
                <div className="grid min-w-0 md:grid-cols-[10rem_minmax(0,1fr)]">
                  <nav aria-label="Modul" className="max-h-48 overflow-y-auto border-b border-gray-200 p-2 dark:border-gray-700 md:max-h-[70vh] md:border-b-0 md:border-r">
                    {daftarModul.map((m) => (
                      <button key={m} type="button" onClick={() => { setModul(m); setCariHak('') }}
                              className={`flex w-full items-center justify-between rounded-md px-2 py-1.5 text-left text-sm ${modul === m && !cariHak ? 'bg-primary-50 font-medium text-primary-700 dark:bg-primary-900/30 dark:text-primary-200' : 'text-gray-600 hover:bg-gray-100 dark:text-gray-300 dark:hover:bg-gray-700'}`}>
                        {m}<span className="text-xs text-gray-400">{m === KHUSUS ? khusus.filter((x) => form.hak.has(gabung('khusus', x.hak))).length || '' : jumlah[m] || ''}</span>
                      </button>
                    ))}
                  </nav>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2 p-3">
                      <div className="relative min-w-[12rem] flex-1">
                        <MagnifyingGlassIcon className="pointer-events-none absolute left-2 top-2 h-4 w-4 text-gray-400" />
                        <input className={`${kotak} pl-8`} value={cariHak} onChange={(e) => setCariHak(e.target.value)} placeholder="Cari submenu di semua modul" aria-label="Cari submenu" />
                      </div>
                      <select className={`${kotak} max-w-[14rem]`} value="" aria-label="Salin Hak" onChange={(e) => salin(e.target.value)}>
                        <option value="">Salin Hak dari...</option>
                        {aktif && <option value="sekarang">Hak lama grup ini</option>}
                        {grup.filter((g) => g.id !== form.id).map((g) => <option key={g.id} value={g.id}>{g.nama}</option>)}
                      </select>
                    </div>
                    <div className="max-h-[65vh] overflow-auto">
                      {modul === KHUSUS && !cariHak ? (
                        <div className="space-y-2 p-4">
                          {khusus.map((x) => (
                            <label key={x.hak} className="flex items-center gap-2 text-sm text-gray-700 dark:text-gray-200">
                              <input type="checkbox" className={centang} checked={form.hak.has(gabung('khusus', x.hak))}
                                     onChange={(e) => pasang([gabung('khusus', x.hak)], e.target.checked)} />{x.nama}
                            </label>
                          ))}
                        </div>
                      ) : (
                        <table className="w-full min-w-[38rem] text-sm">
                          <thead className="sticky top-0 z-10 bg-gray-50 text-xs text-gray-500 dark:bg-gray-800 dark:text-gray-400">
                            <tr><th className="px-3 py-2 text-left font-medium">Akses Menu</th>
                              {[...KOLOM, ...SAKLAR].map(([h, t]) => <th key={h} className="w-14 px-1 py-2 text-center font-medium">{t}</th>)}</tr>
                            <tr className="border-b border-gray-200 dark:border-gray-700"><td className="px-3 py-1.5">Centang satu kolom</td>
                              {[...KOLOM, ...SAKLAR].map(([h, t]) => <td key={h} className="py-1.5 text-center">{kotakKolom(h, t)}</td>)}</tr>
                          </thead>
                          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                            {baris.map((s) => (
                              <tr key={s.kunci}>
                                <td className="px-3 py-1.5 text-gray-900 dark:text-white">{s.nama}
                                  {(cariHak || s.bagian) && <span className="block text-xs text-gray-400">{[cariHak && s.modul, s.bagian].filter(Boolean).join(' > ')}</span>}</td>
                                {[...KOLOM, ...SAKLAR].map(([h, t]) => <td key={h} className="py-1.5 text-center">{kotakHak(s, h, t)}</td>)}
                              </tr>
                            ))}
                            {!baris.length && <tr><td colSpan={8} className="p-6 text-center text-gray-500">Tidak ada submenu yang cocok.</td></tr>}
                          </tbody>
                        </table>
                      )}
                    </div>
                    <p className="border-t border-gray-200 p-3 text-xs text-gray-500 dark:border-gray-700 dark:text-gray-400">
                      Tanpa centang sama sekali, menunya hilang dan server menolak. Kotak kosong berarti tindakan itu tidak ada di submenu tersebut.
                    </p>
                  </div>
                </div>
              )}

              {tab === 'uji' && (
                <div className="p-4">
                  <p className="mb-3 text-sm text-gray-600 dark:text-gray-300">Yang dilakukan pengguna selama uji coba tetapi akan ditolak oleh centang yang tersimpan sekarang.</p>
                  {!catatan ? <Skeleton className="h-5 w-full" /> : !catatan.length ? (
                    <p className="text-sm text-gray-500">Belum ada yang akan ditolak.</p>
                  ) : (
                    <table className="w-full text-sm">
                      <thead className="text-left text-xs text-gray-500"><tr><th className="py-1">Pengguna</th><th>Butuh salah satu hak ini</th><th className="text-right">Hari</th><th className="text-right">Terakhir</th></tr></thead>
                      <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                        {catatan.map((c, i) => (
                          <tr key={i} className="align-top"><td className="py-1.5 pr-3">{c.pengguna}</td><td className="pr-3">{c.fungsi.join(', ')}</td>
                            <td className="text-right tabular-nums">{c.hari}</td><td className="text-right tabular-nums">{new Date(c.terakhir).toLocaleString('id-ID', { dateStyle: 'short', timeStyle: 'short' })}</td></tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
