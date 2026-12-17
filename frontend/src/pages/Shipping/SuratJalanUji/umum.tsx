import { useState } from 'react'
import axiosInstance from '../../../utils/axiosConfig'
import { showError } from '../../../components/ui'

export const STATUS: Record<string, { label: string; badge: string }> = {
  draft: { label: 'Draft di Sales', badge: 'badge-warning' },
  di_gudang: { label: 'Menunggu dicek gudang', badge: 'badge-info' },
  keluar: { label: 'Barang keluar', badge: 'badge-success' },
  batal: { label: 'Batal', badge: 'badge-danger' },
}

export const angka = (n: number | null | undefined, d = 0) =>
  n == null ? '' : Number(n).toLocaleString('id-ID', { maximumFractionDigits: d })

export const tgl = (s: string) => new Date(`${s}T00:00:00`).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' })

export function SpandukUjiCoba() {
  return (
    <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-100">
      <b>Uji coba surat jalan.</b> Datanya asli dan tersimpan, tapi <b>stok tidak dipotong</b> dan SO tidak ditandai terkirim. Surat jalan resmi tetap lewat menu Surat Jalan yang biasa sampai alur ini disetujui.
    </div>
  )
}

/** Pratinjau cetakan dengan tombol Cetak (printer dot matrix atau biasa). */
export function TombolCetak({ id, jenis, label }: { id: number; jenis: 'surat-jalan' | 'packing-list'; label: string }) {
  const [html, setHtml] = useState<string | null>(null)
  const [sibuk, setSibuk] = useState(false)
  const buka = async () => {
    setSibuk(true)
    try {
      const r = await axiosInstance.get(`/api/surat-jalan/${id}/cetak/${jenis}`)
      setHtml(r.data.html)
    } catch (e: any) {
      showError(e.response?.data?.error || 'Cetakan gagal dibuat')
    } finally {
      setSibuk(false)
    }
  }
  const bingkai = `cetak-${jenis}-${id}`
  return (
    <>
      <button type="button" className="btn-secondary disabled:opacity-50" disabled={sibuk} onClick={buka}>{sibuk ? 'Menyiapkan...' : label}</button>
      {html && (
        <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/50 p-4" onClick={() => setHtml(null)}>
          <div role="dialog" aria-modal="true" aria-label={label} className="my-8 w-full max-w-4xl rounded-lg bg-white shadow-xl dark:bg-gray-800" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between border-b border-gray-200 px-4 py-3 dark:border-gray-700">
              <h3 className="font-semibold text-gray-900 dark:text-white">{label}</h3>
              <div className="flex items-center gap-3">
                <button type="button" className="btn-primary" onClick={() => { const f = document.getElementById(bingkai) as HTMLIFrameElement | null; f?.contentWindow?.focus(); f?.contentWindow?.print() }}>Cetak</button>
                <button type="button" aria-label="Tutup" className="text-2xl leading-none text-gray-400 hover:text-gray-600" onClick={() => setHtml(null)}>&times;</button>
              </div>
            </div>
            <iframe id={bingkai} title={label} srcDoc={html} className="w-full" style={{ height: '75vh', border: 'none' }} />
          </div>
        </div>
      )}
    </>
  )
}
