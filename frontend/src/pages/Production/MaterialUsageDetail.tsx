import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import axiosInstance from '../../utils/axiosConfig'
import { PageHeader, Panel } from '../../components/ui/PageKit'
import { confirmDialog, showError, showSuccess } from '../../components/ui'
import { DetailSkeleton } from '../../components/ui/Skeleton'
import { USAGE_STATUS } from './MaterialUsageList'

const n = (v: number) => (v || 0).toLocaleString('id-ID', { maximumFractionDigits: 4 })
const rupiah = (v: number) => `Rp ${(v || 0).toLocaleString('id-ID', { maximumFractionDigits: 0 })}`
const tgl = (d: string) => d ? new Date(d).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' }) : '-'

export default function MaterialUsageDetail() {
  const { id } = useParams()
  const [u, setU] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const [formBatal, setFormBatal] = useState(false)
  const [alasan, setAlasan] = useState('')

  const load = async () => {
    try { setU((await axiosInstance.get(`/api/material-usages/${id}`)).data) }
    catch { showError('Pemakaian gagal dimuat') }
  }
  useEffect(() => { load() }, [id]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!u) return <div className="p-6"><DetailSkeleton /></div>
  const st = USAGE_STATUS[u.status] || { label: u.status, cls: '' }
  const th = 'px-3 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400'

  const batalkan = async () => {
    if (!alasan.trim()) return showError('Tulis alasan pembatalannya')
    if (!(await confirmDialog('Batalkan pemakaian ini? Bahannya kembali ke area produksi dan jurnalnya dibalik.'))) return
    setBusy(true)
    try {
      await axiosInstance.post(`/api/material-usages/${id}/cancel`, { reason: alasan.trim() })
      showSuccess('Pemakaian dibatalkan, bahannya kembali ke area produksi')
      setFormBatal(false); setAlasan(''); await load()
    } catch (e: any) { showError(e?.response?.data?.error || 'Pembatalan gagal') }
    finally { setBusy(false) }
  }

  return (
    <div className="space-y-4 p-6">
      <PageHeader
        eyebrow="PRODUKSI · PEMAKAIAN BAHAN"
        title={u.usage_number}
        subtitle={`${tgl(u.usage_date)} · dipakai dari ${u.from_label || '-'}`
          + (u.wo_number ? ` · SPK ${u.wo_number}` : '')
          + (u.tujuan === 'development' ? ' · Development (beban R&D)' : '')}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${st.cls}`}>{st.label}</span>
            {u.status === 'posted' && (
              <button disabled={busy} onClick={() => setFormBatal((v) => !v)}
                className="rounded-md border border-rose-300 px-3 py-1.5 text-sm text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-800 dark:text-rose-300">
                Batalkan pemakaian
              </button>
            )}
          </div>
        } />

      {formBatal && (
        <div className="rounded-md border border-rose-200 bg-rose-50 p-3 dark:border-rose-900 dark:bg-rose-900/20">
          <p className="mb-2 text-xs text-rose-800 dark:text-rose-200">
            Bahan sebanyak {n(u.items?.reduce((s: number, i: any) => s + i.quantity, 0))} kembali ke{' '}
            {u.from_label}, jurnalnya dibalik, dan biaya bahan pada SPK-nya dikurangi lagi.
            Alasannya ikut tercatat di dokumen ini.
          </p>
          <div className="flex flex-wrap items-end gap-2">
            <input className="flex-1 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-white"
              placeholder="Alasan pembatalan (wajib)" value={alasan} onChange={(e) => setAlasan(e.target.value)} />
            <button disabled={busy || !alasan.trim()} onClick={batalkan}
              className="rounded-md bg-rose-700 px-4 py-2 text-sm font-medium text-white hover:bg-rose-800 disabled:opacity-50">Batalkan</button>
          </div>
        </div>
      )}

      <Panel title="Bahan yang dipakai">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 text-sm dark:divide-gray-700">
            <thead><tr>
              <th className={th}>Barang</th><th className={th}>Batch</th>
              <th className={`${th} text-right`}>Jumlah</th>
              <th className={`${th} text-right`}>Harga satuan</th>
              <th className={`${th} text-right`}>Nilai</th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {(u.items || []).map((i: any) => (
                <tr key={i.id}>
                  <td className="px-3 py-2 text-gray-800 dark:text-gray-200">{i.item_code ? `${i.item_code} - ` : ''}{i.item_name}</td>
                  <td className="px-3 py-2 text-gray-600 dark:text-gray-300">{i.batch_number || '-'}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{n(i.quantity)} {i.uom}</td>
                  <td className="px-3 py-2 text-right tabular-nums text-gray-600 dark:text-gray-300">{rupiah(i.unit_cost)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{rupiah(i.total_cost)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot className="bg-gray-50 dark:bg-gray-900"><tr>
              <td colSpan={4} className="px-3 py-2 text-right text-xs font-medium text-gray-500 dark:text-gray-400">Nilai bahan terpakai</td>
              <td className="px-3 py-2 text-right font-semibold tabular-nums">{rupiah(u.total_cost)}</td>
            </tr></tfoot>
          </table>
        </div>
      </Panel>

      <Panel title="Akuntansi">
        <dl className="grid gap-3 text-sm md:grid-cols-3">
          <div><dt className="text-xs text-gray-500 dark:text-gray-400">Jurnal</dt>
            <dd className="text-gray-900 dark:text-white">{u.journal_number || (u.status === 'cancelled' ? 'dibalik' : 'belum ada')}</dd></div>
          <div><dt className="text-xs text-gray-500 dark:text-gray-400">Dicatat oleh</dt>
            <dd className="text-gray-900 dark:text-white">{u.created_by_name || '-'}</dd></div>
          <div><dt className="text-xs text-gray-500 dark:text-gray-400">Perlakuan</dt>
            <dd className="text-gray-900 dark:text-white">Barang Dalam Proses bertambah, Persediaan berkurang</dd></div>
        </dl>
        {u.status === 'cancelled' && u.cancel_reason && (
          <p className="mt-3 text-xs text-rose-700 dark:text-rose-300">Dibatalkan — alasan: {u.cancel_reason}</p>
        )}
      </Panel>

      {u.notes && <p className="text-sm text-gray-600 dark:text-gray-300">Catatan: {u.notes}</p>}
      <Link to="/app/production/material-usages" className="text-sm text-emerald-700 hover:underline dark:text-emerald-300">Kembali ke daftar</Link>
    </div>
  )
}
