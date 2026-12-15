import { Fragment, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import axiosInstance from '../../utils/axiosConfig'
import LoadingSpinner from '../../components/Common/LoadingSpinner'
import { uang } from '../../utils/uangMuka'

/** Isi di balik kartu Kas & bank, Piutang, dan Utang di Beranda Pemilik.
 *  Totalnya dihitung server dari daftar yang sama, jadi selalu cocok dengan kartunya. */

const API = '/api/beranda-pemilik/rincian'
export type JenisRincian = 'kas-bank' | 'piutang' | 'utang'

interface Akun { id: number; kode: string; nama: string; mata_uang: string; saldo: number; masuk_bulan_ini: number; keluar_bulan_ini: number; terakhir: string | null; jumlah_mutasi: number }
interface Mutasi { id: number; tanggal: string; nomor: string; keterangan: string; masuk: number; keluar: number }
interface Faktur { id: number; nomor: string; tanggal: string | null; jatuh_tempo: string | null; telat_hari: number; mata_uang: string; sisa_asli: number; total: number; dibayar: number; sisa: number; uang_muka: boolean; ditahan: boolean; tautan: string }
interface Pihak { pihak: string; sisa: number; telat: number; faktur: Faktur[] }
interface Tagihan { total: number; telat: number; jumlah: number; umur: { label: string; jumlah: number; sisa: number }[]; pihak: Pihak[] }

const tgl = (s: string | null) => s ? new Date(`${s}T00:00:00`).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' }) : '-'
const TH = 'px-3 py-2 text-xs font-medium uppercase text-gray-500 dark:text-gray-400'
const KEPALA = 'bg-gray-50 dark:bg-gray-900'
const TOMBOL = 'text-left font-medium text-primary-700 hover:underline dark:text-primary-300'

export default function RincianUang({ jenis }: { jenis: JenisRincian }) {
  const [data, setData] = useState<any>(null)
  const [gagal, setGagal] = useState(false)

  useEffect(() => {
    let batal = false
    setData(null)
    setGagal(false)
    axiosInstance.get(`${API}/${jenis}`)
      .then((r) => { if (!batal) setData(r.data) })
      .catch(() => { if (!batal) setGagal(true) })
    return () => { batal = true }
  }, [jenis])

  if (gagal) return <section className="fn-card p-5 text-sm text-red-600 dark:text-red-400">Rincian gagal dimuat. Tekan kartunya lagi.</section>
  if (!data) return <LoadingSpinner />
  // Data lama masih terpasang sesaat waktu berpindah kartu.
  if (jenis === 'kas-bank') return data.akun ? <KasBank akun={data.akun} total={data.total} /> : null
  return data.pihak ? <DaftarTagihan data={data} jenis={jenis} /> : null
}

function KasBank({ akun, total }: { akun: Akun[]; total: number }) {
  const [buka, setBuka] = useState<number | null>(null)
  const [mutasi, setMutasi] = useState<Record<number, Mutasi[] | 'gagal'>>({})

  const tekan = (id: number) => {
    if (buka === id) { setBuka(null); return }
    setBuka(id)
    if (!mutasi[id] || mutasi[id] === 'gagal') {
      axiosInstance.get(`${API}/kas-bank/${id}`)
        .then((r) => setMutasi((m) => ({ ...m, [id]: r.data.mutasi })))
        .catch(() => setMutasi((m) => ({ ...m, [id]: 'gagal' })))
    }
  }

  return (
    <section className="fn-card p-4 sm:p-5">
      <h2 className="text-sm font-semibold text-gray-900 dark:text-white">Rincian kas & bank</h2>
      <p className="mb-3 text-xs text-gray-500 dark:text-gray-400">Saldo menurut buku besar, dalam Rupiah. Tekan nama akun untuk melihat 50 mutasi terakhirnya.</p>
      <div className="overflow-x-auto">
        <table className="min-w-full text-sm">
          <thead className={KEPALA}><tr>
            <th className={`${TH} text-left`}>Akun</th><th className={`${TH} text-right`}>Masuk bulan ini</th>
            <th className={`${TH} text-right`}>Keluar bulan ini</th><th className={`${TH} text-left`}>Mutasi terakhir</th><th className={`${TH} text-right`}>Saldo</th>
          </tr></thead>
          <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
            {akun.map((a) => (
              <Fragment key={a.id}>
                <tr>
                  <td className="px-3 py-2">
                    <button type="button" className={TOMBOL} aria-expanded={buka === a.id} onClick={() => tekan(a.id)}>{a.nama}</button>
                    <span className="block text-xs text-gray-400">{a.kode}{a.mata_uang !== 'IDR' && ` · rekening ${a.mata_uang}`}</span>
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">{uang(a.masuk_bulan_ini)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{uang(a.keluar_bulan_ini)}</td>
                  <td className="whitespace-nowrap px-3 py-2">{a.jumlah_mutasi ? tgl(a.terakhir) : 'Belum ada'}</td>
                  <td className={`whitespace-nowrap px-3 py-2 text-right font-medium tabular-nums ${a.saldo < 0 ? 'text-red-600 dark:text-red-400' : ''}`}>{uang(a.saldo)}</td>
                </tr>
                {buka === a.id && (
                  <tr><td colSpan={5} className="bg-gray-50 px-3 py-3 dark:bg-gray-900/50">
                    {mutasi[a.id] === 'gagal' ? <p className="text-sm text-red-600 dark:text-red-400">Mutasi gagal dimuat.</p>
                      : !mutasi[a.id] ? <p className="text-sm text-gray-500">Memuat...</p>
                      : (mutasi[a.id] as Mutasi[]).length === 0 ? <p className="text-sm text-gray-500 dark:text-gray-400">Belum ada mutasi di akun ini.</p>
                      : (
                        <table className="min-w-full text-xs">
                          <thead><tr><th className={`${TH} text-left`}>Tanggal</th><th className={`${TH} text-left`}>Nomor</th><th className={`${TH} text-left`}>Keterangan</th><th className={`${TH} text-right`}>Masuk</th><th className={`${TH} text-right`}>Keluar</th></tr></thead>
                          <tbody>{(mutasi[a.id] as Mutasi[]).map((m) => (
                            <tr key={m.id}>
                              <td className="whitespace-nowrap px-3 py-1">{tgl(m.tanggal)}</td><td className="whitespace-nowrap px-3 py-1">{m.nomor}</td>
                              <td className="px-3 py-1">{m.keterangan}</td>
                              <td className="whitespace-nowrap px-3 py-1 text-right tabular-nums">{m.masuk ? uang(m.masuk) : ''}</td>
                              <td className="whitespace-nowrap px-3 py-1 text-right tabular-nums">{m.keluar ? uang(m.keluar) : ''}</td>
                            </tr>))}</tbody>
                        </table>
                      )}
                  </td></tr>
                )}
              </Fragment>
            ))}
          </tbody>
          <tfoot><tr className="border-t-2 border-gray-300 font-semibold dark:border-gray-600">
            <td className="px-3 py-2" colSpan={4}>Total</td><td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{uang(total)}</td>
          </tr></tfoot>
        </table>
      </div>
    </section>
  )
}

function DaftarTagihan({ data, jenis }: { data: Tagihan; jenis: 'piutang' | 'utang' }) {
  const [tutup, setTutup] = useState<Record<string, boolean>>({})
  const pihak = jenis === 'utang' ? 'pemasok' : 'pelanggan'
  return (
    <section className="fn-card space-y-4 p-4 sm:p-5">
      <div>
        <h2 className="text-sm font-semibold text-gray-900 dark:text-white">{jenis === 'utang' ? 'Rincian utang' : 'Rincian piutang'}</h2>
        <p className="text-xs text-gray-500 dark:text-gray-400">
          {data.jumlah === 0 ? `Tidak ada faktur ${pihak} yang belum lunas.`
            : `${data.jumlah} faktur dari ${data.pihak.length} ${pihak}. Sudah lewat jatuh tempo: ${uang(data.telat)}.`}
        </p>
      </div>
      {data.jumlah > 0 && (<>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-3 lg:grid-cols-5">
          {data.umur.map((u, i) => (
            <div key={u.label}>
              <dt className="text-xs text-gray-500 dark:text-gray-400">{u.label}</dt>
              <dd className={`font-medium tabular-nums ${i > 0 && u.sisa > 0 ? 'text-red-600 dark:text-red-400' : 'text-gray-900 dark:text-white'}`}>{uang(u.sisa)}</dd>
              <dd className="text-xs text-gray-400">{u.jumlah} faktur</dd>
            </div>
          ))}
        </dl>
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className={KEPALA}><tr>
              <th className={`${TH} text-left`}>Faktur</th><th className={`${TH} text-left`}>Tanggal</th><th className={`${TH} text-left`}>Jatuh tempo</th>
              <th className={`${TH} text-right`}>Nilai</th><th className={`${TH} text-right`}>Dibayar</th><th className={`${TH} text-right`}>Sisa</th>
            </tr></thead>
            <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
              {data.pihak.map((p) => (
                <Fragment key={p.pihak}>
                  <tr className="bg-gray-50/60 dark:bg-gray-900/40">
                    <td colSpan={5} className="px-3 py-2">
                      <button type="button" className={TOMBOL} aria-expanded={!tutup[p.pihak]} onClick={() => setTutup((t) => ({ ...t, [p.pihak]: !t[p.pihak] }))}>{p.pihak}</button>
                      <span className="ml-2 text-xs text-gray-500 dark:text-gray-400">{p.faktur.length} faktur{p.telat > 0 && `, telat ${uang(p.telat)}`}</span>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-right font-semibold tabular-nums">{uang(p.sisa)}</td>
                  </tr>
                  {!tutup[p.pihak] && p.faktur.map((f) => (
                    <tr key={f.id}>
                      <td className="px-3 py-2 pl-6">
                        <Link to={f.tautan} className="text-primary-700 hover:underline dark:text-primary-300">{f.nomor}</Link>
                        {f.uang_muka && <span className="ml-2 text-xs text-gray-500">Uang muka (DP)</span>}
                        {f.ditahan && <span className="ml-2 text-xs text-amber-700 dark:text-amber-300">Ditahan</span>}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2">{tgl(f.tanggal)}</td>
                      <td className="whitespace-nowrap px-3 py-2">{tgl(f.jatuh_tempo)}
                        {f.telat_hari > 0 && <span className="block text-xs text-red-600 dark:text-red-400">telat {f.telat_hari} hari</span>}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{uang(f.total)}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{uang(f.dibayar)}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{uang(f.sisa)}
                        {f.mata_uang !== 'IDR' && <span className="block text-xs text-gray-400">{uang(f.sisa_asli, f.mata_uang)}</span>}</td>
                    </tr>
                  ))}
                </Fragment>
              ))}
            </tbody>
            <tfoot><tr className="border-t-2 border-gray-300 font-semibold dark:border-gray-600">
              <td colSpan={5} className="px-3 py-2">Total</td><td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{uang(data.total)}</td>
            </tr></tfoot>
          </table>
        </div>
      </>)}
    </section>
  )
}
