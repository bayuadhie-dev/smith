import { useCallback, useEffect, useRef, useState } from 'react'
import toast from 'react-hot-toast'
import axiosInstance from '../utils/axiosConfig'

interface Barang {
  id: number
  name: string
  quantity: number
  uom: string
  unit_price: number
  subtotal: number
  tax_amount: number
  selected: boolean
}

interface Props {
  invoiceId: number
  invoiceNumber: string
  onClose: () => void
}

const rp = (n: number) => `Rp ${Number(n || 0).toLocaleString('id-ID', { maximumFractionDigits: 2 })}`

/** Pratinjau cetak Faktur Pembelian dengan pilihan barang.
 *
 *  Pratinjaunya memakai endpoint yang TIDAK menyimpan apa pun, jadi mencoba
 *  beberapa kombinasi barang tidak meninggalkan tumpukan dokumen setengah jadi.
 *  Dokumen baru tersimpan kalau memang ditekan "Simpan dokumen". */
export default function PurchaseInvoicePrintDialog({ invoiceId, invoiceNumber, onClose }: Props) {
  const [items, setItems] = useState<Barang[]>([])
  const [html, setHtml] = useState('')
  const [memuat, setMemuat] = useState(true)
  const [simpan, setSimpan] = useState(false)
  const [info, setInfo] = useState<{ partial: boolean; printed: number; total: number; invoiceTotal: number } | null>(null)
  const pertama = useRef(true)

  const muat = useCallback(async (pilihan?: number[]) => {
    setMemuat(true)
    try {
      const r = await axiosInstance.post(`/api/documents/purchase-invoice/${invoiceId}/preview`,
        pilihan ? { item_ids: pilihan } : {})
      setHtml(r.data.html)
      setInfo({ partial: r.data.partial, printed: r.data.printed_lines,
                total: r.data.total_lines, invoiceTotal: r.data.invoice_total })
      if (pertama.current) { setItems(r.data.items || []); pertama.current = false }
    } catch (err: any) {
      toast.error(err.response?.data?.error || 'Pratinjau gagal dimuat')
    } finally { setMemuat(false) }
  }, [invoiceId])

  useEffect(() => { muat() }, [muat])

  const terpilih = items.filter((i) => i.selected)

  const ubah = (id: number) => {
    const baru = items.map((i) => (i.id === id ? { ...i, selected: !i.selected } : i))
    setItems(baru)
    const ids = baru.filter((i) => i.selected).map((i) => i.id)
    if (!ids.length) { toast.error('Minimal satu barang harus dicentang'); return }
    muat(ids)
  }

  const semua = (nyala: boolean) => {
    if (!nyala) { toast.error('Minimal satu barang harus dicentang'); return }
    const baru = items.map((i) => ({ ...i, selected: true }))
    setItems(baru)
    muat(baru.map((i) => i.id))
  }

  const cetak = () => {
    const f = document.getElementById('pi-print-frame') as HTMLIFrameElement | null
    f?.contentWindow?.focus()
    f?.contentWindow?.print()
  }

  const simpanDokumen = async () => {
    setSimpan(true)
    try {
      const ids = terpilih.map((i) => i.id)
      const r = await axiosInstance.post(`/api/documents/generate-from-purchase-invoice/${invoiceId}`,
        ids.length === items.length ? {} : { item_ids: ids })
      toast.success(`Dokumen ${r.data.document_number} tersimpan`)
      onClose()
    } catch (err: any) {
      toast.error(err.response?.data?.error || 'Gagal menyimpan dokumen')
    } finally { setSimpan(false) }
  }

  const totalTerpilih = terpilih.reduce((a, i) => a + i.subtotal + i.tax_amount, 0)

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/50 p-4"
         onClick={onClose}>
      <div className="my-6 w-full max-w-6xl rounded-lg bg-white shadow-xl dark:bg-gray-800"
           onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between border-b border-gray-200 px-4 py-3 dark:border-gray-700">
          <div>
            <h3 className="font-semibold text-gray-900 dark:text-white">Cetak Faktur Pembelian {invoiceNumber}</h3>
            <p className="text-xs text-gray-500 dark:text-gray-400">
              Centang barang yang ikut dicetak — pratinjaunya langsung menyesuaikan.
            </p>
          </div>
          <button onClick={onClose} className="text-2xl leading-none text-gray-400 hover:text-gray-600 dark:hover:text-white">&times;</button>
        </div>

        <div className="grid gap-4 p-4 md:grid-cols-[320px_1fr]">
          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-gray-700 dark:text-gray-200">
                Barang dicetak: {terpilih.length} dari {items.length}
              </span>
              <button type="button" onClick={() => semua(true)}
                      className="text-blue-600 hover:underline dark:text-blue-400">Centang semua</button>
            </div>
            <ul className="max-h-[60vh] space-y-1 overflow-y-auto">
              {items.map((b) => (
                <li key={b.id}>
                  <label className="flex cursor-pointer items-start gap-2 rounded-md border border-gray-200 p-2 text-xs hover:bg-gray-50 dark:border-gray-700 dark:hover:bg-gray-700/50">
                    <input type="checkbox" checked={b.selected} className="mt-0.5"
                           onChange={() => ubah(b.id)} />
                    <span className="flex-1">
                      <span className="block font-medium text-gray-900 dark:text-white">{b.name}</span>
                      <span className="block text-gray-500 dark:text-gray-400">
                        {b.quantity.toLocaleString('id-ID')} {b.uom} × {rp(b.unit_price)}
                      </span>
                      <span className="block tabular-nums text-gray-700 dark:text-gray-300">
                        {rp(b.subtotal)}{b.tax_amount ? ` + PPN ${rp(b.tax_amount)}` : ''}
                      </span>
                    </span>
                  </label>
                </li>
              ))}
            </ul>
            <div className="rounded-md bg-gray-50 p-2 text-xs dark:bg-gray-900">
              <div className="flex justify-between">
                <span className="text-gray-500 dark:text-gray-400">Nilai yang dicetak</span>
                <span className="font-medium tabular-nums text-gray-900 dark:text-white">{rp(totalTerpilih)}</span>
              </div>
              {info?.partial && (
                <div className="mt-1 flex justify-between text-amber-700 dark:text-amber-300">
                  <span>Nilai faktur seluruhnya</span>
                  <span className="tabular-nums">{rp(info.invoiceTotal)}</span>
                </div>
              )}
            </div>
            {info?.partial && (
              <p className="rounded-md bg-amber-50 p-2 text-[11px] text-amber-800 dark:bg-amber-900/20 dark:text-amber-200">
                Cetakan sebagian ({info.printed} dari {info.total} baris). Dokumennya diberi tanda
                dan mencantumkan nilai faktur seluruhnya, supaya tidak terbaca sebagai faktur utuh.
              </p>
            )}
          </div>

          <div className="relative rounded-md border border-gray-200 dark:border-gray-700">
            {memuat && (
              <div className="absolute inset-0 z-10 flex items-center justify-center bg-white/70 text-sm text-gray-500 dark:bg-gray-800/70">
                Memuat pratinjau…
              </div>
            )}
            <iframe id="pi-print-frame" title="Pratinjau faktur pembelian" srcDoc={html}
                    className="w-full rounded-md" style={{ height: '70vh', border: 'none' }} />
          </div>
        </div>

        <div className="flex flex-wrap justify-end gap-2 border-t border-gray-200 px-4 py-3 dark:border-gray-700">
          <button onClick={onClose} className="btn-secondary">Tutup</button>
          <button onClick={simpanDokumen} disabled={simpan || !terpilih.length}
                  className="btn-secondary disabled:opacity-50">
            {simpan ? 'Menyimpan…' : 'Simpan dokumen'}
          </button>
          <button onClick={cetak} disabled={memuat || !terpilih.length}
                  className="btn-primary disabled:opacity-50">Cetak</button>
        </div>
      </div>
    </div>
  )
}
