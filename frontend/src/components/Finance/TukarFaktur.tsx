import { useState } from 'react'
import axiosInstance from '../../utils/axiosConfig'
import { showError, showSuccess } from '../ui'

/** Tukar faktur di faktur penjualan: tanggal dokumen diterima pelanggan dan BPB
 *  pelanggan. Hanya isian, tanpa jurnal (keputusan 2026-12-24). */

export interface DataTukarFaktur {
  customer_received_date: string | null; bpb_number: string | null; bpb_date: string | null; due_date_received: string | null
}
const tgl = (s: string) => new Date(`${s}T00:00:00`).toLocaleDateString('id-ID')
const LABEL = 'mb-2 block text-sm font-medium text-gray-700 dark:text-gray-200'

export function KotakTukarFaktur({ invoiceId, awal, batal }: { invoiceId: number; awal: DataTukarFaktur; batal?: boolean }) {
  const [simpanan, setSimpanan] = useState<DataTukarFaktur>(awal)
  const [ubah, setUbah] = useState(false)
  const [isi, setIsi] = useState({ terima: '', nomor: '', tanggal: '' })
  const [sibuk, setSibuk] = useState(false)

  const buka = () => {
    setIsi({ terima: simpanan.customer_received_date || '', nomor: simpanan.bpb_number || '', tanggal: simpanan.bpb_date || '' })
    setUbah(true)
  }
  const simpan = async () => {
    setSibuk(true)
    const nomor = isi.nomor.trim()
    try {
      const r = await axiosInstance.put(`/api/finance/invoices/${invoiceId}/tukar-faktur`, {
        customer_received_date: isi.terima || null, bpb_number: nomor || null, bpb_date: nomor && isi.tanggal ? isi.tanggal : null,
      })
      setSimpanan(r.data)
      setUbah(false)
      showSuccess('Tukar faktur tersimpan')
    } catch (e: any) {
      showError(e.response?.data?.error || 'Tukar faktur gagal disimpan')
    } finally {
      setSibuk(false)
    }
  }

  if (ubah) {
    return (
      <div className="col-span-2 grid grid-cols-1 gap-3 rounded-lg border border-gray-200 p-3 sm:grid-cols-3 dark:border-gray-700">
        <div>
          <label htmlFor="tanggal-tukar-faktur" className={LABEL}>Tanggal Tukar Faktur</label>
          <input id="tanggal-tukar-faktur" type="date" className="input-field" value={isi.terima} onChange={(e) => setIsi({ ...isi, terima: e.target.value })} />
        </div>
        <div>
          <label htmlFor="nomor-bpb" className={LABEL}>No. BPB Pelanggan</label>
          <input id="nomor-bpb" className="input-field" maxLength={100} value={isi.nomor} placeholder="Boleh dikosongkan" onChange={(e) => setIsi({ ...isi, nomor: e.target.value })} />
        </div>
        <div>
          <label htmlFor="tanggal-bpb" className={LABEL}>Tanggal BPB</label>
          <input id="tanggal-bpb" type="date" className="input-field" value={isi.tanggal} disabled={!isi.nomor.trim()} onChange={(e) => setIsi({ ...isi, tanggal: e.target.value })} />
        </div>
        <p className="text-xs text-gray-500 sm:col-span-3 dark:text-gray-400">Tanggal tukar faktur = tanggal pelanggan menerima dokumen tagihannya.</p>
        <div className="flex justify-end gap-2 sm:col-span-3">
          <button type="button" className="btn-secondary" disabled={sibuk} onClick={() => setUbah(false)}>Batal</button>
          <button type="button" className="btn-primary disabled:opacity-50" disabled={sibuk} onClick={simpan}>{sibuk ? 'Menyimpan...' : 'Simpan'}</button>
        </div>
      </div>
    )
  }
  const { customer_received_date: terima, bpb_number: nomor, bpb_date: tglBpb, due_date_received: jatuhTempo } = simpanan
  return (
    <>
      <div>
        <div className="text-gray-500 dark:text-gray-400">Tukar Faktur</div>
        <div className="flex flex-wrap items-center gap-3 font-medium text-gray-900 dark:text-white">
          {terima ? <span>{tgl(terima)}</span> : <span className="text-amber-700 dark:text-amber-300">Belum</span>}
          {!batal && <button type="button" onClick={buka} className="text-sm font-normal text-primary-700 hover:underline dark:text-primary-300">{terima || nomor ? 'Ubah' : 'Isi tukar faktur'}</button>}
        </div>
        {jatuhTempo && <div className="text-xs text-gray-500 dark:text-gray-400">Jatuh tempo dari tanggal ini: {tgl(jatuhTempo)}</div>}
      </div>
      <div>
        <div className="text-gray-500 dark:text-gray-400">BPB Pelanggan</div>
        <div className="font-medium text-gray-900 dark:text-white">{nomor || '-'}{nomor && tglBpb && <span className="font-normal text-gray-500 dark:text-gray-400"> · {tgl(tglBpb)}</span>}</div>
      </div>
    </>
  )
}
