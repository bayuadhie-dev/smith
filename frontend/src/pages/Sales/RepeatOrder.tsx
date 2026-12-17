import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { PlusIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import LoadingSpinner from '../../components/Common/LoadingSpinner'
import SearchableSelect from '../../components/SearchableSelect'
import AccessibleModal from '../../components/ui/AccessibleModal'
import { PageHeader } from '../../components/ui/PageKit'
import { showError, showSuccess } from '../../components/ui'
import { usePermissions } from '../../contexts/PermissionContext'
import { tambahHari } from '../../utils/syaratBayar'

/** Pelanggan lama yang waktunya ditanya order lagi. Jaraknya diatur Sales per
 *  pelanggan karena memang beda-beda; aturannya di utils/repeat_order.py. */

interface Baris {
  customer_id: number; kode: string; pelanggan: string; kontak: string | null; telepon: string | null
  order_terakhir: string | null; nomor_so: string | null; order_terakhir_manual: string | null
  tiap_hari: number | null; saran_hari: number | null; jatuh_tempo: string | null; telat_hari: number | null
  sebab: 'janji' | 'jarak' | null; catatan_terakhir: string | null; dihubungi: string | null
}
interface Data { hari_ini: string; pengingat: Baris[]; belum_diatur: Baris[] }

const tgl = (s: string | null) => (s ? new Date(`${s}T00:00:00`).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' }) : '-')
const kapan = (telat: number) => (telat > 0 ? `lewat ${telat} hari` : telat === 0 ? 'hari ini' : `${-telat} hari lagi`)
const LABEL = 'mb-1 block text-sm font-medium text-gray-700 dark:text-gray-200'

export default function RepeatOrder() {
  const { hasPermission, isSuperAdmin } = usePermissions()
  const bolehUbah = isSuperAdmin || hasPermission('customers.edit')
  const [data, setData] = useState<Data | null>(null)
  const [gagal, setGagal] = useState(false)
  const [atur, setAtur] = useState<Partial<Baris> | null>(null)
  const [hubungi, setHubungi] = useState<Baris | null>(null)

  const muat = useCallback(() => axiosInstance.get('/api/sales/repeat-order')
    .then((r) => { setData(r.data); setGagal(false) }).catch(() => setGagal(true)), [])
  useEffect(() => { muat() }, [muat])

  if (gagal && !data) return <div className="p-6"><div className="card p-8 text-center text-sm text-red-600 dark:text-red-400">Pengingat gagal dimuat. Muat ulang halaman ini.</div></div>
  if (!data) return <LoadingSpinner />

  const waktunya = data.pengingat.filter((b) => (b.telat_hari ?? -1) >= 0)
  const nanti = data.pengingat.filter((b) => (b.telat_hari ?? -1) < 0)

  const tabel = (isi: Baris[], aksiUtama: boolean) => (
    <div className="card overflow-x-auto">
      <table className="min-w-full divide-y divide-gray-200 text-sm dark:divide-gray-700">
        <thead className="bg-gray-50 text-left text-xs uppercase text-gray-500 dark:bg-gray-900 dark:text-gray-400">
          <tr><th className="px-4 py-3">Pelanggan</th><th className="px-4 py-3">Order terakhir</th><th className="px-4 py-3">Ingatkan</th><th className="px-4 py-3">Terakhir dihubungi</th>{bolehUbah && <th className="px-4 py-3">Aksi</th>}</tr>
        </thead>
        <tbody className="divide-y divide-gray-200 align-top dark:divide-gray-700">
          {isi.map((b) => (
            <tr key={b.customer_id}>
              <td className="px-4 py-3">
                <Link to={`/app/sales/customers/${b.customer_id}`} className="font-medium text-primary-700 hover:underline dark:text-primary-300">{b.pelanggan}</Link>
                {(b.kontak || b.telepon) && <span className="block text-xs text-gray-500 dark:text-gray-400">{[b.kontak, b.telepon].filter(Boolean).join(' · ')}</span>}
              </td>
              <td className="whitespace-nowrap px-4 py-3">{tgl(b.order_terakhir)}{b.nomor_so && <span className="block text-xs text-gray-500 dark:text-gray-400">{b.nomor_so}</span>}</td>
              <td className="whitespace-nowrap px-4 py-3">
                {b.jatuh_tempo ? (
                  <>
                    <span className={(b.telat_hari ?? -1) > 0 ? 'font-medium text-red-600 dark:text-red-400' : 'font-medium'}>{tgl(b.jatuh_tempo)}</span>
                    <span className="block text-xs text-gray-500 dark:text-gray-400">{kapan(b.telat_hari!)}{b.sebab === 'janji' ? ', janji terakhir' : `, tiap ${b.tiap_hari} hari`}</span>
                  </>
                ) : <span className="text-gray-500 dark:text-gray-400">Belum diatur{b.saran_hari ? `, biasanya tiap ${b.saran_hari} hari` : ''}</span>}
              </td>
              <td className="px-4 py-3">{b.dihubungi ? <>{tgl(b.dihubungi)}<span className="block max-w-xs text-xs text-gray-500 dark:text-gray-400">{b.catatan_terakhir}</span></> : '-'}</td>
              {bolehUbah && (
                <td className="whitespace-nowrap px-4 py-3">
                  <div className="flex items-center gap-3">
                    {aksiUtama && <button type="button" onClick={() => setHubungi(b)} className="btn-primary px-3 py-1.5 text-xs">Sudah dihubungi</button>}
                    <button type="button" onClick={() => setAtur(b)} className="text-primary-700 hover:underline dark:text-primary-300">Atur</button>
                  </div>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )

  return (
    <div className="space-y-8 p-6">
      <PageHeader eyebrow="PENJUALAN · PELANGGAN" title="Pengingat Repeat Order"
        subtitle="Pelanggan yang waktunya ditanya order lagi. Begitu SO barunya dibuat, hitungannya mulai ulang sendiri."
        actions={bolehUbah && <button type="button" className="btn-primary" onClick={() => setAtur({})}><PlusIcon className="mr-1.5 h-5 w-5" /> Tambah pelanggan</button>} />

      <section className="space-y-3">
        <h2 className="text-lg font-semibold text-gray-900 dark:text-white">Waktunya dihubungi ({waktunya.length})</h2>
        {waktunya.length ? tabel(waktunya, true) : <p className="card p-6 text-sm text-gray-500 dark:text-gray-400">{data.pengingat.length ? 'Tidak ada yang perlu dihubungi hari ini.' : 'Belum ada pelanggan yang diingatkan. Tekan Tambah pelanggan untuk mulai.'}</p>}
      </section>
      {nanti.length > 0 && <section className="space-y-3"><h2 className="text-lg font-semibold text-gray-900 dark:text-white">Berikutnya ({nanti.length})</h2>{tabel(nanti, true)}</section>}
      {data.belum_diatur.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-lg font-semibold text-gray-900 dark:text-white">Pernah order, belum diatur ({data.belum_diatur.length})</h2>
          {tabel(data.belum_diatur, false)}
        </section>
      )}

      {atur && <FormAtur awal={atur} hariIni={data.hari_ini} onTutup={() => setAtur(null)} onSimpan={muat} />}
      {hubungi && <FormHubungi baris={hubungi} hariIni={data.hari_ini} onTutup={() => setHubungi(null)} onSimpan={muat} />}
    </div>
  )
}

function FormAtur({ awal, hariIni, onTutup, onSimpan }: { awal: Partial<Baris>; hariIni: string; onTutup: () => void; onSimpan: () => void }) {
  const [pelanggan, setPelanggan] = useState<{ id: number; name: string }[]>([])
  const [id, setId] = useState<number | null>(awal.customer_id ?? null)
  const [hari, setHari] = useState(String(awal.tiap_hari ?? awal.saran_hari ?? 30))
  const [terakhir, setTerakhir] = useState(awal.order_terakhir_manual ?? '')
  const [sibuk, setSibuk] = useState(false)

  useEffect(() => {
    if (awal.customer_id) return
    axiosInstance.get('/api/sales/customers?per_page=1000')
      .then((r) => setPelanggan((r.data.customers || []).map((c: any) => ({ id: c.id, name: `${c.company_name} (${c.code})` }))))
      .catch(() => showError('Daftar pelanggan gagal dimuat'))
  }, [awal.customer_id])

  const simpan = async (jarak: string | null) => {
    if (!id) { showError('Pilih pelanggannya dulu'); return }
    setSibuk(true)
    try {
      await axiosInstance.put(`/api/sales/customers/${id}/repeat-order`, { every_days: jarak, ...(jarak !== null && { last_order_date: terakhir || null }) })
      showSuccess(jarak === null ? 'Pengingat dihentikan' : 'Pengingat tersimpan')
      onSimpan()
      onTutup()
    } catch (e: any) {
      showError(e.response?.data?.error || 'Pengingat gagal disimpan')
    } finally {
      setSibuk(false)
    }
  }

  return (
    <AccessibleModal isOpen onClose={onTutup} title={awal.pelanggan ? `Atur pengingat: ${awal.pelanggan}` : 'Tambah pelanggan'}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); simpan(hari) }}>
        {!awal.customer_id && (
          <div><span className={LABEL}>Pelanggan *</span><SearchableSelect options={pelanggan} value={id} onChange={(v) => setId(v ? Number(v) : null)} placeholder="Pilih pelanggan" className="w-full" /></div>
        )}
        <div>
          <label htmlFor="jarak" className={LABEL}>Ingatkan berapa hari setelah order terakhir *</label>
          <input id="jarak" type="number" min={1} max={730} required value={hari} onChange={(e) => setHari(e.target.value)} className="input w-32" />
          {awal.saran_hari && <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">Dari riwayat SO, pelanggan ini biasanya order tiap {awal.saran_hari} hari.</p>}
        </div>
        <div>
          <label htmlFor="terakhir" className={LABEL}>Order terakhir sebelum pakai ERP</label>
          <input id="terakhir" type="date" max={hariIni} value={terakhir} onChange={(e) => setTerakhir(e.target.value)} className="input w-48" />
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">Wajib kalau belum ada SO-nya di ERP. Kalau ada SO yang lebih baru, SO itu yang dipakai.</p>
        </div>
        <div className="flex flex-wrap justify-between gap-3 pt-2">
          {awal.jatuh_tempo ? <button type="button" disabled={sibuk} onClick={() => simpan(null)} className="text-sm text-red-600 hover:underline dark:text-red-400">Berhenti ingatkan</button> : <span />}
          <button type="submit" disabled={sibuk} className="btn-primary disabled:opacity-50">{sibuk ? 'Menyimpan...' : 'Simpan'}</button>
        </div>
      </form>
    </AccessibleModal>
  )
}

function FormHubungi({ baris, hariIni, onTutup, onSimpan }: { baris: Baris; hariIni: string; onTutup: () => void; onSimpan: () => void }) {
  const [catatan, setCatatan] = useState('')
  const [lagi, setLagi] = useState(tambahHari(hariIni, 7))
  const [sibuk, setSibuk] = useState(false)

  const simpan = async (e: React.FormEvent) => {
    e.preventDefault()
    setSibuk(true)
    try {
      await axiosInstance.post(`/api/sales/customers/${baris.customer_id}/repeat-order/kontak`, { catatan, ingatkan_lagi: lagi })
      showSuccess('Tercatat')
      onSimpan()
      onTutup()
    } catch (err: any) {
      showError(err.response?.data?.error || 'Catatan gagal disimpan')
    } finally {
      setSibuk(false)
    }
  }

  return (
    <AccessibleModal isOpen onClose={onTutup} title={`Sudah dihubungi: ${baris.pelanggan}`}>
      <form className="space-y-4" onSubmit={simpan}>
        <div>
          <label htmlFor="hasil" className={LABEL}>Hasilnya *</label>
          <textarea id="hasil" rows={3} required value={catatan} onChange={(e) => setCatatan(e.target.value)} className="input" placeholder="Stok masih ada, tanya lagi minggu depan" />
        </div>
        <div>
          <label htmlFor="lagi" className={LABEL}>Ingatkan lagi tanggal *</label>
          <input id="lagi" type="date" required min={tambahHari(hariIni, 1)} value={lagi} onChange={(e) => setLagi(e.target.value)} className="input w-48" />
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">Kalau jadi order, cukup buat SO-nya. Pengingat ini batal sendiri.</p>
        </div>
        <div className="flex justify-end pt-2"><button type="submit" disabled={sibuk} className="btn-primary disabled:opacity-50">{sibuk ? 'Menyimpan...' : 'Simpan'}</button></div>
      </form>
    </AccessibleModal>
  )
}
