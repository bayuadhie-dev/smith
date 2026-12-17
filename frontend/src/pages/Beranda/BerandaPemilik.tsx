import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import toast from 'react-hot-toast'
import axiosInstance from '../../utils/axiosConfig'
import { useDataHidup } from '../../hooks/useDataHidup'
import LoadingSpinner from '../../components/Common/LoadingSpinner'
import IzinDitolak from './IzinDitolak'
import RincianUang, { JenisRincian } from './RincianUang'

/** Beranda Pemilik - dikunci ke satu akun di sisi server (utils/pemilik.py).
 *
 *  Isinya bukan hal baru: semuanya sudah ada di halaman masing-masing. Yang
 *  baru adalah kumpulannya - yang mandek baru ketahuan kalau kebetulan
 *  halamannya dibuka, dan itu yang bikin PO menggantung berhari-hari tanpa ada
 *  yang tahu.
 */

const API = '/api/beranda-pemilik'
// Pengguna aktif lebih sering karena paling cepat berubah dan paling ringan.
const DETIK_AKTIF = 5
const DETIK_RINGKASAN = 10

interface Dokumen { nomor: string; keterangan: string; sejak: string | null; hari: number | null; nilai?: number; tautan: string }
interface Mandek { judul: string; tautan: string; jumlah: number; semua: Dokumen[] }
interface Lubang { judul: string; jumlah: number; dari: number; tautan: string; kenapa: string; semua: { kode: string; nama: string }[] }
interface Ringkasan {
  waktu_server: string
  nama: string
  mandek: Mandek[]
  lubang_data: Lubang[]
  tanpa_konfigurasi_persetujuan: string[]
  uang: { kas_bank: number; piutang: number; utang: number }
}
interface Aktif { username: string; nama: string; sedang: string; terakhir: string; dari_ip: string | null; terekam: boolean }
interface Modul { modul: string; kode: string; gerakan: number; orang: number; terakhir: string | null }
interface AkunTidur { username: string; nama: string; terakhir_masuk: string | null; keterangan: string }
interface Kesalahan { alamat: string; pesan: string; modul: string; jumlah: number; terakhir: string; pengguna: string[] }

type Tab = 'beranda' | 'izin' | 'pemakaian' | 'kesalahan' | 'pengumuman'
const TAB: { kunci: Tab; label: string }[] = [
  { kunci: 'beranda', label: 'Beranda' },
  { kunci: 'izin', label: 'Izin ditolak' },
  { kunci: 'pemakaian', label: 'Pemakaian' },
  { kunci: 'kesalahan', label: 'Kesalahan' },
  { kunci: 'pengumuman', label: 'Pengumuman' },
]

const rupiah = (n: number) => `Rp ${Number(n || 0).toLocaleString('id-ID', { maximumFractionDigits: 0 })}`
const tanggal = (s: string | null) =>
  s ? new Date(s).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' }) : '-'

/** "3 menit lalu" lebih cepat dibaca daripada jam-menit saat yang dicari adalah
 *  siapa yang sedang online sekarang. */
const berapaLalu = (s: string, sekarang: number) => {
  const detik = Math.max(0, Math.round((sekarang - new Date(s).getTime()) / 1000))
  if (detik < 60) return 'barusan'
  const menit = Math.round(detik / 60)
  if (menit < 60) return `${menit} menit lalu`
  const jam = Math.round(menit / 60)
  return jam < 24 ? `${jam} jam lalu` : `${Math.round(jam / 24)} hari lalu`
}

const JENIS_DOKUMEN: Record<string, string> = {
  purchase_order: 'Pesanan Pembelian', sales_order: 'Pesanan Penjualan',
  stock_transfer: 'Pemindahan Stok', stock_opname: 'Stok Opname',
  inventory_adjustment: 'Penyesuaian Stok',
}

export default function BerandaPemilik() {
  const ringkasan = useDataHidup<Ringkasan>(`${API}/ringkasan`, {}, DETIK_RINGKASAN)
  const data = ringkasan.data
  const [menit, setMenit] = useState(15)
  const orang = useDataHidup<{ waktu_server: string; pengguna: Aktif[] }>(`${API}/pengguna-aktif`, { menit }, DETIK_AKTIF)
  const aktif = orang.data?.pengguna || []
  // Jam diambil dari server, bukan dari jam komputer ini - supaya "3 menit
  // lalu" tidak meleset kalau jam laptopnya sendiri yang salah. Yang disimpan
  // selisihnya, jadi jamnya tetap benar di antara dua panggilan.
  const [selisihJam, setSelisihJam] = useState(0)
  const [kini, setKini] = useState(() => Date.now())
  const [tab, setTab] = useState<Tab>('beranda')
  const [rincian, setRincian] = useState<JenisRincian | null>(null)
  const buka = (j: JenisRincian) => setRincian((r) => (r === j ? null : j))

  const waktuServer = orang.data?.waktu_server
  useEffect(() => {
    if (waktuServer) setSelisihJam(new Date(waktuServer).getTime() - Date.now())
  }, [waktuServer])
  useEffect(() => {
    const t = setInterval(() => setKini(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  const jam = new Date(kini + selisihJam)

  if ([403, 404].includes(ringkasan.status ?? 0)) {
    return (
      <div className="p-6">
        <div className="fn-card p-8 text-center">
          <h1 className="text-xl font-semibold text-gray-900 dark:text-white">Halaman ini bukan untuk akun ini</h1>
          <p className="mt-2 text-sm text-gray-500 dark:text-gray-400">Beranda Pemilik hanya terbuka untuk satu akun.</p>
        </div>
      </div>
    )
  }
  if (ringkasan.memuat) return <LoadingSpinner />
  if (!data) {
    return (
      <div className="p-6">
        <div className="fn-card p-8 text-center text-sm text-red-600 dark:text-red-400">Beranda gagal dimuat. Dicoba lagi otomatis.</div>
      </div>
    )
  }

  const totalMandek = data.mandek.reduce((a, b) => a + b.jumlah, 0)

  return (
    <div className="space-y-6 p-4 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="fn-label mb-1.5">BERANDA PEMILIK</div>
          <h1 className="text-xl font-semibold tracking-tight leading-tight text-gray-900 dark:text-white sm:text-[28px]">
            Selamat datang, {data?.nama}
          </h1>
          <p className="mt-1 text-sm text-gray-600 dark:text-gray-300">
            {totalMandek > 0
              ? `${totalMandek} hal menunggu disentuh hari ini.`
              : 'Tidak ada yang mandek. Semua dokumen jalan.'}
          </p>
        </div>
        <div className="text-right">
          <div className="font-mono text-2xl font-semibold tabular-nums text-gray-900 dark:text-white">
            {jam.toLocaleTimeString('id-ID', { hour12: false })}
          </div>
          <div className="text-xs text-gray-500 dark:text-gray-400">
            {jam.toLocaleDateString('id-ID', { weekday: 'long', day: '2-digit', month: 'long', year: 'numeric' })}
          </div>
          <StatusLangsung gagal={ringkasan.gagal || orang.gagal} terakhir={ringkasan.terakhir} selisihJam={selisihJam} />
        </div>
      </div>

      <div className="flex flex-wrap gap-1 border-b border-gray-200 dark:border-gray-700">
        {TAB.map((t) => (
          <button
            key={t.kunci}
            type="button"
            onClick={() => setTab(t.kunci)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium ${
              tab === t.kunci
                ? 'border-primary-600 text-primary-700 dark:border-primary-400 dark:text-primary-300'
                : 'border-transparent text-gray-500 hover:text-gray-800 dark:text-gray-400 dark:hover:text-gray-100'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab !== 'beranda' && (
        <>
          {tab === 'izin' && <IzinDitolak />}
          {tab === 'pemakaian' && <Pemakaian />}
          {tab === 'kesalahan' && <DaftarKesalahan />}
          {tab === 'pengumuman' && <Pengumuman />}
        </>
      )}

      {tab === 'beranda' && (<>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Kartu label="Kas & bank" nilai={rupiah(data?.uang.kas_bank || 0)} terbuka={rincian === 'kas-bank'} onClick={() => buka('kas-bank')} />
        <Kartu label="Piutang belum tertagih" nilai={rupiah(data?.uang.piutang || 0)} terbuka={rincian === 'piutang'} onClick={() => buka('piutang')} />
        <Kartu label="Utang belum dibayar" nilai={rupiah(data?.uang.utang || 0)} terbuka={rincian === 'utang'} onClick={() => buka('utang')} />
      </div>
      {rincian && <RincianUang key={rincian} jenis={rincian} />}

      {(data?.tanpa_konfigurasi_persetujuan?.length ?? 0) > 0 && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-100">
          <p className="font-medium">Ada dokumen yang tidak bisa disetujui siapa pun kecuali akun ini.</p>
          <p className="mt-1">
            Jenis dokumen berikut belum punya konfigurasi persetujuan (siapa yang meninjau, siapa yang menyetujui):{' '}
            <span className="font-medium">
              {data!.tanpa_konfigurasi_persetujuan.map((t) => JENIS_DOKUMEN[t] || t).join(', ')}
            </span>.
          </p>
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <section className="fn-card p-4 sm:p-5">
          <h2 className="mb-3 text-sm font-semibold text-gray-900 dark:text-white">Yang sedang mandek</h2>
          {(data?.mandek.length ?? 0) === 0 ? (
            <p className="py-6 text-center text-sm text-gray-500 dark:text-gray-400">Tidak ada.</p>
          ) : (
            <ul className="space-y-3">
              {data!.mandek.map((m) => (
                <li key={m.judul} className="rounded-lg border border-gray-200 p-3 dark:border-gray-700">
                  <div className="flex items-center justify-between gap-3">
                    <Link to={m.tautan} className="text-sm font-medium text-primary-700 hover:underline dark:text-primary-300">
                      {m.judul}
                    </Link>
                    <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs font-medium text-gray-700 dark:bg-gray-700 dark:text-gray-200">
                      {m.jumlah}
                    </span>
                  </div>
                  <DaftarMandek isi={m.semua} />
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="fn-card p-4 sm:p-5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-gray-900 dark:text-white">
              Sedang memakai sistem <span className="text-gray-400">({aktif.length})</span>
            </h2>
            <select value={menit} onChange={(e) => setMenit(Number(e.target.value))} aria-label="Jendela waktu"
                    className="rounded-md border border-gray-300 bg-white px-2 py-1 text-xs dark:border-gray-600 dark:bg-gray-800 dark:text-white">
              <option value={5}>5 menit terakhir</option>
              <option value={15}>15 menit terakhir</option>
              <option value={60}>1 jam terakhir</option>
              <option value={480}>8 jam terakhir</option>
            </select>
          </div>
          {aktif.length === 0 ? (
            <p className="py-6 text-center text-sm text-gray-500 dark:text-gray-400">Tidak ada yang aktif.</p>
          ) : (
            <ul className="divide-y divide-gray-100 dark:divide-gray-800">
              {aktif.map((p) => (
                <li key={p.username} className="flex items-center justify-between gap-3 py-2">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium text-gray-900 dark:text-white">{p.nama}</p>
                    <p className="truncate text-xs text-gray-500 dark:text-gray-400">
                      {p.sedang}
                      {p.dari_ip && <span className="text-gray-400"> · {p.dari_ip}</span>}
                    </p>
                  </div>
                  <span className="shrink-0 text-xs text-gray-500 dark:text-gray-400">
                    {berapaLalu(p.terakhir, jam.getTime())}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-[11px] text-gray-400">
            Diperbarui tiap {DETIK_AKTIF} detik. Gerakan akun super admin memang tidak direkam,
            jadi mereka hanya terlihat dari waktu masuk terakhirnya.
          </p>
        </section>
      </div>

      <section className="fn-card p-4 sm:p-5">
        <h2 className="mb-3 text-sm font-semibold text-gray-900 dark:text-white">Lubang data</h2>
        {(data?.lubang_data.length ?? 0) === 0 ? (
          <p className="py-6 text-center text-sm text-gray-500 dark:text-gray-400">Tidak ada yang kosong.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 text-xs uppercase text-gray-500 dark:bg-gray-900 dark:text-gray-400">
                <tr>
                  <th className="px-3 py-2 text-left">Yang kosong</th>
                  <th className="px-3 py-2 text-right">Jumlah</th>
                  <th className="px-3 py-2 text-left">Kenapa perlu diisi</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                {data!.lubang_data.map((l) => (
                  <tr key={l.judul}>
                    <td className="px-3 py-2">
                      <Link to={l.tautan} className="font-medium text-primary-700 hover:underline dark:text-primary-300">{l.judul}</Link>
                      <details className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                        <summary className="cursor-pointer">Lihat semua ({l.semua.length})</summary>
                        <ul className="mt-1 max-h-64 space-y-0.5 overflow-y-auto">
                          {l.semua.map((x) => (
                            <li key={x.kode}><span className="font-medium text-gray-700 dark:text-gray-200">{x.kode}</span> {x.nama}</li>
                          ))}
                        </ul>
                      </details>
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">
                      <span className="font-medium">{l.jumlah}</span>
                      <span className="text-gray-400"> dari {l.dari}</span>
                    </td>
                    <td className="px-3 py-2 text-gray-500 dark:text-gray-400">{l.kenapa}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      </>)}
    </div>
  )
}

/** Layar yang diam-diam berhenti menyegarkan lebih berbahaya daripada layar
 *  kosong: angkanya tampak benar. Jadi putusnya disebut, berikut jam datanya. */
function StatusLangsung({ gagal, terakhir, selisihJam }: { gagal: boolean; terakhir: number | null; selisihJam: number }) {
  const pukul = terakhir ? new Date(terakhir + selisihJam).toLocaleTimeString('id-ID', { hour12: false }) : '-'
  return (
    <div role="status" className={`mt-2 inline-flex items-center gap-2 text-xs ${gagal ? 'font-medium text-red-600 dark:text-red-400' : 'text-gray-500 dark:text-gray-400'}`}>
      <span aria-hidden="true" className={`h-2 w-2 rounded-full ${gagal ? 'bg-red-500' : 'bg-emerald-500'}`} />
      {gagal ? `Terputus. Data terakhir pukul ${pukul}` : 'Langsung'}
    </div>
  )
}

const Kartu = ({ label, nilai, terbuka, onClick }: { label: string; nilai: string; terbuka: boolean; onClick: () => void }) => (
  <button type="button" onClick={onClick} aria-expanded={terbuka}
          className={`fn-card p-4 text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-600 ${terbuka ? 'ring-2 ring-primary-500' : ''}`}>
    <span className="fn-label block">{label}</span>
    <span className="mt-1 block text-lg font-semibold tabular-nums text-gray-900 dark:text-white">{nilai}</span>
    <span className="mt-1 block text-xs text-primary-700 dark:text-primary-300">{terbuka ? 'Tutup rincian' : 'Lihat rincian'}</span>
  </button>
)

/** Lima teratas dulu, sisanya dibuka di tempat - bukan disuruh mencari di halaman lain. */
function DaftarMandek({ isi }: { isi: Dokumen[] }) {
  const [semua, setSemua] = useState(false)
  return (
    <>
      <ul className={`mt-2 space-y-2 text-xs text-gray-500 dark:text-gray-400 ${semua ? 'max-h-96 overflow-y-auto' : ''}`}>
        {(semua ? isi : isi.slice(0, 5)).map((c) => (
          <li key={c.tautan} className="flex items-start justify-between gap-3">
            <span className="min-w-0">
              <Link to={c.tautan} className="font-medium text-primary-700 hover:underline dark:text-primary-300">{c.nomor}</Link>
              <span className="block truncate">{c.keterangan}</span>
            </span>
            <span className="shrink-0 text-right">
              {c.nilai !== undefined && <span className="block font-medium tabular-nums text-gray-700 dark:text-gray-200">{rupiah(c.nilai)}</span>}
              {tanggal(c.sejak)}{c.hari !== null && c.hari > 0 && ` (${c.hari} hari)`}
            </span>
          </li>
        ))}
      </ul>
      {isi.length > 5 && (
        <button type="button" onClick={() => setSemua((s) => !s)} className="mt-2 text-xs font-medium text-primary-700 hover:underline dark:text-primary-300">
          {semua ? 'Tampilkan 5 saja' : `Tampilkan semua (${isi.length})`}
        </button>
      )}
    </>
  )
}

// ---------------------------------------------------------------- pemakaian

/** Modul mana yang benar-benar dipakai, dan akun mana yang tidak pernah masuk.
 *  Selama ini pertanyaan itu dijawab dengan tebakan. */
function Pemakaian() {
  const [hari, setHari] = useState(30)
  const { data, memuat } = useDataHidup<{ modul: Modul[]; akun_tidur: AkunTidur[] }>(`${API}/pemakaian`, { hari }, 60)

  const terbanyak = Math.max(1, ...(data?.modul || []).map((m) => m.gerakan))

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-gray-600 dark:text-gray-300">
          Dihitung dari gerakan nyata di log, bukan dari jumlah menu.
        </p>
        <select value={hari} onChange={(e) => setHari(Number(e.target.value))} aria-label="Rentang"
                className="rounded-md border border-gray-300 bg-white px-2 py-1 text-xs dark:border-gray-600 dark:bg-gray-800 dark:text-white">
          <option value={7}>7 hari terakhir</option>
          <option value={30}>30 hari terakhir</option>
          <option value={90}>90 hari terakhir</option>
          <option value={365}>1 tahun terakhir</option>
        </select>
      </div>

      {memuat ? <LoadingSpinner /> : !data ? <p className="py-8 text-center text-sm text-red-600 dark:text-red-400">Gagal dimuat. Dicoba lagi otomatis.</p> : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <section className="fn-card p-4 sm:p-5">
            <h2 className="mb-3 text-sm font-semibold text-gray-900 dark:text-white">
              Modul yang dipakai <span className="text-gray-400">({data?.modul.length || 0})</span>
            </h2>
            {(data?.modul.length ?? 0) === 0 ? (
              <p className="py-6 text-center text-sm text-gray-500 dark:text-gray-400">Belum ada gerakan.</p>
            ) : (
              <ul className="space-y-2">
                {data!.modul.map((m) => (
                  <li key={m.kode}>
                    <div className="flex items-baseline justify-between gap-3 text-sm">
                      <span className="truncate text-gray-800 dark:text-gray-100">{m.modul}</span>
                      <span className="shrink-0 tabular-nums text-gray-500 dark:text-gray-400">
                        {m.gerakan.toLocaleString('id-ID')} <span className="text-gray-400">· {m.orang} orang</span>
                      </span>
                    </div>
                    <div className="mt-1 h-1.5 rounded-full bg-gray-100 dark:bg-gray-700">
                      <div className="h-1.5 rounded-full bg-primary-500" style={{ width: `${(m.gerakan / terbanyak) * 100}%` }} />
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="fn-card p-4 sm:p-5">
            <h2 className="mb-3 text-sm font-semibold text-gray-900 dark:text-white">
              Akun tidur <span className="text-gray-400">({data?.akun_tidur.length || 0})</span>
            </h2>
            {(data?.akun_tidur.length ?? 0) === 0 ? (
              <p className="py-6 text-center text-sm text-gray-500 dark:text-gray-400">Semua akun aktif dipakai.</p>
            ) : (
              <ul className="divide-y divide-gray-100 dark:divide-gray-800">
                {data!.akun_tidur.map((a) => (
                  <li key={a.username} className="flex items-center justify-between gap-3 py-2 text-sm">
                    <div className="min-w-0">
                      <p className="truncate font-medium text-gray-900 dark:text-white">{a.nama}</p>
                      <p className="truncate text-xs text-gray-500 dark:text-gray-400">{a.username}</p>
                    </div>
                    <span className="shrink-0 text-xs text-gray-500 dark:text-gray-400">{a.keterangan}</span>
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-3 text-[11px] text-gray-400">
              Akun yang tidak pernah dipakai sebaiknya dinonaktifkan - setiap akun hidup adalah satu pintu.
            </p>
          </section>
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- kesalahan

/** Permintaan yang gagal, dikelompokkan. Dulu ini cuma ketahuan kalau ada yang
 *  mengeluh lewat WhatsApp. */
function DaftarKesalahan() {
  const [hari, setHari] = useState(7)
  const { data, memuat } = useDataHidup<{ kesalahan: Kesalahan[]; total: number }>(`${API}/kesalahan`, { hari })

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-gray-600 dark:text-gray-300">
          {data ? `${data.total.toLocaleString('id-ID')} permintaan gagal, dikelompokkan jadi ${data.kesalahan.length} masalah.` : ' '}
        </p>
        <select value={hari} onChange={(e) => setHari(Number(e.target.value))} aria-label="Rentang"
                className="rounded-md border border-gray-300 bg-white px-2 py-1 text-xs dark:border-gray-600 dark:bg-gray-800 dark:text-white">
          <option value={1}>24 jam terakhir</option>
          <option value={7}>7 hari terakhir</option>
          <option value={30}>30 hari terakhir</option>
        </select>
      </div>

      {memuat ? <LoadingSpinner /> : !data ? <p className="py-8 text-center text-sm text-red-600 dark:text-red-400">Gagal dimuat. Dicoba lagi otomatis.</p> : (
        <section className="fn-card p-4 sm:p-5">
          {(data?.kesalahan.length ?? 0) === 0 ? (
            <p className="py-8 text-center text-sm text-gray-500 dark:text-gray-400">Tidak ada permintaan yang gagal.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead className="bg-gray-50 text-xs uppercase text-gray-500 dark:bg-gray-900 dark:text-gray-400">
                  <tr>
                    <th className="px-3 py-2 text-left">Alamat</th>
                    <th className="px-3 py-2 text-left">Modul</th>
                    <th className="px-3 py-2 text-left">Pesan</th>
                    <th className="px-3 py-2 text-right">Berapa kali</th>
                    <th className="px-3 py-2 text-left">Dialami</th>
                    <th className="px-3 py-2 text-left">Terakhir</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                  {data!.kesalahan.map((k) => (
                    <tr key={`${k.alamat}-${k.pesan}`}>
                      <td className="px-3 py-2 font-mono text-xs">{k.alamat}</td>
                      <td className="px-3 py-2">{k.modul}</td>
                      <td className="px-3 py-2">{k.pesan}</td>
                      <td className="px-3 py-2 text-right font-medium tabular-nums">{k.jumlah}</td>
                      <td className="px-3 py-2 text-xs text-gray-500 dark:text-gray-400">{k.pengguna.join(', ') || '-'}</td>
                      <td className="px-3 py-2 text-xs text-gray-500 dark:text-gray-400">
                        {new Date(k.terakhir).toLocaleString('id-ID', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="mt-3 text-[11px] text-gray-400">
            Gerakan akun super admin tidak direkam, jadi kesalahan yang hanya dialami akun super admin tidak muncul di sini.
          </p>
        </section>
      )}
    </div>
  )
}

// --------------------------------------------------------------- pengumuman

/** Satu pesan ke semua orang yang memakai sistem - untuk hal yang tidak bisa
 *  menunggu grup WhatsApp. */
function Pengumuman() {
  const [judul, setJudul] = useState('')
  const [pesan, setPesan] = useState('')
  const [jenis, setJenis] = useState('info')
  const [mengirim, setMengirim] = useState(false)

  const kirim = async () => {
    if (!judul.trim() || !pesan.trim()) { toast.error('Judul dan pesan wajib diisi'); return }
    setMengirim(true)
    try {
      const r = await axiosInstance.post(`${API}/pengumuman`, { judul, pesan, jenis })
      toast.success(`Terkirim ke ${r.data.terkirim} orang`)
      setJudul('')
      setPesan('')
    } catch (e: any) {
      toast.error(e?.response?.data?.error || 'Gagal mengirim pengumuman')
    } finally {
      setMengirim(false)
    }
  }

  return (
    <section className="fn-card max-w-2xl space-y-4 p-4 sm:p-5">
      <p className="text-sm text-gray-600 dark:text-gray-300">
        Masuk sebagai notifikasi di dalam sistem untuk semua pengguna aktif. Tidak terkirim ke WhatsApp atau email.
      </p>
      <div>
        <label htmlFor="judul-pengumuman" className="fn-label">Judul</label>
        <input id="judul-pengumuman" value={judul} onChange={(e) => setJudul(e.target.value)}
               className="input" maxLength={120} placeholder="Sistem akan direstart" />
      </div>
      <div>
        <label htmlFor="isi-pengumuman" className="fn-label">Pesan</label>
        <textarea id="isi-pengumuman" value={pesan} onChange={(e) => setPesan(e.target.value)} rows={4}
                  className="input" placeholder="Mohon simpan pekerjaan Anda. Sistem akan direstart pukul 17.00." />
      </div>
      <div>
        <label htmlFor="jenis-pengumuman" className="fn-label">Nada</label>
        <select id="jenis-pengumuman" value={jenis} onChange={(e) => setJenis(e.target.value)} className="input">
          <option value="info">Pemberitahuan biasa</option>
          <option value="warning">Peringatan</option>
          <option value="error">Mendesak</option>
        </select>
      </div>
      <div className="flex justify-end">
        <button type="button" onClick={kirim} disabled={mengirim} className="btn-primary disabled:opacity-50">
          {mengirim ? 'Mengirim...' : 'Kirim ke semua pengguna'}
        </button>
      </div>
    </section>
  )
}
