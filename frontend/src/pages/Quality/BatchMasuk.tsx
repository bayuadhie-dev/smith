import { useState } from 'react'
import { Link } from 'react-router-dom'
import axiosInstance from '../../utils/axiosConfig'
import { PageHeader } from '../../components/ui/PageKit'
import { showError, showSuccess } from '../../components/ui'
import { usePermissions } from '../../contexts/PermissionContext'
import { useUrlFilter } from '../../hooks/useUrlState'
import { ISI, Kosong, Kotak, TD, TH, angka, pesan, tgl, useAmbil } from '../Production/SpkBatch/kit'

interface Baris {
  id: number; grn_id: number; grn_number: string; tanggal: string; hari: number; pemasok: string | null; kode: string; nama: string
  quantity: number; uom: string; gudang: string | null; batch_pemasok: string | null; expiry_date: string | null
  batch_internal: string | null; oleh: string | null; pada: string | null
}
const API = '/api/qc-batch-status/barang-masuk'

export default function BatchMasuk() {
  const [status, setStatus] = useUrlFilter<string>('status', 'menunggu')
  const { data, memuat, muat } = useAmbil<{ baris: Baris[]; menunggu: number }>(API, { status })
  const boleh = usePermissions().hasPermission('quality.edit')
  const [isi, setIsi] = useState<Record<number, string>>({})
  const [cari, setCari] = useState('')
  const [simpan, setSimpan] = useState(false)
  const terisi = status === 'terisi'
  const q = cari.trim().toLowerCase()
  const tampil = (data?.baris || []).filter((b) => [b.nama, b.kode, b.grn_number, b.pemasok, b.batch_pemasok, b.batch_internal].some((t) => t?.toLowerCase().includes(q)))
  const siap = (data?.baris || []).filter((b) => isi[b.id]?.trim() && isi[b.id].trim() !== b.batch_internal)
  const kolom = terisi ? 9 : 8

  const kirim = async () => {
    setSimpan(true)
    try {
      await axiosInstance.put(API, { items: siap.map((b) => ({ id: b.id, batch_number: isi[b.id].trim() })) })
      showSuccess(terisi ? 'Nomor batch diperbaiki' : `${siap.length} barang sudah bisa dipakai`)
      setIsi({})
      muat()
    } catch (e) { showError(pesan(e, 'Nomor batch gagal disimpan')) } finally { setSimpan(false) }
  }
  const tab = (nilai: string, label: string) => (
    <button type="button" aria-pressed={status === nilai} onClick={() => { setIsi({}); setStatus(nilai) }}
      className={`rounded-md px-3 py-1.5 text-sm font-medium ${status === nilai ? 'bg-gray-900 text-white dark:bg-gray-100 dark:text-gray-900' : 'text-gray-600 hover:bg-gray-100 dark:text-gray-300 dark:hover:bg-gray-700'}`}>{label}</button>)

  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="QUALITY · BARANG MASUK" title="Batch barang masuk" subtitle="Barang yang diterima terkunci sampai nomor batch internalnya diisi di sini."
        actions={boleh && <button type="button" className="btn-primary disabled:opacity-50" disabled={!siap.length || simpan} onClick={kirim}>{simpan ? 'Menyimpan...' : `Simpan ${siap.length} nomor`}</button>} />
      <Kotak judul={<div className="flex gap-1">{tab('menunggu', `Menunggu (${data?.menunggu ?? 0})`)}{tab('terisi', 'Sudah diisi')}</div>}
        aksi={<input type="search" aria-label="Cari barang masuk" className={`${ISI} !w-72`} placeholder="Cari barang, penerimaan, pemasok, batch" value={cari} onChange={(e) => setCari(e.target.value)} />}>
        <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH}>Penerimaan</th><th className={TH}>Barang</th><th className={TH}>Pemasok</th><th className={`${TH} text-right`}>Jumlah</th><th className={TH}>Gudang</th><th className={TH}>Batch pemasok</th><th className={TH}>Kedaluwarsa</th><th className={TH}>Batch internal</th>{terisi && <th className={TH}>Diisi oleh</th>}</tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {memuat && !data && <Kosong kolom={kolom}>Memuat...</Kosong>}
            {data && !tampil.length && <Kosong kolom={kolom}>{data.baris.length ? 'Tidak ada yang cocok' : terisi ? 'Belum ada nomor batch yang diisi' : 'Semua barang masuk sudah punya nomor batch internal'}</Kosong>}
            {tampil.map((b) => (
              <tr key={b.id} className="align-top">
                <td className={`${TD} whitespace-nowrap`}><Link className="font-medium text-primary-700 hover:underline dark:text-primary-400" to={`/app/purchasing/grn/${b.grn_id}`}>{b.grn_number}</Link>
                  <div className={`text-xs ${!terisi && b.hari > 2 ? 'text-red-600 dark:text-red-400' : 'text-gray-500'}`}>{tgl(b.tanggal)}{!terisi && b.hari > 0 && `, ${b.hari} hari lalu`}</div></td>
                <td className={`${TD} min-w-[220px]`}>{b.nama}<div className="text-xs text-gray-500">{b.kode}</div></td>
                <td className={TD}>{b.pemasok || '-'}</td>
                <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(b.quantity)} {b.uom}</td>
                <td className={TD}>{b.gudang || '-'}</td>
                <td className={TD}>{b.batch_pemasok || <span className="text-gray-400">Tidak ada</span>}</td>
                <td className={`${TD} whitespace-nowrap`}>{tgl(b.expiry_date)}</td>
                <td className={`${TD} min-w-[200px]`}>
                  {boleh ? <input aria-label={`Batch internal ${b.nama}`} className={ISI} maxLength={100} placeholder="Isi nomor batch" value={isi[b.id] ?? b.batch_internal ?? ''} onChange={(e) => setIsi((l) => ({ ...l, [b.id]: e.target.value }))} /> : b.batch_internal || '-'}
                  {boleh && !terisi && b.batch_pemasok && !isi[b.id] && <button type="button" className="mt-1 text-xs text-primary-700 hover:underline dark:text-primary-400" onClick={() => setIsi((l) => ({ ...l, [b.id]: b.batch_pemasok! }))}>Samakan dengan batch pemasok</button>}
                </td>
                {terisi && <td className={`${TD} whitespace-nowrap`}>{b.oleh || '-'}<div className="text-xs text-gray-500">{tgl(b.pada)}</div></td>}
              </tr>))}
          </tbody></table></div>
        {terisi && <p className="border-t border-gray-100 px-4 py-3 text-xs text-gray-500 dark:border-gray-700 dark:text-gray-400">Nomor bisa diperbaiki selama barangnya belum dipakai atau dipindahkan. Ditampilkan 200 terakhir.</p>}
      </Kotak>
    </div>
  )
}
