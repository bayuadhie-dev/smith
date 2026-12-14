/**
 * Kartu pengawasan ethanol untuk Bea dan Cukai.
 *
 * Dibuka lewat tautan tanpa login, jadi tidak ada rangka aplikasi di sini:
 * tidak ada menu, tidak ada tombol yang mengubah apa pun.
 *
 * Batas isinya ditetapkan Presiden Direktur 2026-11-26 sesudah melihat versi
 * pertama: kuantitas liter saja - tanpa rupiah (termasuk nilai cukai yang
 * dibebaskan), tanpa nomor dokumen internal, tanpa baris rincian yang harus
 * diklik, tanpa unduhan PDF, tanpa tombol cetak. Dari dokumen asalnya tersisa
 * nama pemasok saja, sebagai kolom biasa. Jangan dikembalikan tanpa keputusan
 * baru. (Aturan cetak di CSS dibiarkan: kalau pemeriksa menekan Ctrl+P sendiri,
 * hasilnya tetap rapi - yang dicoret tombolnya, bukan kemampuan mencetaknya.)
 */
import { useCallback, useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { getBaseURL } from '../../utils/apiConfig'

interface Mutasi {
  tanggal: string | null; jenis: string; batch: string | null
  pemasok: string | null; produk: string | null
  masuk: number; keluar: number; saldo: number
}
interface Data {
  barang: { kode: string; nama: string; satuan: string }
  periode: { dari: string | null; sampai: string | null }
  ringkasan: { saldo_awal: number; masuk: number; keluar: number; saldo_akhir: number }
  mutasi: Mutasi[]
  stok_sekarang: { batch: string | null; jumlah: number; tersedia: number; status: string;
                   kedaluwarsa: string | null; gudang: string | null }[]
  data_per: string
}

const angka = (n: number | null | undefined) =>
  n === null || n === undefined ? '-' : n.toLocaleString('id-ID', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

const tanggalPanjang = (iso: string | null | undefined) => {
  if (!iso) return '-'
  const d = new Date(iso.length <= 10 ? `${iso}T00:00:00` : iso)
  return d.toLocaleDateString('id-ID', { day: '2-digit', month: 'long', year: 'numeric' })
}

/** Di dalam tabel tanggalnya diringkas supaya kolomnya tidak saling mendorong. */
const tanggalRingkas = (iso: string | null | undefined) => {
  if (!iso) return '-'
  const d = new Date(iso.length <= 10 ? `${iso}T00:00:00` : iso)
  return d.toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' })
}

const JENIS_LABEL: Record<string, string> = {
  penerimaan: 'Penerimaan', pemakaian: 'Pemakaian', penyesuaian: 'Penyesuaian',
}

/** Status stok dalam bahasa pemeriksanya - dulu tampil apa adanya ("available"). */
const STATUS_LABEL: Record<string, string> = {
  available: 'Tersedia', released: 'Tersedia', quarantine: 'Karantina', reject: 'Ditolak',
}

// Satu gaya tabel untuk Mutasi dan Stok.
const KEPALA = 'bg-emerald-800 text-left text-[11px] uppercase tracking-wide text-white dark:bg-emerald-900'
const TH = 'whitespace-nowrap px-2.5 py-2 font-semibold'
const TD = 'px-2.5 py-3 align-top text-gray-700 dark:text-gray-300'
const TDN = 'fn-num whitespace-nowrap px-2.5 py-3 text-right align-top text-gray-900 dark:text-white'

function LencanaJenis({ jenis }: { jenis: string }) {
  const warna = jenis === 'penerimaan'
    ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300'
    : jenis === 'pemakaian'
      ? 'bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300'
      : 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200'
  return <span className={`inline-block rounded px-2 py-0.5 text-xs font-medium ${warna}`}>{JENIS_LABEL[jenis] || jenis}</span>
}

function LencanaStatus({ status }: { status: string }) {
  const baik = status === 'available' || status === 'released'
  const warna = baik
    ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300'
    : 'bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300'
  return <span className={`inline-block rounded px-2 py-0.5 text-xs font-medium ${warna}`}>{STATUS_LABEL[status] || status}</span>
}

function AngkaKecil({ label, nilai, tebal }: { label: string; nilai: string; tebal?: boolean }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] uppercase tracking-wide text-gray-500 dark:text-gray-400">{label}</dt>
      <dd className={`fn-num truncate text-sm text-gray-900 dark:text-white ${tebal ? 'font-semibold' : ''}`}>{nilai}</dd>
    </div>
  )
}

export default function PengawasanEthanol() {
  const { token = '' } = useParams()
  const [data, setData] = useState<Data | null>(null)
  const [galat, setGalat] = useState('')
  const [memuat, setMemuat] = useState(true)
  const [dari, setDari] = useState('')
  const [sampai, setSampai] = useState('')

  const ambil = useCallback(async () => {
    setMemuat(true)
    setGalat('')
    try {
      const q = new URLSearchParams()
      if (dari) q.set('dari', dari)
      if (sampai) q.set('sampai', sampai)
      const r = await fetch(`${getBaseURL()}/api/pengawasan/ethanol/${token}?${q}`)
      const isi = await r.json()
      if (!r.ok) throw new Error(isi?.error || 'Gagal memuat data')
      setData(isi)
    } catch (e: any) {
      setData(null)
      setGalat(e?.message || 'Gagal memuat data')
    } finally {
      setMemuat(false)
    }
  }, [token, dari, sampai])

  useEffect(() => { ambil() }, [ambil])

  if (memuat && !data) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-gray-50 dark:bg-gray-900">
        <div className="fn-card is-loading h-32 w-80" />
      </div>
    )
  }

  if (galat) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-gray-50 p-6 dark:bg-gray-900">
        <div className="fn-card max-w-md p-6 text-center">
          <div className="fn-label mb-1.5">PENGAWASAN &middot; BEA DAN CUKAI</div>
          <h1 className="text-lg font-semibold text-gray-900 dark:text-white">Tautan tidak bisa dibuka</h1>
          <p className="mt-2 text-sm text-gray-600 dark:text-gray-300">{galat}</p>
        </div>
      </div>
    )
  }
  if (!data) return null

  const r = data.ringkasan
  const satuan = data.barang.satuan

  return (
    <div className="min-h-screen bg-gray-50 dark:bg-gray-900 print:bg-white">
      <div className="mx-auto max-w-5xl space-y-6 px-4 py-6 print:max-w-none print:py-0">

        <header>
          <div className="fn-label mb-1.5">PENGAWASAN &middot; BEA DAN CUKAI</div>
          <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-gray-900 dark:text-white">
            Kartu Pengawasan Ethanol
          </h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-2">
            <span className="fn-num rounded bg-gray-100 px-2 py-0.5 text-xs font-medium text-gray-700 dark:bg-gray-700 dark:text-gray-200">
              {data.barang.kode}
            </span>
            <span className="text-sm text-gray-700 dark:text-gray-300">{data.barang.nama}</span>
            <span className="rounded bg-indigo-100 px-2 py-0.5 text-xs font-medium text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-300">
              satuan {satuan}
            </span>
          </div>
          <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">
            PT Fengsheng Nonwoven Indonesia &middot; data per {new Date(data.data_per).toLocaleString('id-ID')}
          </p>
        </header>

        <div className="fn-card p-4 print:hidden">
          {/* Di HP dua kolom berdampingan selebar layar; dulu bertumpuk dengan
              lebar tetap dan menyisakan ruang kosong di kanan. */}
          <div className="grid grid-cols-2 items-end gap-3 sm:flex sm:flex-wrap">
            <label className="min-w-0 text-sm">
              <span className="fn-label mb-1 block">Dari tanggal</span>
              <input type="date" className="input w-full sm:w-44" value={dari} onChange={(e) => setDari(e.target.value)} />
            </label>
            <label className="min-w-0 text-sm">
              <span className="fn-label mb-1 block">Sampai tanggal</span>
              <input type="date" className="input w-full sm:w-44" value={sampai} onChange={(e) => setSampai(e.target.value)} />
            </label>
            {(dari || sampai) && (
              <button type="button" className="btn-secondary" onClick={() => { setDari(''); setSampai('') }}>
                Tampilkan semua
              </button>
            )}
          </div>
        </div>

        <section className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {[['Saldo awal', r.saldo_awal], ['Masuk', r.masuk], ['Dipakai', r.keluar], ['Saldo akhir', r.saldo_akhir]].map(
            ([label, nilai]) => (
              <div key={label as string} className="fn-card fn-card-sm p-4">
                <p className="fn-label">{label}</p>
                <p className="fn-num mt-1 text-xl font-semibold text-gray-900 dark:text-white">{angka(nilai as number)}</p>
                <p className="text-xs text-gray-500 dark:text-gray-400">{satuan}</p>
              </div>
            ))}
        </section>

        {/* Mutasi adalah isi utama kartu ini - yang ditelusuri pemeriksa adalah
            perjalanan barangnya, bukan angka ringkasnya. Barisnya rata: tidak
            ada yang perlu diklik, semua yang ditampilkan sudah ada di kolom.

            Dua bentuk, isi sama (keluhan Presdir 2026-12-14: "di beberapa jenis
            layar ga konsisten"): di HP tabel tujuh kolom terpotong dan justru
            kolom Masuk/Keluar/Saldo yang hilang tanpa tanda bisa digeser - jadi
            di bawah 768 px tiap baris jadi kartu. Saat dicetak selalu tabel. */}
        <section className="fn-card overflow-hidden p-0">
          <div className="flex flex-wrap items-baseline gap-3 border-b border-gray-200 px-5 py-4 dark:border-gray-700">
            <h2 className="text-lg font-bold text-gray-900 dark:text-white">Mutasi</h2>
            <span className="rounded bg-emerald-100 px-2 py-0.5 text-xs font-medium text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-300">
              penerimaan &rarr; pemakaian &rarr; barang jadi
            </span>
          </div>

          {/* HP: kartu per baris */}
          <div className="space-y-3 p-4 md:hidden print:hidden">
            {data.mutasi.map((m, i) => (
              <div key={i} className="rounded-lg border border-gray-200 p-3 dark:border-gray-700">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium text-gray-900 dark:text-white">{tanggalRingkas(m.tanggal)}</span>
                  <LencanaJenis jenis={m.jenis} />
                </div>
                <p className="mt-1 text-sm text-gray-700 dark:text-gray-300">{m.pemasok || m.produk || '-'}</p>
                <p className="fn-num text-xs text-gray-500 dark:text-gray-400">Batch {m.batch || '-'}</p>
                <dl className="mt-3 grid grid-cols-3 gap-2 border-t border-gray-100 pt-2 dark:border-gray-700">
                  <AngkaKecil label="Masuk" nilai={m.masuk ? angka(m.masuk) : '-'} />
                  <AngkaKecil label="Keluar" nilai={m.keluar ? angka(m.keluar) : '-'} />
                  <AngkaKecil label="Saldo" nilai={angka(m.saldo)} tebal />
                </dl>
              </div>
            ))}
            {data.mutasi.length === 0 && (
              <p className="py-6 text-center text-sm text-gray-500 dark:text-gray-400">Belum ada mutasi pada periode ini.</p>
            )}
            {data.mutasi.length > 0 && (
              <div className="rounded-lg bg-gray-100 p-3 dark:bg-gray-900/40">
                <p className="text-sm font-semibold text-gray-800 dark:text-gray-100">Jumlah periode ini</p>
                <dl className="mt-2 grid grid-cols-3 gap-2">
                  <AngkaKecil label="Masuk" nilai={angka(r.masuk)} tebal />
                  <AngkaKecil label="Keluar" nilai={angka(r.keluar)} tebal />
                  <AngkaKecil label="Saldo" nilai={angka(r.saldo_akhir)} tebal />
                </dl>
              </div>
            )}
          </div>

          {/* Tablet ke atas, dan saat dicetak: tabel. Tanggal dan jenis
              digabung satu kolom supaya nama pemasok tidak terlipat tiga baris
              di layar 768 px. */}
          <div className="hidden px-4 pb-5 pt-4 md:block print:block">
            <table className="w-full text-sm">
              <thead>
                <tr className={KEPALA}>
                  <th className={`${TH} rounded-l`}>Tanggal / Jenis</th>
                  <th className={TH}>Batch</th>
                  <th className={TH}>Pemasok / Pemakaian</th>
                  <th className={`${TH} text-right`}>Masuk</th>
                  <th className={`${TH} text-right`}>Keluar</th>
                  <th className={`${TH} rounded-r text-right`}>Saldo</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {data.mutasi.map((m, i) => (
                  <tr key={i}>
                    <td className={`${TD} whitespace-nowrap`}>
                      <div className="text-gray-900 dark:text-white">{tanggalRingkas(m.tanggal)}</div>
                      <div className="mt-1"><LencanaJenis jenis={m.jenis} /></div>
                    </td>
                    <td className={`${TD} fn-num whitespace-nowrap`}>{m.batch || '-'}</td>
                    <td className={TD}>{m.pemasok || m.produk || '-'}</td>
                    <td className={TDN}>{m.masuk ? angka(m.masuk) : '-'}</td>
                    <td className={TDN}>{m.keluar ? angka(m.keluar) : '-'}</td>
                    <td className={`${TDN} font-semibold`}>{angka(m.saldo)}</td>
                  </tr>
                ))}
                {data.mutasi.length === 0 && (
                  <tr><td colSpan={6} className="py-6 text-center text-gray-500 dark:text-gray-400">Belum ada mutasi pada periode ini.</td></tr>
                )}
                {data.mutasi.length > 0 && (
                  <tr className="border-t-2 border-gray-300 bg-gray-50 font-semibold dark:border-gray-600 dark:bg-gray-900/40">
                    <td className={TD} colSpan={3}>Jumlah periode ini</td>
                    <td className={TDN}>{angka(r.masuk)}</td>
                    <td className={TDN}>{angka(r.keluar)}</td>
                    <td className={TDN}>{angka(r.saldo_akhir)}</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>

        {/* Stok memakai gaya tabel yang SAMA dengan Mutasi - dulu kepala
            kolomnya beda gaya dan nomor batch tebal di satu tabel, tipis di
            tabel lain, jadi dua bagian satu halaman terbaca seperti dari dua
            aplikasi berbeda. */}
        <section className="fn-card overflow-hidden p-0">
          <div className="border-b border-gray-200 px-5 py-4 dark:border-gray-700">
            <h2 className="text-lg font-bold text-gray-900 dark:text-white">Stok Saat Ini</h2>
          </div>

          <div className="space-y-3 p-4 md:hidden print:hidden">
            {data.stok_sekarang.map((st, i) => (
              <div key={i} className="rounded-lg border border-gray-200 p-3 dark:border-gray-700">
                <div className="flex items-start justify-between gap-2">
                  <span className="fn-num text-sm text-gray-900 dark:text-white">{st.batch || '-'}</span>
                  <span className="fn-num whitespace-nowrap text-sm font-semibold text-gray-900 dark:text-white">
                    {angka(st.jumlah)} {satuan}
                  </span>
                </div>
                <p className="mt-1 text-sm text-gray-700 dark:text-gray-300">{st.gudang || '-'}</p>
                <div className="mt-2 flex items-center justify-between gap-2 text-xs text-gray-500 dark:text-gray-400">
                  <span>Kedaluwarsa {tanggalRingkas(st.kedaluwarsa)}</span>
                  <LencanaStatus status={st.status} />
                </div>
              </div>
            ))}
            {data.stok_sekarang.length === 0 && (
              <p className="py-6 text-center text-sm text-gray-500 dark:text-gray-400">Tidak ada stok tersisa.</p>
            )}
          </div>

          <div className="hidden px-4 pb-5 pt-4 md:block print:block">
            <table className="w-full text-sm">
              <thead>
                <tr className={KEPALA}>
                  <th className={`${TH} rounded-l`}>Batch</th>
                  <th className={TH}>Gudang</th>
                  <th className={TH}>Kedaluwarsa</th>
                  <th className={TH}>Status</th>
                  <th className={`${TH} rounded-r text-right`}>Jumlah</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {data.stok_sekarang.map((st, i) => (
                  <tr key={i}>
                    <td className={`${TD} fn-num whitespace-nowrap`}>{st.batch || '-'}</td>
                    <td className={TD}>{st.gudang || '-'}</td>
                    <td className={`${TD} whitespace-nowrap`}>{tanggalRingkas(st.kedaluwarsa)}</td>
                    <td className={TD}><LencanaStatus status={st.status} /></td>
                    <td className={`${TDN} font-semibold`}>{angka(st.jumlah)} {satuan}</td>
                  </tr>
                ))}
                {data.stok_sekarang.length === 0 && (
                  <tr><td colSpan={5} className="py-6 text-center text-gray-500 dark:text-gray-400">Tidak ada stok tersisa.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </section>

        <footer className="pb-2 text-xs text-gray-500 dark:text-gray-400">
          Seluruh angka dalam satuan {satuan}. Periode{' '}
          {tanggalPanjang(data.periode.dari) !== '-' ? tanggalPanjang(data.periode.dari) : 'awal pencatatan'} sampai{' '}
          {tanggalPanjang(data.periode.sampai) !== '-' ? tanggalPanjang(data.periode.sampai) : 'sekarang'}.
          Data langsung dari sistem ERP PT Fengsheng Nonwoven Indonesia.
        </footer>
      </div>
    </div>
  )
}
