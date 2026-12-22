/**
 * Konfigurasi Approval per jenis transaksi.
 *
 * Sebelum layar ini ada, tabel `approval_configurations` cuma punya endpoint
 * GET - tidak ada cara menambah atau mengubah isinya kecuali lewat database.
 * Akibatnya di VPS Fengsheng isinya nol baris, dan `user_can_act_on()` gagal
 * ke sisi aman: semua orang selain admin ditolak dengan pesan "Belum ada
 * konfigurasi approval untuk jenis transaksi ini".
 *
 * Satu saklar di sini bagian dari pemisahan tugas (pemilik 2026-12-11):
 * "reviewer boleh menyetujui" normalnya MATI - yang me-review tahap pertama
 * tidak boleh menyetujui tahap kedua. Dinyalakan hanya untuk jenis transaksi
 * yang di pabrik ini memang ditangani satu orang. Larangan pengaju menyetujui
 * dokumennya sendiri tidak punya saklar dan tidak muncul di sini: itu berlaku
 * di mana saja, admin sekalipun.
 */
import SaklarPersetujuan from './SaklarPersetujuan'
import { useEffect, useMemo, useState } from 'react'
import { ShieldCheckIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import { PageHeader, Panel } from '../../components/ui/PageKit'
import { showError, showSuccess } from '../../components/ui'
import NumberInput from '../../components/ui/NumberInput'
import { Skeleton } from '../../components/ui/Skeleton'

interface Config {
  id: number
  transaction_type: string
  require_review: boolean
  require_approval: boolean
  allow_reviewer_edit: boolean
  allow_approver_edit: boolean
  reviewer_roles: string[]
  approver_roles: string[]
  auto_create_journal: boolean
  amount_threshold: number | null
  escalation_hours: number | null
  allow_reviewer_as_approver: boolean
  is_active: boolean
}

type Jenis = { code: string; label: string }

const KOSONG: Omit<Config, 'id'> = {
  transaction_type: '', require_review: true, require_approval: true,
  allow_reviewer_edit: true, allow_approver_edit: false,
  reviewer_roles: [], approver_roles: [], auto_create_journal: true,
  amount_threshold: null, escalation_hours: null,
  allow_reviewer_as_approver: false, is_active: true,
}

export default function ApprovalConfigPage() {
  const [daftar, setDaftar] = useState<Config[]>([])
  const [jenis, setJenis] = useState<Jenis[]>([])
  const [roles, setRoles] = useState<string[]>([])
  const [pilih, setPilih] = useState<number | 'baru' | null>(null)
  const [form, setForm] = useState<any>(null)
  const [memuat, setMemuat] = useState(true)
  const [busy, setBusy] = useState(false)

  const muat = async () => {
    try {
      const [a, b] = await Promise.all([
        axiosInstance.get('/api/approval/configurations?aktif=semua'),
        axiosInstance.get('/api/approval/configurations/options'),
      ])
      setDaftar(a.data.configurations || [])
      setJenis(b.data.transaction_types || [])
      setRoles(b.data.roles || [])
    } catch {
      showError('Konfigurasi approval gagal dimuat')
    } finally {
      setMemuat(false)
    }
  }
  useEffect(() => { muat() }, [])

  const namaJenis = useMemo(
    () => new Map(jenis.map((j) => [j.code, j.label])), [jenis])

  // Satu jenis transaksi cuma boleh punya satu konfigurasi, jadi yang sudah
  // terpakai tidak ditawarkan lagi saat membuat yang baru.
  const terpakai = useMemo(
    () => new Set(daftar.map((c) => c.transaction_type)), [daftar])

  const buka = (c: Config) => { setPilih(c.id); setForm({ ...c }) }
  const baru = () => { setPilih('baru'); setForm({ ...KOSONG }) }

  const ubahRole = (kolom: 'reviewer_roles' | 'approver_roles', role: string) =>
    setForm((f: any) => ({
      ...f,
      [kolom]: f[kolom].includes(role)
        ? f[kolom].filter((x: string) => x !== role)
        : [...f[kolom], role],
    }))

  const simpan = async () => {
    setBusy(true)
    try {
      const r = pilih === 'baru'
        ? await axiosInstance.post('/api/approval/configurations', form)
        : await axiosInstance.put(`/api/approval/configurations/${pilih}`, form)
      showSuccess(`Konfigurasi ${namaJenis.get(r.data.transaction_type) || r.data.transaction_type} tersimpan`)
      await muat()
      buka(r.data)
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Konfigurasi gagal disimpan')
    } finally {
      setBusy(false)
    }
  }

  const kotak = 'w-full rounded-md border border-gray-300 bg-white px-2 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white'
  const centang = 'h-4 w-4 rounded border-gray-300 text-emerald-600'

  const daftarRole = (kolom: 'reviewer_roles' | 'approver_roles', judul: string) => (
    <div>
      <p className="mb-1 text-xs text-gray-500 dark:text-gray-400">{judul}</p>
      {roles.length === 0 ? (
        <p className="text-sm text-amber-700 dark:text-amber-300">Belum ada role di sistem.</p>
      ) : (
        <div className="flex flex-wrap gap-2">
          {roles.map((r) => (
            <label key={r} className={`cursor-pointer rounded-md border px-2 py-1 text-sm ${
              form[kolom].includes(r)
                ? 'border-emerald-600 bg-emerald-50 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-200'
                : 'border-gray-300 text-gray-600 dark:border-gray-600 dark:text-gray-300'}`}>
              <input type="checkbox" className="sr-only" checked={form[kolom].includes(r)}
                     onChange={() => ubahRole(kolom, r)} />
              {r}
            </label>
          ))}
        </div>
      )}
    </div>
  )

  return (
    <div className="space-y-4 p-6">
      <PageHeader
        eyebrow="PENGATURAN"
        title="Konfigurasi Approval"
        subtitle="Siapa yang me-review dan menyetujui, per jenis transaksi"
        actions={<button type="button" onClick={baru} className="btn-primary">Jenis baru</button>}
      />

      <SaklarPersetujuan />

      <div className="fn-card flex items-start gap-3 border-l-4 border-l-emerald-600 p-4">
        <ShieldCheckIcon className="mt-0.5 h-5 w-5 flex-shrink-0 text-emerald-700 dark:text-emerald-400" />
        <p className="text-sm text-gray-600 dark:text-gray-300">
          <strong>Selama persetujuan aktif, pemisahan tugas selalu berlaku:</strong> yang mengajukan
          dokumen tidak bisa me-review atau menyetujui dokumennya sendiri — admin sekalipun.
          Yang bisa diatur di bawah hanya aturan keduanya: apakah orang yang me-review boleh
          melanjutkan menyetujui.
        </p>
      </div>

      {memuat ? (
        <div className="fn-card space-y-2 p-4">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-5 w-full" />)}</div>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[22rem_1fr]">
          <div className="fn-card divide-y divide-gray-100 p-0 dark:divide-gray-700">
            {daftar.length === 0 && (
              <p className="p-4 text-sm text-gray-500 dark:text-gray-400">
                Belum ada konfigurasi. Selama kosong, approval lewat Workflow hanya bisa
                dijalankan akun admin — yang lain ditolak karena jenis transaksinya belum diatur.
              </p>
            )}
            {daftar.map((c) => (
              <button key={c.id} type="button" onClick={() => buka(c)}
                      className={`block w-full px-4 py-3 text-left hover:bg-gray-50 dark:hover:bg-gray-700/40 ${
                        pilih === c.id ? 'bg-emerald-50 dark:bg-emerald-900/20' : ''}`}>
                <p className="text-sm font-medium text-gray-900 dark:text-white">
                  {namaJenis.get(c.transaction_type) || c.transaction_type}
                </p>
                <p className="text-xs text-gray-500 dark:text-gray-400">
                  {c.require_review ? `review: ${c.reviewer_roles.join(', ') || '—'}` : 'tanpa review'}
                  {' · '}
                  {c.require_approval ? `approve: ${c.approver_roles.join(', ') || '—'}` : 'tanpa approve'}
                  {c.allow_reviewer_as_approver && ' · reviewer boleh menyetujui'}
                  {!c.is_active && ' · nonaktif'}
                </p>
              </button>
            ))}
          </div>

          {!form ? (
            <div className="fn-card p-10 text-center text-sm text-gray-500 dark:text-gray-400">
              Pilih jenis transaksi di kiri, atau buat yang baru.
            </div>
          ) : (
            <div className="space-y-4">
              <Panel title="Jenis transaksi">
                <select className={kotak} value={form.transaction_type}
                        onChange={(e) => setForm({ ...form, transaction_type: e.target.value })}>
                  <option value="">Pilih jenis transaksi...</option>
                  {jenis
                    .filter((j) => j.code === form.transaction_type || !terpakai.has(j.code))
                    .map((j) => <option key={j.code} value={j.code}>{j.label}</option>)}
                </select>
              </Panel>

              <Panel title="Tahap review">
                <label className="mb-3 flex items-center gap-2 text-sm">
                  <input type="checkbox" className={centang} checked={form.require_review}
                         onChange={(e) => setForm({ ...form, require_review: e.target.checked })} />
                  Pakai tahap review sebelum approval
                </label>
                {form.require_review && daftarRole('reviewer_roles', 'Role yang boleh me-review')}
              </Panel>

              <Panel title="Tahap approval">
                <label className="mb-3 flex items-center gap-2 text-sm">
                  <input type="checkbox" className={centang} checked={form.require_approval}
                         onChange={(e) => setForm({ ...form, require_approval: e.target.checked })} />
                  Pakai tahap approval
                </label>
                {form.require_approval && daftarRole('approver_roles', 'Role yang boleh menyetujui')}
                <label className="mt-3 flex items-start gap-2 text-sm">
                  <input type="checkbox" className={`${centang} mt-0.5`}
                         checked={form.allow_reviewer_as_approver}
                         onChange={(e) => setForm({ ...form, allow_reviewer_as_approver: e.target.checked })} />
                  <span>
                    Reviewer boleh melanjutkan menyetujui
                    <span className="block text-xs text-gray-500 dark:text-gray-400">
                      Normalnya mati — dua tahap harus dua orang. Nyalakan hanya kalau jenis
                      transaksi ini memang ditangani satu orang.
                    </span>
                  </span>
                </label>
              </Panel>

              <Panel title="Lain-lain">
                <div className="grid gap-3 md:grid-cols-2">
                  <label className="text-sm">
                    <span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">
                      Batas nilai (kosong = semua nilai lewat approval)
                    </span>
                    <NumberInput className={kotak} value={form.amount_threshold ?? ''}
                                 onChange={(e: any) => setForm({
                                   ...form,
                                   amount_threshold: e.target.value === '' ? null : e.target.value })} />
                  </label>
                  <label className="text-sm">
                    <span className="mb-1 block text-xs text-gray-500 dark:text-gray-400">
                      Jam eskalasi (kosong = tanpa pengingat)
                    </span>
                    <NumberInput className={kotak} value={form.escalation_hours ?? ''}
                                 onChange={(e: any) => setForm({
                                   ...form,
                                   escalation_hours: e.target.value === '' ? null : e.target.value })} />
                  </label>
                </div>
                <div className="mt-3 space-y-2">
                  {([['allow_reviewer_edit', 'Reviewer boleh mengubah isi dokumen'],
                     ['allow_approver_edit', 'Approver boleh mengubah isi dokumen'],
                     ['auto_create_journal', 'Buat jurnal otomatis setelah disetujui'],
                     ['is_active', 'Konfigurasi ini aktif']] as const).map(([k, t]) => (
                    <label key={k} className="flex items-center gap-2 text-sm">
                      <input type="checkbox" className={centang} checked={!!form[k]}
                             onChange={(e) => setForm({ ...form, [k]: e.target.checked })} />
                      {t}
                    </label>
                  ))}
                </div>
              </Panel>

              <div className="flex justify-end gap-2">
                <button type="button" onClick={() => { setForm(null); setPilih(null) }}
                        className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-gray-600 dark:text-gray-200">
                  Batal
                </button>
                <button type="button" onClick={simpan} disabled={busy || !form.transaction_type}
                        className="btn-primary disabled:opacity-50">
                  {busy ? 'Menyimpan...' : 'Simpan'}
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
