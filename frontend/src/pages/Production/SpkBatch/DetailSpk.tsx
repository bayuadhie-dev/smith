import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import axiosInstance from '../../../utils/axiosConfig'
import { PageHeader } from '../../../components/ui/PageKit'
import NumberInput from '../../../components/ui/NumberInput'
import { AccessibleModal, confirmDialog, showError, showSuccess } from '../../../components/ui'
import { Skeleton } from '../../../components/ui/Skeleton'
import { usePermissions } from '../../../contexts/PermissionContext'
import { cetakPerintah } from './cetakPerintah'
import { namaBulan } from './RencanaBulanan'
import { LencanaSpk, PilihBom, TabelBahan, type SpkIndukDetail } from './spkKit'
import { API, Baris, ISI, Isi, Kosong, Kotak, Lencana, TD, TH, angka, n, pesan, tgl, useAmbil } from './kit'

function DialogUbah({ d, onTutup, onSelesai }: { d: SpkIndukDetail; onTutup: () => void; onSelesai: () => void }) {
  const [f, setF] = useState({ quantity: d.quantity as number | string, bom_id: d.bom_id, mulai: d.mulai || '', selesai: d.selesai || '', catatan: d.catatan || '' })
  const [simpan, setSimpan] = useState(false)
  return (
    <AccessibleModal isOpen onClose={onTutup} size="lg" title={`Ubah ${d.nomor}`} footer={
      <div className="flex justify-end gap-2"><button type="button" className="btn-secondary" onClick={onTutup}>Kembali</button>
        <button type="button" className="btn-primary disabled:opacity-50" disabled={simpan || !f.mulai} onClick={async () => {
          setSimpan(true)
          try { await axiosInstance.put(`${API}/spk/${d.id}`, { ...f, quantity: n(f.quantity), selesai: f.selesai || null }); showSuccess('SPK tersimpan'); onSelesai() } catch (e) { showError(pesan(e, 'SPK gagal disimpan')); setSimpan(false) }
        }}>Simpan</button></div>}>
      <div className="grid gap-4 sm:grid-cols-2">
        {d.jenis === 'produksi' && <Isi label={`Jumlah (${d.uom})`}><NumberInput aria-label="Jumlah" className={ISI} min={0} decimals={2} value={f.quantity} onChange={(e) => setF({ ...f, quantity: e.target.value })} /></Isi>}
        <PilihBom productId={d.product_id} value={f.bom_id} disabled={d.jumlah_wo > 0} onChange={(v) => setF({ ...f, bom_id: v })} />
        <Isi label="Rencana mulai"><input type="date" className={ISI} value={f.mulai} onChange={(e) => setF({ ...f, mulai: e.target.value })} /></Isi>
        <Isi label="Target selesai"><input type="date" className={ISI} min={f.mulai} value={f.selesai} onChange={(e) => setF({ ...f, selesai: e.target.value })} /></Isi>
        <Isi label="Catatan" className="sm:col-span-2"><textarea rows={2} className={ISI} value={f.catatan} onChange={(e) => setF({ ...f, catatan: e.target.value })} /></Isi>
      </div>
    </AccessibleModal>
  )
}

export default function DetailSpk() {
  const { id } = useParams()
  const { data: d, muat } = useAmbil<SpkIndukDetail>(`/spk/${id}`)
  const { hasPermission } = usePermissions()
  const [ubah, setUbah] = useState(false)
  if (!d) return <div className="space-y-4 p-6"><Skeleton className="h-10 w-72" /><Skeleton className="h-72 w-full" /></div>
  const hidup = d.status === 'terbit' || d.status === 'berjalan'
  const ppic = hidup && hasPermission('work_orders.release')
  const bisaSelesai = ppic && d.jumlah_wo > 0 && d.wo_tutup === d.jumlah_wo
  const jalankan = async (tanya: string, tombol: string, url: string, selesai: string) => {
    if (!(await confirmDialog(tanya, { confirmText: tombol, cancelText: 'Kembali' }))) return
    try { await axiosInstance.post(API + url); showSuccess(selesai); muat() } catch (e) { showError(pesan(e, 'Tindakan gagal')) }
  }
  const tautan = 'font-medium text-primary-700 hover:underline dark:text-primary-400'
  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="PRODUKSI · SPK" title={d.nomor} subtitle={d.product_name} actions={<>
        <LencanaSpk s={d.status} />
        <Link className="btn-secondary" to="/app/production/spk">Daftar SPK</Link>
        <button type="button" className="btn-secondary" onClick={() => cetakPerintah(d)}>Cetak SPK</button>
        {ppic && <button type="button" className="btn-secondary" onClick={() => setUbah(true)}>Ubah</button>}
        {ppic && !d.jumlah_wo && <button type="button" className="btn-secondary !text-red-600" onClick={() => jalankan(`Batalkan ${d.nomor}? Jumlahnya kembali ke rencana bulanan, nomornya tidak dipakai lagi.`, 'Batalkan SPK', `/spk/${d.id}/batalkan`, 'SPK dibatalkan')}>Batalkan</button>}
        {bisaSelesai && <button type="button" className="btn-secondary" onClick={() => jalankan(`Selesaikan ${d.nomor} walau baru ${angka(d.dibagi)} dari ${angka(d.quantity)} ${d.uom} yang dikerjakan? Sisanya kembali ke rencana bulanan.`, 'Selesaikan SPK', `/spk/${d.id}/selesai`, 'SPK diselesaikan')}>Selesaikan SPK</button>}
        {ppic && (d.sisa_wo > 0 || (d.jenis !== 'produksi' && !d.jumlah_wo)) && <Link className="btn-primary" to={`/app/production/spk/${d.id}/wo`}>Buat WO</Link>}
      </>} />
      <div className="grid gap-4 lg:grid-cols-3">
        <Kotak judul="Perintah kerja"><div className="p-4">
          <Baris label="Jumlah">{d.quantity ? `${angka(d.quantity)} ${d.uom}` : d.jenis_nama}</Baris>
          <Baris label="Jadwal">{tgl(d.mulai)}{d.selesai && ` sampai ${tgl(d.selesai)}`}</Baris>
          <Baris label="BOM">{d.bom}</Baris><Baris label="Bagian">{d.bagian}</Baris><Baris label="Mesin utama">{d.mesin || '-'}</Baris>
          {d.rencana_bulan && <Baris label="Rencana"><Link className={tautan} to={`/app/production/rencana-bulanan?bulan=${d.rencana_bulan}`}>{namaBulan(d.rencana_bulan)}</Link></Baris>}
          <Baris label="Asal">{d.asal.join(', ') || '-'}</Baris>
          {d.catatan && <p className="mt-2 text-sm text-gray-600 dark:text-gray-300">{d.catatan}</p>}
        </div></Kotak>
        <div className="lg:col-span-2"><Kotak judul={`${d.jumlah_wo} WO`} aksi={<span className="text-xs text-gray-500 dark:text-gray-400">Hasil {angka(d.hasil)} dari {angka(d.quantity)} {d.uom}{d.sisa_wo > 0 && hidup ? `, ${angka(d.sisa_wo)} belum terbagi ke WO` : ''}</span>}>
          <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
            <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH}>Nomor WO</th><th className={TH}>Nomor batch</th><th className={TH}>Mesin</th><th className={TH}>Rencana</th><th className={`${TH} text-right`}>Hasil / target</th><th className={TH}>Status</th></tr></thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {!d.wo.length && <Kosong kolom={6}>Belum ada WO. Satu WO untuk satu batch.</Kosong>}
              {d.wo.map((w) => (
                <tr key={w.id}><td className={`${TD} whitespace-nowrap`}><Link className={tautan} to={`/app/production/wo/${w.id}/hasil`}>{w.nomor_spk}</Link></td>
                  <td className={`${TD} whitespace-nowrap`}>{w.batch_number || <span className="text-gray-400">Belum diisi</span>}</td><td className={TD}>{w.mesin || '-'}</td><td className={`${TD} whitespace-nowrap`}>{tgl(w.tanggal)}</td>
                  <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{angka(w.fg)} / {angka(w.target)}</td><td className={TD}><Lencana s={w.status} /></td></tr>))}
            </tbody></table></div>
        </Kotak></div>
      </div>
      {d.jenis === 'produksi' && <TabelBahan judul="Kebutuhan bahan menurut BOM" bahan={d.bahan} />}
      {ubah && <DialogUbah d={d} onTutup={() => setUbah(false)} onSelesai={() => { setUbah(false); muat() }} />}
    </div>
  )
}
