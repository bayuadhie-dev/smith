/**
 * Pengguna, mengikuti Accurate Online: Administrator boleh semuanya, Operator
 * mengikuti Akses Grup yang dipilih. Menggantikan halaman "Pengguna & Peran".
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import axiosInstance from '../../utils/axiosConfig'
import { confirmDialog, showError, showSuccess } from '../../components/ui'
import { useUrlFilter } from '../../hooks/useUrlState'
import { useCekDampak } from '../../components/Settings/CekDampak'
import { Skeleton } from '../../components/ui/Skeleton'
import { BarisIsian, KartuDaftar, KepalaBuku, LembarData, Pemilih, TombolHapus, TombolSimpan, barisTabel, isiTabel, kepalaTabel, kotak, useTabBuka } from '../../components/Settings/BukuData'
import { StatusPill } from '../../components/ui/PageKit'

interface Akun {
  id: number; username: string; email: string; full_name: string; phone: string | null; department: string | null; position: string | null
  is_active: boolean; is_super_admin: boolean; catat_aktivitas: boolean; last_login: string | null; roles: { id: number; name: string }[]
}
type Grup = { id: number; nama: string }
const KOSONG = { full_name: '', username: '', email: '', phone: '', department: '', position: '', password: '', ulang: '', is_active: true, administrator: false, grup: [] as number[] }
const pesan = (e: any, lain: string) => e?.response?.data?.error || lain
const waktu = (s: string | null) => (s ? new Date(s).toLocaleString('id-ID', { dateStyle: 'medium', timeStyle: 'short' }) : 'Belum pernah')
const status = (a: Akun) => (a.is_active ? 'Aktif' : a.last_login ? 'Nonaktif' : 'Belum diaktifkan')
const PilStatus = ({ akun }: { akun: Akun }) => <StatusPill tone={akun.is_active ? 'ok' : 'muted'}>{status(akun)}</StatusPill>

function FormPengguna({ akun, grup, onStatus, onTersimpan, onHapus }: {
  akun: Akun | null; grup: Grup[]; onStatus: (judul: string, berubah: boolean) => void; onTersimpan: (id: number) => void; onHapus: () => void
}) {
  const [form, setForm] = useState(() => (akun ? {
    ...KOSONG, full_name: akun.full_name, username: akun.username, email: akun.email, phone: akun.phone || '', department: akun.department || '', position: akun.position || '',
    is_active: akun.is_active, administrator: akun.is_super_admin, grup: akun.roles.map((r) => r.id).filter((id) => grup.some((g) => g.id === id)),
  } : KOSONG))
  const [berubah, setBerubah] = useState(false)
  const [sibuk, setSibuk] = useState(false)
  const { cek, jendela } = useCekDampak()
  useEffect(() => { onStatus(akun?.username || 'Data Baru', berubah) })
  const ubah = (x: Partial<typeof KOSONG>) => { setForm((f) => ({ ...f, ...x })); setBerubah(true) }
  const teks = (k: 'full_name' | 'username' | 'email' | 'phone' | 'department' | 'position', label: string, jenis = 'text') =>
    <input type={jenis} className={kotak} aria-label={label} autoComplete="off" value={form[k]} onChange={(e) => ubah({ [k]: e.target.value })} />

  const simpan = async () => {
    const salah = !form.full_name.trim() || !form.username.trim() ? 'Nama lengkap dan username wajib diisi'
      : !/^\S+@\S+\.\S+$/.test(form.email.trim()) ? 'Email belum benar'
      : !akun && !form.password ? 'Kata sandi wajib diisi untuk pengguna baru'
      : form.password && form.password.length < 8 ? 'Kata sandi paling sedikit 8 huruf'
      : form.password !== form.ulang ? 'Kedua kata sandi tidak sama'
      : !form.administrator && !form.grup.length ? 'Pilih Akses Grup untuk Operator' : ''
    if (salah) { showError(salah); return }
    if (form.administrator && !akun?.is_super_admin && !(await confirmDialog(`${form.username} akan boleh membuka dan mengubah semuanya, termasuk Pengaturan. Lanjutkan?`))) return
    setSibuk(true)
    try {
      const punya = akun?.roles.map((r) => r.id) || []
      if (akun?.is_active && !akun.is_super_admin && !form.administrator && punya.some((i) => !form.grup.includes(i))
        && !(await cek({ user_id: akun.id, role_ids: form.grup }))) return
      const { ulang: _u, administrator, grup: role_ids, password, ...isi } = form
      const kirim = {
        ...isi, full_name: isi.full_name.trim(), username: isi.username.trim(), email: isi.email.trim(), role_ids, ...(password && { password }),
        ...((akun?.is_super_admin || false) !== administrator && { is_super_admin: administrator, is_admin: administrator }),
      }
      const r = akun ? await axiosInstance.put(`/api/settings/users/${akun.id}`, kirim) : await axiosInstance.post('/api/settings/users', kirim)
      setBerubah(false); setForm((f) => ({ ...f, password: '', ulang: '' })); onTersimpan(r.data.user.id); showSuccess('Pengguna tersimpan')
    } catch (e) { showError(pesan(e, 'Pengguna gagal disimpan')) } finally { setSibuk(false) }
  }
  const hapus = async () => {
    if (!akun || !(await confirmDialog(`Hapus permanen pengguna ${akun.username}? Kalau hanya ingin menutup aksesnya, pilih Nonaktif.`, { danger: true }))) return
    setSibuk(true)
    try { await axiosInstance.delete(`/api/settings/users/${akun.id}/permanent`); showSuccess('Pengguna dihapus'); onHapus() }
    catch (e) { showError(pesan(e, 'Pengguna gagal dihapus')); setSibuk(false) }
  }

  return (
    <LembarData judul={akun?.full_name || 'Pengguna baru'} status={akun && <PilStatus akun={akun} />} tombol={<>
      <TombolHapus onClick={hapus} disabled={sibuk || !akun || akun.is_super_admin} alasan={akun ? 'Administrator tidak bisa dihapus' : 'Belum disimpan'} />
      <TombolSimpan onClick={simpan} disabled={sibuk || !berubah} alasan="Belum ada perubahan" />
    </>}>
      <div className="grid gap-x-10 gap-y-5 p-5 xl:grid-cols-2">
        <div className="space-y-5">
          <BarisIsian label="Nama Lengkap" wajib>{teks('full_name', 'Nama Lengkap')}</BarisIsian>
          <BarisIsian label="Username" wajib>{teks('username', 'Username')}</BarisIsian>
          <BarisIsian label="Email" wajib>{teks('email', 'Email', 'email')}</BarisIsian>
          <BarisIsian label="Tingkat Akses" wajib>
            <label className="flex items-center gap-2 py-1.5 text-sm"><input type="radio" checked={form.administrator} onChange={() => ubah({ administrator: true })} />Administrator (boleh semuanya)</label>
            <label className="flex items-center gap-2 py-1.5 text-sm"><input type="radio" checked={!form.administrator} onChange={() => ubah({ administrator: false })} />Operator (mengikuti Akses Grup)</label>
          </BarisIsian>
          {!form.administrator && <BarisIsian label="Akses Grup" wajib><Pemilih label="Akses Grup" pilihan={grup} nilai={form.grup} onUbah={(x) => ubah({ grup: x })} />
            {form.grup.length > 1 && <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">Haknya gabungan dari semua grup ini.</p>}</BarisIsian>}
        </div>
        <div className="space-y-5">
          <BarisIsian label="Status">
            <label className="flex items-center gap-2 py-1.5 text-sm"><input type="radio" checked={form.is_active} onChange={() => ubah({ is_active: true })} />Aktif</label>
            <label className="flex items-center gap-2 py-1.5 text-sm"><input type="radio" checked={!form.is_active} onChange={() => ubah({ is_active: false })} />Nonaktif (tidak bisa masuk, data tetap ada)</label>
          </BarisIsian>
          <BarisIsian label={akun ? 'Kata Sandi Baru' : 'Kata Sandi'} wajib={!akun}>
            <input type="password" autoComplete="new-password" className={kotak} aria-label="Kata Sandi" value={form.password} onChange={(e) => ubah({ password: e.target.value })} />
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{akun ? 'Kosongkan kalau tidak diganti. ' : ''}Penggunanya diminta mengganti sendiri saat masuk.</p>
          </BarisIsian>
          <BarisIsian label="Ulangi Kata Sandi" wajib={!akun}><input type="password" autoComplete="new-password" className={kotak} aria-label="Ulangi Kata Sandi" value={form.ulang} onChange={(e) => ubah({ ulang: e.target.value })} /></BarisIsian>
          <BarisIsian label="Telepon">{teks('phone', 'Telepon')}</BarisIsian>
          <BarisIsian label="Departemen">{teks('department', 'Departemen')}</BarisIsian>
          <BarisIsian label="Jabatan">{teks('position', 'Jabatan')}</BarisIsian>
          {akun && <BarisIsian label="Terakhir Masuk"><p className="py-1.5 text-sm text-gray-700 dark:text-gray-300">{waktu(akun.last_login)}</p></BarisIsian>}
          {akun && !akun.catat_aktivitas && <BarisIsian label="Riwayat Aktivitas"><p className="py-1.5 text-sm text-gray-700 dark:text-gray-300">Tidak dicatat untuk akun ini</p></BarisIsian>}
        </div>
      </div>
      {jendela}
    </LembarData>
  )
}

export default function Pengguna() {
  const [akun, setAkun] = useState<Akun[] | null>(null)
  const [grup, setGrup] = useState<Grup[]>([])
  const [cari, setCari] = useState('')
  const [saring, setSaring] = useUrlFilter<'aktif' | 'nonaktif' | 'semua'>('status', 'aktif')
  const buku = useTabBuka()
  const muat = useCallback(async () => {
    try {
      const [a, b] = await Promise.all([axiosInstance.get('/api/settings/users'), axiosInstance.get('/api/akses-grup')])
      setAkun(a.data.users); setGrup(b.data.grup)
    } catch (e) { setAkun((x) => x || []); showError(pesan(e, 'Daftar pengguna gagal dimuat')) }
  }, [])
  useEffect(() => { muat() }, [muat])
  const tampil = useMemo(() => {
    const q = cari.trim().toLowerCase()
    return (akun || []).filter((a) => (saring === 'semua' || a.is_active === (saring === 'aktif'))
      && (!q || `${a.full_name} ${a.username} ${a.email} ${a.roles.map((r) => r.name).join(' ')}`.toLowerCase().includes(q)))
      .sort((a, b) => a.full_name.localeCompare(b.full_name, 'id'))
  }, [akun, cari, saring])
  const mati = (akun || []).filter((a) => !a.is_active).length

  return (
    <div className="space-y-5 pb-10">
      <KepalaBuku judul="Pengguna" ket="Akun yang boleh masuk dan Akses Grup yang dipakainya." namaBaru="Pengguna baru"
                  onBaru={() => buku.buka(null, 'Data Baru')} buku={buku} />
      <div hidden={buku.aktif !== 'daftar'}>
        <KartuDaftar cari={cari} setCari={setCari} labelCari="Cari nama, username, atau grup" jumlah={akun ? `${tampil.length} pengguna` : ''} saringan={
          <select className={`${kotak} !w-auto pr-9`} aria-label="Saring status" value={saring} onChange={(e) => setSaring(e.target.value as typeof saring)}>
            <option value="aktif">Aktif</option><option value="nonaktif">Nonaktif dan belum diaktifkan ({mati})</option><option value="semua">Semua</option>
          </select>}>
          <table className="w-full min-w-[56rem] text-sm">
            <thead className={kepalaTabel}><tr>{['Nama Lengkap', 'Username', 'Email', 'Tingkat Akses', 'Akses Grup', 'Status', 'Terakhir Masuk'].map((t) =>
              <th key={t} className="px-4 py-2.5 font-medium">{t}</th>)}</tr></thead>
            <tbody className={isiTabel}>
              {!akun ? [0, 1, 2, 3].map((i) => <tr key={i}><td colSpan={7} className="px-4 py-3"><Skeleton className="h-4 w-full" /></td></tr>) : tampil.map((a) => (
                <tr key={a.id} onClick={() => buku.buka(a.id, a.username)} className={`cursor-pointer ${barisTabel}`}>
                  <td className="px-4 py-2.5"><button type="button" className="text-left font-medium text-primary-700 hover:underline dark:text-primary-300">{a.full_name}</button></td><td className="px-4 py-2.5">{a.username}</td><td className="px-4 py-2.5">{a.email}</td>
                  <td className="px-4 py-2.5">{a.is_super_admin ? 'Administrator' : 'Operator'}</td>
                  <td className="px-4 py-2.5">{a.is_super_admin ? <span className="text-gray-400">Semua</span> : a.roles.map((r) => r.name).join(', ') || <span className="text-red-600 dark:text-red-400">Belum ada</span>}</td>
                  <td className="px-4 py-2.5"><PilStatus akun={a} /></td><td className="whitespace-nowrap px-4 py-2.5 tabular-nums">{waktu(a.last_login)}</td>
                </tr>
              ))}
              {akun && !tampil.length && <tr><td colSpan={7} className="px-4 py-10 text-center text-gray-500 dark:text-gray-400">Tidak ada pengguna yang cocok.</td></tr>}
            </tbody>
          </table>
        </KartuDaftar>
      </div>
      {akun && buku.tabs.map((t) => (
        <div key={t.kunci} hidden={buku.aktif !== t.kunci}>
          <FormPengguna akun={akun.find((a) => a.id === t.id) || null} grup={grup} onStatus={(judul, berubah) => buku.ubah(t.kunci, { judul, berubah })}
                        onTersimpan={(id) => { buku.ubah(t.kunci, { id }); muat() }} onHapus={() => { buku.tutup(t.kunci, true); muat() }} />
        </div>
      ))}
    </div>
  )
}
