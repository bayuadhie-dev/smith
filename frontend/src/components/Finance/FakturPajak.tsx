import { useState } from 'react'
import axiosInstance from '../../utils/axiosConfig'
import { showError, showSuccess } from '../ui'

/** Nomor & tanggal faktur pajak. Boleh kosong saat faktur dibuat dan diisi
 *  belakangan dari halaman detail (nomor faktur penjualan baru terbit dari
 *  Coretax setelah fakturnya jadi). */

export interface IsianFakturPajak { tax_invoice_number: string; tax_invoice_date: string }
export const fakturPajakKosong = (): IsianFakturPajak => ({ tax_invoice_number: '', tax_invoice_date: '' })
export const kirimFakturPajak = (v: IsianFakturPajak) => ({
  tax_invoice_number: v.tax_invoice_number.trim() || null,
  tax_invoice_date: v.tax_invoice_number.trim() && v.tax_invoice_date ? v.tax_invoice_date : null,
})

const LABEL = 'mb-2 block text-sm font-medium text-gray-700 dark:text-gray-200'

export function IsianFakturPajakForm({ nilai, onChange }: { nilai: IsianFakturPajak; onChange: (v: IsianFakturPajak) => void }) {
  return (
    <>
      <div>
        <label htmlFor="nomor-faktur-pajak" className={LABEL}>No. Faktur Pajak</label>
        <input id="nomor-faktur-pajak" className="input-field" maxLength={100} value={nilai.tax_invoice_number}
          onChange={(e) => onChange({ ...nilai, tax_invoice_number: e.target.value })} placeholder="Boleh diisi belakangan" />
      </div>
      <div>
        <label htmlFor="tanggal-faktur-pajak" className={LABEL}>Tanggal Faktur Pajak</label>
        <input id="tanggal-faktur-pajak" type="date" className="input-field" value={nilai.tax_invoice_date} disabled={!nilai.tax_invoice_number.trim()}
          onChange={(e) => onChange({ ...nilai, tax_invoice_date: e.target.value })} />
      </div>
    </>
  )
}

/** Di halaman detail: tampil, dan bisa diisi/diubah tanpa membatalkan faktur. */
export function KotakFakturPajak({ invoiceId, nomor, tanggal, batal, bolehUbah = true }: {
  invoiceId: number; nomor: string | null; tanggal: string | null; batal?: boolean; bolehUbah?: boolean
}) {
  const [simpanan, setSimpanan] = useState({ nomor, tanggal })
  const [ubah, setUbah] = useState(false)
  const [isi, setIsi] = useState<IsianFakturPajak>({ tax_invoice_number: nomor || '', tax_invoice_date: tanggal || '' })
  const [sibuk, setSibuk] = useState(false)

  const simpan = async () => {
    setSibuk(true)
    try {
      const r = await axiosInstance.put(`/api/finance/invoices/${invoiceId}/faktur-pajak`, kirimFakturPajak(isi))
      setSimpanan({ nomor: r.data.tax_invoice_number, tanggal: r.data.tax_invoice_date })
      setUbah(false)
      showSuccess('Faktur pajak tersimpan')
    } catch (e: any) {
      showError(e.response?.data?.error || 'Faktur pajak gagal disimpan')
    } finally {
      setSibuk(false)
    }
  }

  if (ubah) {
    return (
      <div className="col-span-2 grid grid-cols-1 gap-3 rounded-lg border border-gray-200 p-3 sm:grid-cols-2 dark:border-gray-700">
        <IsianFakturPajakForm nilai={isi} onChange={setIsi} />
        <div className="flex justify-end gap-2 sm:col-span-2">
          <button type="button" className="btn-secondary" disabled={sibuk} onClick={() => setUbah(false)}>Batal</button>
          <button type="button" className="btn-primary disabled:opacity-50" disabled={sibuk} onClick={simpan}>{sibuk ? 'Menyimpan...' : 'Simpan'}</button>
        </div>
      </div>
    )
  }
  return (
    <div className="col-span-2">
      <div className="text-gray-500 dark:text-gray-400">Faktur Pajak</div>
      <div className="flex flex-wrap items-center gap-3 font-medium text-gray-900 dark:text-white">
        {simpanan.nomor
          ? <span>{simpanan.nomor}{simpanan.tanggal && <span className="font-normal text-gray-500 dark:text-gray-400"> · {new Date(`${simpanan.tanggal}T00:00:00`).toLocaleDateString('id-ID')}</span>}</span>
          : <span className="text-amber-700 dark:text-amber-300">Belum diisi</span>}
        {!batal && bolehUbah && (
          <button type="button" onClick={() => setUbah(true)} className="text-sm font-normal text-primary-700 hover:underline dark:text-primary-300">
            {simpanan.nomor ? 'Ubah' : 'Isi nomor'}
          </button>
        )}
      </div>
    </div>
  )
}
