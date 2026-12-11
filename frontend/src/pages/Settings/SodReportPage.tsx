/**
 * Laporan pemisahan tugas.
 *
 * Dua bagian yang tidak boleh dibaca sebagai hal yang sama:
 *
 *   Kapabilitas - akun yang izinnya memungkinkan mengajukan sekaligus
 *                 meloloskan jenis dokumen yang sama. Risiko, bukan
 *                 pelanggaran: sejak 2026-12-11 orang yang sama diblokir di
 *                 dokumen yang sama.
 *   Kejadian    - dokumen yang pengaju dan penyetujunya benar-benar orang
 *                 yang sama. Sudah terjadi, sebagian besar dari sebelum
 *                 penjagaannya ada.
 *
 * Super admin ditampilkan terpisah dan menonjol: `is_super_admin` melewati
 * seluruh RBAC, jadi akun itu memegang semua wewenang di semua modul. Kalau
 * ditampilkan sebagai satu baris konflik biasa, kenyataan itu terkubur.
 */
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ExclamationTriangleIcon, KeyIcon, ShieldExclamationIcon,
} from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import { PageHeader, Panel } from '../../components/ui/PageKit'
import { showError } from '../../components/ui'
import { Skeleton } from '../../components/ui/Skeleton'

interface Bentrok {
  resource: string
  aksi_mengajukan: string[]
  aksi_meloloskan: string[]
  lewat_role: string[]
}
interface Kapabilitas {
  user_id: number
  username: string
  full_name: string | null
  bentrok: Bentrok[]
}
interface Kejadian {
  dokumen: string
  nomor: string | null
  tahap: string
  oleh: string
  user_id: number
}
interface Laporan {
  kapabilitas: Kapabilitas[]
  super_admin: { user_id: number; username: string; full_name: string | null }[]
  kejadian: Kejadian[]
  kejadian_per_dokumen: { dokumen: string; jumlah: number }[]
  tidak_terperiksa: { dokumen: string; sebab: string }[]
  ringkasan: {
    akun_rangkap: number
    akun_super_admin: number
    kejadian: number
    dibatasi: boolean
  }
  aksi: { mengajukan: string[]; meloloskan: string[] }
}

export default function SodReportPage() {
  const [d, setD] = useState<Laporan | null>(null)
  const [memuat, setMemuat] = useState(true)

  useEffect(() => {
    axiosInstance.get('/api/sod/laporan')
      .then((r) => setD(r.data))
      .catch(() => showError('Laporan pemisahan tugas gagal dimuat'))
      .finally(() => setMemuat(false))
  }, [])

  if (memuat) {
    return (
      <div className="space-y-4 p-6">
        {[0, 1, 2].map((i) => <Skeleton key={i} className="h-24 w-full" />)}
      </div>
    )
  }
  if (!d) {
    return <div className="p-6 text-sm text-gray-500 dark:text-gray-400">Laporan tidak tersedia.</div>
  }

  const th = 'px-3 py-2 text-left text-xs font-medium uppercase text-gray-500 dark:text-gray-400'
  const td = 'px-3 py-2 align-top text-sm text-gray-700 dark:text-gray-200'

  return (
    <div className="space-y-4 p-6">
      <PageHeader
        eyebrow="PENGATURAN"
        title="Laporan Pemisahan Tugas"
        subtitle="Siapa bisa mengajukan sekaligus meloloskan, dan dokumen mana yang pengaju dan penyetujunya orang yang sama"
      />

      <div className="grid gap-3 sm:grid-cols-3">
        {([
          ['Akun rangkap wewenang', d.ringkasan.akun_rangkap, 'bisa mengajukan dan meloloskan jenis dokumen yang sama'],
          ['Akun super admin', d.ringkasan.akun_super_admin, 'memegang semua wewenang di semua modul'],
          ['Kejadian tercatat', d.ringkasan.kejadian, 'dokumen yang pengaju dan penyetujunya sama'],
        ] as const).map(([judul, nilai, ket]) => (
          <div key={judul} className="fn-card p-4">
            <p className="text-xs uppercase text-gray-500 dark:text-gray-400">{judul}</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums text-gray-900 dark:text-white">{nilai}</p>
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{ket}</p>
          </div>
        ))}
      </div>

      <div className="fn-card flex items-start gap-3 border-l-4 border-l-emerald-600 p-4">
        <ShieldExclamationIcon className="mt-0.5 h-5 w-5 flex-shrink-0 text-emerald-700 dark:text-emerald-400" />
        <p className="text-sm text-gray-600 dark:text-gray-300">
          Rangkap wewenang di bawah <strong>bukan</strong> berarti ada yang menyetujui dokumennya
          sendiri — itu sudah diblokir sistem. Yang dilaporkan di sini wewenangnya, yang tetap perlu
          diketahui karena penjagaannya menahan per dokumen, bukan mencabut wewenangnya.{' '}
          <Link to="/app/settings/approval-config" className="underline">Konfigurasi Approval</Link>
        </p>
      </div>

      {d.super_admin.length > 0 && (
        <Panel title="Akun super admin">
          <div className="flex items-start gap-3">
            <KeyIcon className="mt-0.5 h-5 w-5 flex-shrink-0 text-amber-600 dark:text-amber-400" />
            <div className="text-sm text-gray-700 dark:text-gray-200">
              <p>
                Akun ini melewati seluruh pemeriksaan hak akses, jadi memegang
                <strong> semua </strong>wewenang di semua modul — tidak bisa dirangkum jadi
                daftar bentrok per modul. Pemisahan tugas tetap berlaku untuknya: tidak bisa
                menyetujui dokumen yang dia ajukan sendiri.
              </p>
              <ul className="mt-2 space-y-1">
                {d.super_admin.map((u) => (
                  <li key={u.user_id} className="text-gray-900 dark:text-white">
                    {u.full_name || u.username}{' '}
                    <span className="text-xs text-gray-500 dark:text-gray-400">({u.username})</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </Panel>
      )}

      <Panel title="Rangkap wewenang per akun">
        {d.kapabilitas.length === 0 ? (
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Tidak ada akun non-super-admin yang bisa mengajukan sekaligus meloloskan jenis
            dokumen yang sama.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full">
              <thead><tr>
                <th className={th}>Akun</th>
                <th className={th}>Jenis dokumen</th>
                <th className={th}>Bisa mengajukan</th>
                <th className={th}>Bisa meloloskan</th>
                <th className={th}>Lewat peran</th>
              </tr></thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {d.kapabilitas.flatMap((u) => u.bentrok.map((b, i) => (
                  <tr key={`${u.user_id}-${b.resource}`}>
                    <td className={td}>
                      {i === 0 && (
                        <>
                          {u.full_name || u.username}
                          <span className="block text-xs text-gray-500 dark:text-gray-400">{u.username}</span>
                        </>
                      )}
                    </td>
                    <td className={`${td} font-mono text-xs`}>{b.resource}</td>
                    <td className={`${td} text-xs`}>{b.aksi_mengajukan.join(', ')}</td>
                    <td className={`${td} text-xs text-amber-700 dark:text-amber-400`}>
                      {b.aksi_meloloskan.join(', ')}
                    </td>
                    <td className={`${td} text-xs`}>{b.lewat_role.join(', ')}</td>
                  </tr>
                )))}
              </tbody>
            </table>
          </div>
        )}
        <p className="mt-3 text-xs text-gray-500 dark:text-gray-400">
          Dihitung dari aksi izin: mengajukan = {d.aksi.mengajukan.join(', ')}; meloloskan ={' '}
          {d.aksi.meloloskan.join(', ')}.
        </p>
      </Panel>

      <Panel title="Kejadian: pengaju dan penyetuju orang yang sama">
        {d.kejadian.length === 0 ? (
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Tidak ada dokumen yang pengaju dan penyetujunya orang yang sama.
          </p>
        ) : (
          <>
            <div className="mb-3 flex flex-wrap gap-2">
              {d.kejadian_per_dokumen.map((k) => (
                <span key={k.dokumen}
                      className="rounded-md bg-amber-50 px-2 py-1 text-xs text-amber-800 dark:bg-amber-900/30 dark:text-amber-200">
                  {k.dokumen}: {k.jumlah}
                </span>
              ))}
            </div>
            <div className="overflow-x-auto">
              <table className="min-w-full">
                <thead><tr>
                  <th className={th}>Jenis dokumen</th>
                  <th className={th}>Nomor</th>
                  <th className={th}>Tahap</th>
                  <th className={th}>Oleh</th>
                </tr></thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {d.kejadian.map((k, i) => (
                    <tr key={`${k.dokumen}-${k.nomor}-${k.tahap}-${i}`}>
                      <td className={td}>{k.dokumen}</td>
                      <td className={`${td} font-mono text-xs`}>{k.nomor || '—'}</td>
                      <td className={`${td} text-xs`}>{k.tahap}</td>
                      <td className={td}>{k.oleh}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {d.ringkasan.dibatasi && (
              <p className="mt-3 flex items-start gap-2 text-sm text-amber-700 dark:text-amber-400">
                <ExclamationTriangleIcon className="mt-0.5 h-4 w-4 flex-shrink-0" />
                Daftarnya dipotong pada batas per jenis dokumen — jumlah sebenarnya bisa lebih
                banyak dari yang terlihat.
              </p>
            )}
          </>
        )}
      </Panel>

      <Panel title="Yang tidak bisa diperiksa laporan ini">
        <ul className="space-y-2 text-sm text-gray-600 dark:text-gray-300">
          {d.tidak_terperiksa.map((x) => (
            <li key={x.dokumen}>
              <span className="font-medium text-gray-900 dark:text-white">{x.dokumen}</span>
              {' — '}{x.sebab}
            </li>
          ))}
        </ul>
      </Panel>
    </div>
  )
}
