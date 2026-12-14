import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import axiosInstance from '../../utils/axiosConfig'
import DocumentGenerateButton from '../../components/DocumentGenerateButton'
import { PageHeader, Panel } from '../../components/ui/PageKit'
import { confirmDialog, showError, showSuccess } from '../../components/ui'
import { TRANSFER_STATUS } from './transferStatus'

import { DetailSkeleton } from '../../components/ui/Skeleton'
export default function StockTransferDetail() {
  const { id } = useParams()
  const [t, setT] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const [notes, setNotes] = useState('')
  const [alasanKembali, setAlasanKembali] = useState('')
  const [formKembali, setFormKembali] = useState(false)

  const load = async () => {
    try {
      const r = await axiosInstance.get(`/api/stock-transfers/${id}`)
      setT(r.data)
    } catch { showError('Pemindahan gagal dimuat') }
  }
  useEffect(() => { load() }, [id]) // eslint-disable-line react-hooks/exhaustive-deps

  const act = async (path: string, body: any, ok: string) => {
    setBusy(true)
    try { const r = await axiosInstance.post(`/api/stock-transfers/${id}/${path}`, body); showSuccess(r.data.message || ok); await load() }
    catch (e: any) { showError(e?.response?.data?.error || 'Proses gagal') }
    finally { setBusy(false) }
  }

  if (!t) return <div className="p-6"><DetailSkeleton /></div>
  const st = TRANSFER_STATUS[t.status] || { label: t.status, cls: '' }
  const canReceive = t.status === 'shipped' || t.status === 'partial'
  const th = 'px-3 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400'
  const n = (v: number) => v.toLocaleString('id-ID', { maximumFractionDigits: 4 })
  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow="GUDANG · PEMINDAHAN" title={t.transfer_number} subtitle={`${t.from_label} ke ${t.to_label}`
          + (t.received_locations?.length && !t.received_locations.includes(t.to_label)
            ? ` (diterima di ${t.received_locations.join(', ')})` : '')
          + (t.transfer_date ? ` · ${new Date(t.transfer_date).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' })}` : '')
          + (t.source_number ? ` · dari ${t.source_number}` : '')}
        actions={
          <div className="flex items-center gap-2 flex-wrap">
            <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${st.cls}`}>{st.label}</span>
            {canReceive && (
              <button disabled={busy} onClick={() => setFormKembali((v) => !v)}
                className="rounded-md border border-rose-300 px-3 py-1.5 text-sm text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-800 dark:text-rose-300">
                Kembalikan ke asal
              </button>
            )}
            <DocumentGenerateButton transactionType="stock_transfer" transactionId={t.id}
                                    transactionNumber={t.transfer_number} label="Cetak" />
            {t.status === 'draft' && <>
              <Link to={`/app/warehouse/transfers/${t.id}/edit`}
                    className="rounded-md border border-gray-300 px-3 py-1.5 text-sm dark:border-gray-600 dark:text-gray-200">Ubah</Link>
              <button disabled={busy} onClick={async () => { if (await confirmDialog('Kirim barang? Stok langsung keluar dari gudang asal dan menunggu diterima di tujuan.')) act('ship', {}, 'Dikirim') }} className="rounded-md bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-800 disabled:opacity-50">Kirim barang</button>
              <button disabled={busy} onClick={async () => { if (await confirmDialog('Batalkan draft pemindahan ini?')) act('cancel', {}, 'Dibatalkan') }} className="rounded-md border border-gray-300 px-3 py-1.5 text-sm dark:border-gray-600 dark:text-gray-200">Batalkan</button>
            </>}
          </div>
        } />
      <Panel title="Barang">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 text-sm dark:divide-gray-700">
            <thead><tr><th className={th}>Barang</th><th className={th}>Batch</th><th className={th}>Status</th><th className={`${th} text-right`}>Dipindahkan</th><th className={`${th} text-right`}>Diterima</th><th className={`${th} text-right`}>Sisa</th></tr></thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {t.lines.map((l: any) => (
                <tr key={l.id}>
                  <td className="px-3 py-2 text-gray-800 dark:text-gray-200">{l.item_code ? `${l.item_code} - ` : ''}{l.item_name}</td>
                  <td className="px-3 py-2 text-gray-600 dark:text-gray-300">{l.batch_number || '-'}</td>
                  <td className="px-3 py-2 text-xs">
                    {l.stock_status && l.stock_status !== 'available'
                      ? <span className="rounded-full bg-amber-50 px-2 py-0.5 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300"
                              title="Status ini ikut pindah ke gudang tujuan">{l.stock_status}</span>
                      : <span className="text-gray-400">tersedia</span>}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {l.entered_uom && l.entered_qty != null ? (<>
                      {n(l.entered_qty)} {l.entered_uom}
                      <span className="block text-[11px] text-gray-500 dark:text-gray-400">= {n(l.quantity)} {l.uom}</span>
                    </>) : <>{n(l.quantity)} {l.uom}</>}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">{n(l.received_quantity)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{n(l.outstanding)}</td>
                  
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {canReceive && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 dark:border-emerald-900 dark:bg-emerald-900/20">
            <p className="text-xs text-emerald-900 dark:text-emerald-100">
              Penerimaannya dicatat di dokumen Terima Barang tersendiri, bernomor {t.transfer_number}-{(t.receipts?.length || 0) + 1}.
            </p>
            <Link to={`/app/warehouse/transfers/receive/new?kirim=${t.id}`}
              className="rounded-md bg-emerald-700 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-800">Terima barang</Link>
          </div>
        )}
        {formKembali && canReceive && (
          <div className="mt-3 rounded-md border border-rose-200 bg-rose-50 p-3 dark:border-rose-900 dark:bg-rose-900/20">
            <p className="mb-2 text-xs text-rose-800 dark:text-rose-200">
              Sisa {n(t.outstanding || 0)} yang belum diterima dikembalikan ke {t.from_label}.
              Pakai ini kalau barangnya tidak sampai, salah kirim, atau ditolak gudang tujuan —
              selama belum dikembalikan, barangnya tidak ada di gudang mana pun.
            </p>
            <div className="flex flex-wrap items-end gap-2">
              <input className="flex-1 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white"
                placeholder="Alasan pengembalian (wajib)" value={alasanKembali}
                onChange={(e) => setAlasanKembali(e.target.value)} />
              <button disabled={busy || !alasanKembali.trim()}
                onClick={async () => {
                  if (!(await confirmDialog('Kembalikan sisa barang ke gudang asal?'))) return
                  await act('return', { reason: alasanKembali.trim() }, 'Dikembalikan')
                  setFormKembali(false); setAlasanKembali('')
                }}
                className="rounded-md bg-rose-700 px-4 py-2 text-sm font-medium text-white hover:bg-rose-800 disabled:opacity-50">
                Kembalikan
              </button>
            </div>
          </div>
        )}
        {t.return_reason && (
          <p className="mt-3 text-xs text-rose-700 dark:text-rose-300">
            Dikembalikan ke gudang asal — alasan: {t.return_reason}
          </p>
        )}
      </Panel>
      {t.receipts.length > 0 && (
        <Panel title="Riwayat penerimaan">
          <ul className="divide-y divide-gray-100 text-sm dark:divide-gray-700">
            {t.receipts.map((r: any) => (
              <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span className="font-medium text-gray-900 dark:text-white">{r.receipt_number}</span>
                <span className="text-gray-600 dark:text-gray-300">{new Date(r.received_at).toLocaleString('id-ID')} · ke {r.to_label}</span>
                <span className="tabular-nums text-gray-700 dark:text-gray-200">{n(r.lines.reduce((s: number, x: any) => s + x.quantity, 0))}</span>
              </li>
            ))}
          </ul>
        </Panel>
      )}
      {t.notes && <p className="text-sm text-gray-600 dark:text-gray-300">Catatan: {t.notes}</p>}
      <Link to="/app/warehouse/transfers" className="text-sm text-emerald-700 hover:underline dark:text-emerald-300">Kembali ke daftar</Link>
    </div>
  )
}
