import { useState } from 'react'
import axiosInstance from '../../../utils/axiosConfig'
import { PageHeader } from '../../../components/ui/PageKit'
import { showError, showSuccess } from '../../../components/ui'
import { DialogAlasan, Kosong, Kotak, TD, TH, angka, pesan, tgl, useAmbil } from './kit'

interface B { inventory_id: number; batch_number: string; nomor_spk: string; product_name: string; quantity: number; uom: string; expiry_date: string | null; alasan_tolak: string | null }

export default function ReleaseBatch() {
  const { data, memuat, muat } = useAmbil<{ batch: B[] }>('/release')
  const [pilih, setPilih] = useState<{ b: B; status: 'released' | 'reject' } | null>(null)
  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="QUALITY · RELEASE BATCH" title="Release barang jadi" subtitle="Satu batch dilepas sekaligus, setelah batch ditutup dan semua transfernya dikonfirmasi gudang." />
      <Kotak judul="Batch karantina di Gudang Barang Jadi">
        <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH}>Batch</th><th className={TH}>Produk</th><th className={TH}>ED</th><th className={`${TH} text-right`}>Jumlah</th><th className={TH}>Keputusan</th></tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {memuat && !data && <Kosong kolom={5}>Memuat...</Kosong>}
            {data?.batch.length === 0 && <Kosong kolom={5}>Tidak ada batch yang menunggu keputusan QC</Kosong>}
            {data?.batch.map((b) => (
              <tr key={b.inventory_id} className="align-top"><td className={`${TD} whitespace-nowrap font-medium`}>{b.batch_number}<div className="text-xs font-normal text-gray-500">{b.nomor_spk}</div></td><td className={TD}>{b.product_name}</td><td className={TD}>{tgl(b.expiry_date)}</td><td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(b.quantity)} {b.uom}</td>
                <td className={TD}><div className="flex gap-2"><button type="button" className="btn-primary disabled:opacity-50" disabled={!!b.alasan_tolak} onClick={() => setPilih({ b, status: 'released' })}>Release</button><button type="button" className="btn-secondary" onClick={() => setPilih({ b, status: 'reject' })}>Tolak</button></div>
                  {b.alasan_tolak && <p className="mt-1 max-w-md text-xs text-amber-700 dark:text-amber-400">{b.alasan_tolak}</p>}</td></tr>
            ))}
          </tbody></table></div>
      </Kotak>
      {pilih && <DialogAlasan judul={`${pilih.status === 'released' ? 'Release' : 'Tolak'} batch ${pilih.b.batch_number}`} tombol={pilih.status === 'released' ? 'Release batch' : 'Tolak batch'} onTutup={() => setPilih(null)}
        keterangan={pilih.status === 'released' ? `${angka(pilih.b.quantity)} ${pilih.b.uom} menjadi siap dikirim. Tulis dasar keputusannya, misalnya nomor hasil uji.` : 'Batch tidak bisa dikirim. Tulis alasannya.'}
        onKirim={async (reason) => { try { await axiosInstance.put(`/api/qc-batch-status/batches/${pilih.b.inventory_id}/status`, { new_status: pilih.status, reason }); showSuccess(pilih.status === 'released' ? 'Batch direlease' : 'Batch ditolak'); setPilih(null); muat() } catch (e) { showError(pesan(e, 'Keputusan gagal disimpan')) } }} />}
    </div>
  )
}
