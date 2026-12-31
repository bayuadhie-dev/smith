import { useState } from 'react'
import { Link } from 'react-router-dom'
import { KpiStrip, PageHeader } from '../../../components/ui/PageKit'
import { usePermissions } from '../../../contexts/PermissionContext'
import { useUrlFilter } from '../../../hooks/useUrlState'
import { ISI, Kosong, Kotak, TD, TH, angka, hariIni, tgl, useAmbil } from './kit'
import { LencanaSpk, STATUS_SPK, type SpkInduk } from './spkKit'

export default function DaftarSpk() {
  const [bulan, setBulan] = useUrlFilter<string>('bulan', hariIni().slice(0, 7))
  const [status, setStatus] = useUrlFilter<string>('status', '')
  const [cari, setCari] = useState('')
  const { data, memuat } = useAmbil<{ spk: SpkInduk[] }>('/spk', { bulan })
  const { hasPermission } = usePermissions()
  const semua = data?.spk || []
  const q = cari.trim().toLowerCase()
  const tampil = semua.filter((s) => (!status || s.status === status) && [s.nomor, s.product_name, s.product_code, ...s.asal].some((t) => t.toLowerCase().includes(q)))
  const aktif = semua.filter((s) => s.status === 'terbit' || s.status === 'berjalan')
  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="PRODUKSI · SPK" title="SPK" subtitle="Surat perintah kerja, satu barang per SPK dari rencana bulanan. Hasil produksi diisi di WO."
        actions={<>
          <Link className="btn-secondary" to="/app/production/rencana-bulanan">Rencana bulanan</Link>
          {hasPermission('work_orders.release') && <Link className="btn-primary" to="/app/production/spk/baru">Buat SPK</Link>}
        </>} />
      <KpiStrip items={[
        { label: 'Terbit', value: semua.filter((s) => s.status === 'terbit').length, hint: 'Belum ada hasil', onClick: () => setStatus('terbit') },
        { label: 'Berjalan', value: semua.filter((s) => s.status === 'berjalan').length, hint: 'Sudah ada hasil', onClick: () => setStatus('berjalan') },
        { label: 'Belum terbagi ke WO', value: aktif.filter((s) => s.sisa_wo > 0 || !s.jumlah_wo).length, hint: 'Masih ada sisa jumlah', tone: aktif.some((s) => s.sisa_wo > 0 || !s.jumlah_wo) ? 'warn' : null },
        { label: 'Selesai', value: semua.filter((s) => s.status === 'selesai').length, hint: 'Semua WO ditutup', onClick: () => setStatus('selesai') },
      ]} />
      <Kotak judul={`${tampil.length} SPK`} aksi={
        <div className="flex flex-wrap gap-2">
          <input type="search" aria-label="Cari SPK" className={`${ISI} !w-56`} placeholder="Cari nomor, barang, SO" value={cari} onChange={(e) => setCari(e.target.value)} />
          <input type="month" aria-label="Bulan" className={`${ISI} !w-40`} value={bulan} onChange={(e) => e.target.value && setBulan(e.target.value)} />
          <select aria-label="Status" className={`${ISI} !w-40`} value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Semua status</option>{Object.entries(STATUS_SPK).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</select>
        </div>}>
        <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH}>Nomor SPK</th><th className={TH}>Barang</th><th className={TH}>Asal</th><th className={TH}>Jadwal</th><th className={`${TH} text-right`}>Jumlah</th><th className={TH}>WO</th><th className={`${TH} text-right`}>Hasil</th><th className={TH}>Status</th></tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {memuat && !data && <Kosong kolom={8}>Memuat...</Kosong>}
            {data && !tampil.length && <Kosong kolom={8}>{semua.length ? 'Tidak ada SPK yang cocok' : 'Belum ada SPK di bulan ini. SPK dibuat dari rencana bulanan.'}</Kosong>}
            {tampil.map((s) => (
              <tr key={s.id} className="hover:bg-gray-50 dark:hover:bg-gray-700/40">
                <td className={`${TD} whitespace-nowrap`}><Link className="font-medium text-primary-700 hover:underline dark:text-primary-400" to={`/app/production/spk/${s.id}`}>{s.nomor}</Link><div className="text-xs text-gray-500">{s.mesin}</div></td>
                <td className={`${TD} min-w-[200px]`}>{s.product_name}{s.jenis !== 'produksi' && <div className="text-xs text-violet-700 dark:text-violet-300">{s.jenis_nama}</div>}</td>
                <td className={`${TD} whitespace-nowrap`}>{s.asal.join(', ') || '-'}</td>
                <td className={`${TD} whitespace-nowrap`}>{tgl(s.mulai)}{s.selesai && <> sampai {tgl(s.selesai)}</>}</td>
                <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{s.quantity ? `${angka(s.quantity)} ${s.uom}` : '-'}</td>
                <td className={`${TD} whitespace-nowrap`}>{s.jumlah_wo ? `${s.wo_tutup} dari ${s.jumlah_wo} ditutup` : <span className="text-amber-700 dark:text-amber-400">Belum ada</span>}{s.sisa_wo > 0 && s.jumlah_wo > 0 && s.status !== 'dibatalkan' && <div className="text-xs text-amber-700 dark:text-amber-400">{angka(s.sisa_wo)} belum terbagi</div>}</td>
                <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(s.hasil)}</td>
                <td className={TD}><LencanaSpk s={s.status} /></td>
              </tr>))}
          </tbody></table></div>
      </Kotak>
    </div>
  )
}
