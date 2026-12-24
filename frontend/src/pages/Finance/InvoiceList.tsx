import { uang } from '../../utils/uangMuka'
import React, { useState } from 'react'
import { Link } from 'react-router-dom';
import toast from 'react-hot-toast';
import axiosInstance from '../../utils/axiosConfig';
import { confirmDialog } from '../../components/ui/ConfirmDialog';
import { useLanguage } from '../../contexts/LanguageContext';
import { usePermissions } from '../../contexts/PermissionContext';
import { useGetInvoicesQuery } from '../../services/api'
import { useUrlState } from '../../hooks/useUrlState'
import { useBreadcrumbTrail } from '../../components/ui/BreadcrumbTrail'
import { useListTools, type ListColumn } from '../../hooks/useListTools'
import { ListToolbar, SortTh } from '../../components/ui/ListTools'
import { format } from 'date-fns/format'
import {
  LinkIcon
,
  PlusIcon
} from '@heroicons/react/24/outline';
import { TableSkeleton } from '../../components/ui/Skeleton'
const formatDateSafe = (value: string | null | undefined) => {
  if (!value) return '-'
  const d = new Date(value)
  return isNaN(d.getTime()) ? '-' : format(d, 'dd MMM yyyy')
}

const TYPE_LABEL: Record<string, string> = { sales: 'Penjualan', purchase: 'Pembelian' }
const STATUS_LABEL_X: Record<string, string> = { draft: 'Draft', sent: 'Terkirim', partial: 'Dibayar sebagian', paid: 'Lunas', overdue: 'Jatuh tempo', cancelled: 'Batal' }
const COLUMNS: ListColumn<any>[] = [
  { key: 'invoice_number', label: 'No. Faktur', value: (i) => i.invoice_number },
  { key: 'invoice_type', label: 'Jenis', value: (i) => i.invoice_type, exportValue: (i) => TYPE_LABEL[i.invoice_type] || i.invoice_type },
  { key: 'party', label: 'Pelanggan / Pemasok', value: (i) => i.customer_name || i.supplier_name },
  { key: 'invoice_date', label: 'Tanggal', value: (i) => i.invoice_date, type: 'date' },
  { key: 'due_date', label: 'Jatuh Tempo', value: (i) => i.due_date, type: 'date' },
  { key: 'total_amount', label: 'Total', value: (i) => i.total_amount, type: 'number' },
  { key: 'paid_amount', label: 'Dibayar', value: (i) => i.paid_amount, type: 'number' },
  { key: 'balance_due', label: 'Sisa', value: (i) => i.balance_due, type: 'number' },
  { key: 'status', label: 'Status', value: (i) => i.status, exportValue: (i) => STATUS_LABEL_X[i.status] || i.status },
]

export default function InvoiceList() {
    const { t } = useLanguage();
  const { hasPermission, isSuperAdmin } = usePermissions();
  const canCancel = (inv: any) => isSuperAdmin || hasPermission('finance.create') || (inv.invoice_type === 'sales' && hasPermission('invoices.create'));
  const canDelete = isSuperAdmin || hasPermission('finance.delete');
  const [sedangProses, setSedangProses] = useState<number | null>(null);

  /** Batalkan faktur: jurnalnya DIBALIK, fakturnya tetap tercatat sebagai
   *  dibatalkan. Ini cara yang benar untuk faktur yang jurnalnya sudah masuk
   *  buku besar - menghapusnya akan meninggalkan Piutang/Hutang menggantung
   *  di GL tanpa fakturnya. */
  const batalkanFaktur = async (inv: any, refetch: () => void) => {
    const alasan = window.prompt(`Alasan pembatalan faktur ${inv.invoice_number}:`);
    if (alasan === null) return;
    if (!alasan.trim()) { toast.error('Alasan pembatalan wajib diisi'); return; }
    setSedangProses(inv.id);
    try {
      const { data } = await axiosInstance.post(`/api/finance/invoices/${inv.id}/void`, { reason: alasan.trim() });
      toast.success(data?.message || `Faktur ${inv.invoice_number} dibatalkan`);
      refetch();
    } catch (e: any) {
      toast.error(e?.response?.data?.error || 'Gagal membatalkan faktur');
    } finally { setSedangProses(null); }
  };

  /** Hapus hanya untuk faktur draf yang jurnalnya belum pernah masuk buku
   *  besar. Server menolak sisanya dan menyuruh memakai Batalkan. */
  const hapusFaktur = async (inv: any, refetch: () => void) => {
    const ok = await confirmDialog(
      `Hapus faktur ${inv.invoice_number} secara permanen? Faktur draf ini belum masuk buku besar, dan setelah dihapus tidak bisa dikembalikan.`,
      { title: 'Hapus faktur', confirmText: 'Hapus' });
    if (!ok) return;
    setSedangProses(inv.id);
    try {
      await axiosInstance.delete(`/api/finance/invoices/${inv.id}`);
      toast.success(`Faktur ${inv.invoice_number} dihapus`);
      refetch();
    } catch (e: any) {
      toast.error(e?.response?.data?.error || 'Gagal menghapus faktur');
    } finally { setSedangProses(null); }
  };

const [scope] = useUrlState<'all' | 'sales' | 'purchase'>('scope', 'all', ['all', 'sales', 'purchase'])
  const [filterType, setType] = useUrlState<'all' | 'sales' | 'purchase'>('type', 'all', ['all', 'sales', 'purchase'])
  const type = scope !== 'all' ? scope : filterType
  const { data, isLoading, refetch } = useGetInvoicesQuery(type === 'all' ? { per_page: 1000 } : { type, per_page: 1000 })
  const title = type === 'sales' ? 'Faktur Penjualan' : type === 'purchase' ? 'Faktur Pembelian' : 'Faktur Penjualan & Pembelian'
  useBreadcrumbTrail([])
  const tools = useListTools<any>(data?.invoices, COLUMNS, { filename: type === 'sales' ? 'Faktur_Penjualan' : type === 'purchase' ? 'Faktur_Pembelian' : 'Faktur', initialSort: { key: 'invoice_date', dir: 'desc' } })
  const STATUS_LABEL: Record<string, string> = { draft: 'Draft', sent: 'Terkirim', partial: 'Dibayar sebagian', paid: 'Lunas', overdue: 'Jatuh tempo', cancelled: 'Batal' }

  const getStatusBadge = (status: string) => {
    const badges: Record<string, string> = {
      draft: 'badge-warning',
      sent: 'badge-info',
      partial: 'badge-warning',
      paid: 'badge-success',
      overdue: 'badge-danger',
      cancelled: 'badge-danger'
    }
    return badges[status] || 'badge-info'
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap justify-between items-center gap-3">
        <div>
          <div className="fn-label mb-1.5">FINANCE · FAKTUR</div>
          <h1 className="text-[28px] font-semibold text-gray-900 dark:text-white tracking-tight leading-tight">{title}</h1>
        </div>
        {type !== 'purchase' && (
          <div className="flex flex-wrap gap-2">
            <Link to="/app/sales/down-payments/new" className="btn-secondary inline-flex items-center gap-2">
              <PlusIcon className="h-5 w-5" />
              Buat Invoice DP
            </Link>
            <Link to="/app/finance/invoices/new" className="btn-primary inline-flex items-center gap-2">
              <PlusIcon className="h-5 w-5" />
              Buat Faktur Penjualan
            </Link>
          </div>
        )}
      </div>

      {scope === 'all' && (
        <div className="inline-flex rounded-lg border border-gray-200 bg-white p-1 dark:border-gray-700 dark:bg-gray-800">
          {([['all', 'Semua'], ['sales', 'Penjualan'], ['purchase', 'Pembelian']] as const).map(([k, label]) => (
            <button key={k} type="button" onClick={() => setType(k)}
              className={`rounded-md px-3 py-1.5 text-sm font-medium ${type === k ? 'bg-primary-600 text-white' : 'text-gray-600 hover:bg-gray-100 dark:text-gray-300 dark:hover:bg-gray-700'}`}>{label}</button>
          ))}
        </div>
      )}

      <ListToolbar tools={tools} placeholder="Cari nomor faktur, pelanggan, atau pemasok" />

      {isLoading ? (
        <TableSkeleton rows={8} cols={9} />
      ) : (
        <div className="card">
          <div className="table-container">
            <table className="table">
              <thead>
                <tr>
                  <SortTh tools={tools} col="invoice_number">No. Faktur</SortTh>
                  <SortTh tools={tools} col="invoice_type">Jenis</SortTh>
                  <SortTh tools={tools} col="party">Pelanggan / Pemasok</SortTh>
                  <SortTh tools={tools} col="invoice_date">Tanggal</SortTh>
                  <SortTh tools={tools} col="due_date">Jatuh Tempo</SortTh>
                  <SortTh tools={tools} col="total_amount">Total</SortTh>
                  <SortTh tools={tools} col="paid_amount">Dibayar</SortTh>
                  <SortTh tools={tools} col="balance_due">Sisa</SortTh>
                  <SortTh tools={tools} col="status">Status</SortTh>
                  <th>{t('common.actions')}</th>
                </tr>
              </thead>
              <tbody key={tools.rowsKey} className="ui-rows divide-y divide-gray-200 dark:divide-gray-700">
                {tools.rows.map((invoice: any) => (
                  <tr key={invoice.id}>
                    <td className="font-medium">
                      <Link to={invoice.invoice_type === 'sales' ? `/app/sales/invoices/${invoice.id}` : `/app/purchasing/invoices/${invoice.id}`} className="text-primary-700 hover:underline dark:text-primary-300">{invoice.invoice_number}</Link>
                    </td>
                    <td>
                      <span className={`badge ${invoice.invoice_type === 'sales' ? 'badge-success' : 'badge-info'}`}>
                        {invoice.is_down_payment ? 'Uang muka (DP)' : invoice.invoice_type === 'sales' ? 'Penjualan' : invoice.invoice_type === 'purchase' ? 'Pembelian' : invoice.invoice_type}
                      </span>
                    </td>
                    <td>{invoice.customer_name || invoice.supplier_name || '-'}</td>
                    <td>{formatDateSafe(invoice.invoice_date)}</td>
                    <td>{formatDateSafe(invoice.due_date)}</td>
                    <td className="font-medium">{uang(invoice.total_amount, invoice.currency)}</td>
                    <td className="text-green-600 dark:text-green-400">{uang(invoice.paid_amount, invoice.currency)}</td>
                    <td className="text-red-600 dark:text-red-400">{uang(invoice.balance_due, invoice.currency)}</td>
                    <td>
                      <span className={`badge ${getStatusBadge(invoice.status)}`}>
                        {STATUS_LABEL[invoice.status] || invoice.status}
                      </span>
                    </td>
                    <td>
                      <div className="flex flex-wrap items-center gap-3">
                        {invoice.status !== 'paid' && invoice.status !== 'cancelled' && (
                          <Link
                            to={`/app/finance/payments/new?invoice_id=${invoice.id}`}
                            className="text-primary-600 hover:text-primary-800 text-sm whitespace-nowrap dark:text-primary-400"
                          >
                            Catat Pembayaran
                          </Link>
                        )}
                        {/* Ubah hanya selama belum ada pembayaran: faktur pengganti memakai
                            nomor yang sama, yang lama dibatalkan dan diberi akhiran -V. */}
                        {invoice.status !== 'cancelled' && !(invoice.paid_amount > 0) && (
                          <Link
                            to={invoice.invoice_type === 'purchase'
                              ? `/app/purchasing/invoices/new?edit=${invoice.id}`
                              : `/app/sales/${invoice.is_down_payment ? 'down-payments' : 'invoices'}/${invoice.id}/edit`}
                            className="text-sm whitespace-nowrap text-gray-600 hover:text-gray-900 dark:text-gray-300 dark:hover:text-white"
                            title="Ubah faktur: nomornya tetap, faktur lama dibatalkan dan jurnalnya dibalik"
                          >
                            Ubah
                          </Link>
                        )}
                        {/* Dua tindakan yang berbeda dan tidak boleh tertukar:
                            Batalkan membalik jurnalnya, Hapus hanya untuk draf
                            yang belum pernah dijurnal. */}
                        {canCancel(invoice) && invoice.status !== 'cancelled' && !(invoice.paid_amount > 0) && (
                          <button
                            type="button"
                            disabled={sedangProses === invoice.id}
                            onClick={() => batalkanFaktur(invoice, refetch)}
                            className="whitespace-nowrap text-sm text-amber-700 hover:text-amber-900 disabled:opacity-50 dark:text-amber-400"
                            title="Batalkan faktur: jurnalnya dibalik"
                          >
                            Batalkan
                          </button>
                        )}
                        {canDelete && invoice.status === 'draft' && !(invoice.paid_amount > 0) && !invoice.journaled && (
                          <button
                            type="button"
                            disabled={sedangProses === invoice.id}
                            onClick={() => hapusFaktur(invoice, refetch)}
                            className="whitespace-nowrap text-sm text-red-600 hover:text-red-800 disabled:opacity-50 dark:text-red-400"
                            title="Hapus permanen - hanya untuk faktur draf yang belum masuk buku besar"
                          >
                            Hapus
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Empty State */}
      {!isLoading && tools.rows.length === 0 && (
        <div className="text-center py-12">
          <h3 className="mt-2 text-sm font-medium text-gray-900 dark:text-white">{tools.total === 0 ? 'Belum ada faktur' : 'Tidak ada faktur yang cocok'}</h3>
          {type !== 'purchase' && (
            <div className="mt-6">
              <Link to="/app/finance/invoices/new" className="btn-primary">
                <PlusIcon className="h-5 w-5 mr-2" />
                Buat Faktur Penjualan
              </Link>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
