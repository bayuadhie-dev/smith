import RiwayatPanel from '../../components/RiwayatPanel'
import NumberInput from '../../components/ui/NumberInput'
import AttachmentsPanel from '../../components/AttachmentsPanel'
import React, { useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { useLanguage } from '../../contexts/LanguageContext';
import { useGetSalesOrderQuery } from '../../services/api';
import axiosInstance from '../../utils/axiosConfig';
import toast from 'react-hot-toast';
import { labelHari, SYARAT_BAYAR } from '../../utils/syaratBayar';
import { format } from 'date-fns/format'
import DocumentGenerateButton from '../../components/DocumentGenerateButton';
import JejakProduksiPanel from '../../components/JejakProduksiPanel';
import UntukProduksi from '../../components/Sales/UntukProduksi';
import ApproveSalesOrderModal from '../../components/Sales/ApproveSalesOrderModal';
import {
  CalendarIcon,
  ClipboardDocumentListIcon,
  CurrencyDollarIcon,
  DocumentTextIcon,
  EyeIcon,
  LinkIcon,
  PencilIcon,
  TruckIcon,
  UserIcon
} from '@heroicons/react/24/outline';

const SalesOrderDetails: React.FC = () => {
  const { t } = useLanguage();

  const { id } = useParams<{ id: string }>();
  const { data: order, isLoading, error, refetch } = useGetSalesOrderQuery(id!);
  const [showConfirmModal, setShowConfirmModal] = useState(false);
  // Kosong = ikuti syarat bayar SO ("DP 30% ..."); tidak ada DP = ditagih penuh.
  const [persenProforma, setPersenProforma] = useState<string | null>(null);

  if (isLoading) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600"></div>
        <span className="ml-3">Loading sales order...</span>
      </div>
    );
  }

  if (error || !order) {
    return (
      <div className="text-center py-12">
        <div className="text-red-600 mb-4 dark:text-red-400">
          <DocumentTextIcon className="h-12 w-12 mx-auto" />
        </div>
        <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-2">Pesanan penjualan tidak ditemukan</h3>
        <p className="text-gray-500 dark:text-gray-400 mb-4">The sales order you're looking for doesn't exist.</p>
        <Link to="/app/sales/orders" className="btn-primary">
          Back to Sales Orders
        </Link>
      </div>
    );
  }

  const getStatusBadge = (status: string) => {
    const statusConfig: Record<string, { bg: string; text: string }> = {
      draft: { bg: 'bg-gray-100 dark:bg-gray-700', text: 'text-gray-800 dark:text-gray-100' },
      confirmed: { bg: 'bg-blue-100 dark:bg-blue-900/30', text: 'text-blue-800 dark:text-blue-300' },
      in_production: { bg: 'bg-yellow-100 dark:bg-yellow-900/30', text: 'text-yellow-800 dark:text-yellow-300' },
      ready: { bg: 'bg-green-100 dark:bg-green-900/30', text: 'text-green-800 dark:text-green-300' },
      shipped: { bg: 'bg-purple-100 dark:bg-purple-900/30', text: 'text-purple-800 dark:text-purple-300' },
      delivered: { bg: 'bg-green-100 dark:bg-green-900/30', text: 'text-green-800 dark:text-green-300' },
      cancelled: { bg: 'bg-red-100 dark:bg-red-900/30', text: 'text-red-800 dark:text-red-300' }
    };
    const config = statusConfig[status] || statusConfig.draft;
    return `px-2 py-1 rounded-full text-xs font-medium ${config.bg} ${config.text}`;
  };

  const getPriorityBadge = (priority: string) => {
    const priorityConfig: Record<string, { bg: string; text: string }> = {
      low: { bg: 'bg-gray-100 dark:bg-gray-700', text: 'text-gray-800 dark:text-gray-100' },
      normal: { bg: 'bg-blue-100 dark:bg-blue-900/30', text: 'text-blue-800 dark:text-blue-300' },
      high: { bg: 'bg-orange-100 dark:bg-orange-900/30', text: 'text-orange-800 dark:text-orange-300' },
      urgent: { bg: 'bg-red-100 dark:bg-red-900/30', text: 'text-red-800 dark:text-red-300' }
    };
    const config = priorityConfig[priority] || priorityConfig.normal;
    return `px-2 py-1 rounded-full text-xs font-medium ${config.bg} ${config.text}`;
  };

  const persenDp = persenProforma ?? (/(?:DP|uang muka)\s*(\d+(?:[.,]\d+)?)\s*%/i.exec(order.payment_terms || '')?.[1]?.replace(',', '.') || '0');

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="bg-white dark:bg-gray-800 shadow rounded-lg p-6">
        <div className="flex items-center flex-wrap justify-between mb-4 gap-3">
          <div>
            <div className="fn-label mb-1.5">PENJUALAN · PESANAN PENJUALAN</div>
            <h1 className="text-[28px] font-semibold text-gray-900 dark:text-white tracking-tight leading-tight">
              Sales Order: {order.order_number}
            </h1>
            <p className="text-gray-600 dark:text-gray-300">Customer: {order.customer?.company_name || order.customer_name}</p>
          </div>
          <div className="flex space-x-3 flex-wrap">
            <Link
              to={`/app/sales/orders/${id}/edit`}
              className="btn-secondary inline-flex items-center gap-2"
            >
              <PencilIcon className="h-4 w-4" />{t('common.edit')}</Link>
            {order.status !== 'draft' && (
              <Link
                to={`/app/sales/orders/${id}/workflow`}
                className="btn-secondary inline-flex items-center gap-2"
              >
                <EyeIcon className="h-4 w-4" />
                Riwayat Produksi &amp; Pengiriman
              </Link>
            )}
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="flex items-center space-x-3">
            <div className="p-2 bg-blue-100 rounded-lg dark:bg-blue-900/30">
              <DocumentTextIcon className="h-6 w-6 text-blue-600 dark:text-blue-400" />
            </div>
            <div>
              <p className="text-sm text-gray-500 dark:text-gray-400">{t('common.status')}</p>
              <span className={getStatusBadge(order.status)}>
                {order.status}
              </span>
            </div>
          </div>

          <div className="flex items-center space-x-3">
            <div className="p-2 bg-orange-100 rounded-lg dark:bg-orange-900/30">
              <ClipboardDocumentListIcon className="h-6 w-6 text-orange-600 dark:text-orange-400" />
            </div>
            <div>
              <p className="text-sm text-gray-500 dark:text-gray-400">Priority</p>
              <span className={getPriorityBadge(order.priority || 'normal')}>
                {order.priority || 'normal'}
              </span>
            </div>
          </div>

          <div className="flex items-center space-x-3">
            <div className="p-2 bg-green-100 rounded-lg dark:bg-green-900/30">
              <CurrencyDollarIcon className="h-6 w-6 text-green-600 dark:text-green-400" />
            </div>
            <div>
              <p className="text-sm text-gray-500 dark:text-gray-400">Total Amount</p>
              <p className="font-semibold">Rp {order.total_amount?.toLocaleString('id-ID') || '0'}</p>
            </div>
          </div>

          <div className="flex items-center space-x-3">
            <div className="p-2 bg-purple-100 rounded-lg dark:bg-purple-900/30">
              <CalendarIcon className="h-6 w-6 text-purple-600 dark:text-purple-400" />
            </div>
            <div>
              <p className="text-sm text-gray-500 dark:text-gray-400">Order Date</p>
              <p className="font-semibold">
                {order.order_date ? format(new Date(order.order_date), 'dd MMM yyyy') : '-'}
              </p>
            </div>
          </div>
        </div>

        {/* fix_report_3.md Fase 16 (2026-10-02): SO confirm sekarang cek
            kecukupan bahan baku (MRP), bukan cuma stok barang jadi (ATP) -
            kalau kurang, 1 Purchase Requisition otomatis dibuat (warning-
            only, SO tetap confirmed) dan diringkas di sini. material_eta_date
            diisi MANUAL oleh admin purchasing (lihat tombol di bawah),
            bukan otomatis. */}
        {order.material_shortage_note && (
          <div className="mt-4 rounded-lg border border-amber-300 bg-amber-50 dark:bg-amber-900/20 dark:border-amber-700 p-4">
            <div className="flex items-start justify-between gap-4">
              <div>
                <p className="font-semibold text-amber-800 dark:text-amber-300">
                  ⚠️ Bahan baku kurang untuk produksi pesanan ini
                </p>
                <p className="text-sm text-amber-700 dark:text-amber-400 mt-1">
                  {order.material_shortage_note}
                </p>
              </div>
              <button
                className="shrink-0 text-sm px-3 py-1.5 rounded-md bg-amber-600 text-white hover:bg-amber-700"
                onClick={async () => {
                  const value = window.prompt(
                    'Estimasi tanggal kedatangan bahan baku (YYYY-MM-DD):',
                    order.material_eta_date || ''
                  );
                  if (value === null) return;
                  try {
                    await axiosInstance.put(`/api/sales/orders/${id}`, { material_eta_date: value || null });
                    toast.success('Estimasi kedatangan bahan diperbarui');
                    refetch();
                  } catch (err: any) {
                    toast.error(err.response?.data?.error || 'Gagal memperbarui estimasi');
                  }
                }}
              >
                {order.material_eta_date
                  ? `ETA: ${format(new Date(order.material_eta_date), 'dd MMM yyyy')} (ubah)`
                  : 'Isi estimasi kedatangan'}
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Order Information */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Customer & Delivery Information */}
        <div className="bg-white dark:bg-gray-800 shadow rounded-lg p-6">
          <h2 className="text-lg font-medium text-gray-900 dark:text-white mb-4 flex items-center">
            <UserIcon className="h-5 w-5 mr-2" />
            Customer & Delivery Information
          </h2>
          <div className="space-y-3">
            <div>
              <label className="text-sm font-medium text-gray-500 dark:text-gray-400">Customer</label>
              <p className="text-gray-900 dark:text-white">{order.customer?.company_name || order.customer_name}</p>
            </div>
            <div>
              <label className="text-sm font-medium text-gray-500 dark:text-gray-400">
                {(order.customer_po_numbers?.length ?? 0) > 1 ? 'No. PO Pelanggan' : 'Customer PO Number'}
              </label>
              {/* Satu SO bisa melayani beberapa PO pelanggan. Menampilkan yang
                  pertama saja menyesatkan: nomor yang lain justru yang disebut
                  pelanggan saat menagih. */}
              <p className="text-gray-900 dark:text-white">
                {(order.customer_po_numbers?.length ?? 0) > 0
                  ? order.customer_po_numbers.join(', ')
                  : (order.customer_po_number || '-')}
              </p>
              {/* Qty per PO, dirinci ke bawah. Nomor di pojok saja tidak cukup:
                  yang ditanya MBF adalah berapa qty milik PO yang mana
                  (Pak Hizkia, 2026-12-02). */}
              {(order.qty_per_po?.length ?? 0) > 1 && (
                <table className="mt-2 text-xs">
                  <tbody>
                    {order.qty_per_po.map((p: any) => (
                      <tr key={p.po_number || 'tanpa'}>
                        <td className="pr-3 text-gray-500 dark:text-gray-400">
                          {p.po_number || 'tanpa nomor PO'}
                        </td>
                        <td className="pr-3 text-right tabular-nums text-gray-900 dark:text-white">
                          {Number(p.qty).toLocaleString('id-ID')}
                        </td>
                        <td className="text-gray-400">
                          {p.jumlah_baris} baris
                          {p.required_date ? ` · ${p.required_date}` : ''}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
            <UntukProduksi order={order} />
            <div>
              <label className="text-sm font-medium text-gray-500 dark:text-gray-400">Required Date</label>
              <p className="text-gray-900 dark:text-white">
                {order.required_date ? format(new Date(order.required_date), 'dd MMM yyyy') : '-'}
              </p>
            </div>
            <div>
              <label className="text-sm font-medium text-gray-500 dark:text-gray-400">Promised Date</label>
              <p className="text-gray-900 dark:text-white">
                {order.promised_date ? format(new Date(order.promised_date), 'dd MMM yyyy') : '-'}
              </p>
            </div>
            <div>
              <label className="text-sm font-medium text-gray-500 dark:text-gray-400">Delivery Date</label>
              <p className="text-gray-900 dark:text-white">
                {order.delivery_date ? format(new Date(order.delivery_date), 'dd MMM yyyy') : '-'}
              </p>
            </div>
            <div>
              <label className="text-sm font-medium text-gray-500 dark:text-gray-400">Delivery Address</label>
              <p className="text-gray-900 dark:text-white">{order.delivery_address || '-'}</p>
            </div>
          </div>
        </div>

        {/* Payment & Shipping Information */}
        <div className="bg-white dark:bg-gray-800 shadow rounded-lg p-6">
          <h2 className="text-lg font-medium text-gray-900 dark:text-white mb-4 flex items-center">
            <TruckIcon className="h-5 w-5 mr-2" />
            Payment & Shipping Information
          </h2>
          <div className="space-y-3">
            <div>
              <label className="text-sm font-medium text-gray-500 dark:text-gray-400">Payment Terms</label>
              <p className="text-gray-900 dark:text-white">{order.payment_terms ? (SYARAT_BAYAR[order.payment_terms]?.label || order.payment_terms) : `Ikut pelanggan (${labelHari((order.customer as any)?.payment_terms_days)})`}</p>
            </div>
            <div>
              <label className="text-sm font-medium text-gray-500 dark:text-gray-400">Payment Method</label>
              <p className="text-gray-900 dark:text-white">{order.payment_method || '-'}</p>
            </div>
            <div>
              <label className="text-sm font-medium text-gray-500 dark:text-gray-400">Shipping Method</label>
              <p className="text-gray-900 dark:text-white">{order.shipping_method || '-'}</p>
            </div>
            <div>
              <label className="text-sm font-medium text-gray-500 dark:text-gray-400">Shipping Cost</label>
              <p className="text-gray-900 dark:text-white">Rp {order.shipping_cost?.toLocaleString('id-ID') || '0'}</p>
            </div>
            <div>
              <label className="text-sm font-medium text-gray-500 dark:text-gray-400">Subtotal</label>
              <p className="text-gray-900 dark:text-white">Rp {order.subtotal?.toLocaleString('id-ID') || '0'}</p>
            </div>
            <div>
              <label className="text-sm font-medium text-gray-500 dark:text-gray-400">PPN</label>
              <p className="text-gray-900 dark:text-white">{order.tax_mode === 'none' ? 'Tanpa PPN' : `Rp ${order.tax_amount?.toLocaleString('id-ID') || '0'}${order.tax_mode === 'include' ? ' (sudah termasuk di harga)' : ''}`}</p>
            </div>
            <div>
              <label className="text-sm font-medium text-gray-500 dark:text-gray-400">Discount Amount</label>
              <p className="text-gray-900 dark:text-white">Rp {order.discount_amount?.toLocaleString('id-ID') || '0'}</p>
            </div>
          </div>
        </div>
      </div>

      {/* Order Items */}
      <div className="bg-white dark:bg-gray-800 shadow rounded-lg p-6">
        <h2 className="text-lg font-medium text-gray-900 dark:text-white mb-4">Order Items</h2>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
            <thead className="bg-gray-50 dark:bg-gray-900">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                </th>
                {/* Satu SO bisa melayani beberapa PO pelanggan. Qty lintas PO
                    dijumlahkan jadi satu baris; rinciannya di bawah nama barang. */}
                {order.items?.some((i: any) => i.customer_po_number || i.po_rincian?.length) && (
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">No. PO</th>
                )}
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">{t('production.product')}</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">{t('common.description')}</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">{t('common.quantity')}</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                  Terkirim
                </th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                  Unit Price
                </th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">Diskon</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">PPN</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">Jumlah (DPP)</th>
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {order.items?.map((item: any, index: number) => (
                <tr key={item.id || index}>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-900 dark:text-white">
                    {item.line_number || index + 1}
                  </td>
                  {order.items?.some((i: any) => i.customer_po_number || i.po_rincian?.length) && (
                    <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                      {item.po_rincian?.length ? `${item.po_rincian.length} PO` : (item.customer_po_number || '—')}
                    </td>
                  )}
                  <td className="px-6 py-4 whitespace-nowrap text-sm font-medium text-gray-900 dark:text-white">
                    {item.product_name || item.description}
                    {item.po_rincian?.length > 0 && (
                      <ul className="mt-1 text-xs font-normal text-gray-500 dark:text-gray-400">
                        {item.po_rincian.map((r: any) => (
                          <li key={r.po_number}>PO {r.po_number}: {Number(r.qty).toLocaleString('id-ID')} {item.uom}</li>
                        ))}
                      </ul>
                    )}
                  </td>
                  <td className="px-6 py-4 text-sm text-gray-900 dark:text-white">
                    {item.description || '-'}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-900 dark:text-white">
                    {item.quantity} {item.uom}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm">
                    {(() => {
                      const shipped = Number(item.quantity_shipped || 0);
                      const qty = Number(item.quantity || 0);
                      const full = qty > 0 && shipped >= qty;
                      const none = shipped <= 0;
                      return (
                        <span className={`px-2 py-1 rounded-full text-xs font-medium ${
                          full ? 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300' : none ? 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300' : 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-300'
                        }`}>
                          {shipped} / {qty} {item.uom}
                        </span>
                      );
                    })()}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-900 dark:text-white">
                    Rp {item.unit_price?.toLocaleString('id-ID') || '0'}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-900 dark:text-white">
                    {item.discount_percent ? `${item.discount_tiers && item.discount_tiers.includes('+') ? item.discount_tiers + ' = ' : ''}${item.discount_percent}%` : '-'}
                    {item.discount_amount ? ` (Rp ${item.discount_amount.toLocaleString('id-ID')})` : ''}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-900 dark:text-white">
                    {item.tax_percent ? `${item.tax_percent}%` : '-'}
                    {item.tax_amount ? ` (Rp ${item.tax_amount.toLocaleString('id-ID')})` : ''}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm font-medium text-gray-900 dark:text-white">
                    {/* DPP: sesudah diskon, sebelum PPN. PPN-nya dijumlahkan di bawah. */}
                    Rp {(item.dpp ?? item.total_price)?.toLocaleString('id-ID') || '0'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {order.items?.length > 0 && order.total_amount != null && (
          <dl className="ml-auto mt-4 grid w-full max-w-sm grid-cols-2 gap-y-1 text-sm text-gray-900 dark:text-white">
            {([
              [order.tax_mode === 'include' ? 'Subtotal (sebelum PPN)' : 'Subtotal', order.subtotal],
              ['Diskon', order.discount_amount],
              ...(order.shipping_cost ? [['Ongkos kirim', order.shipping_cost - (order.tax_mode === 'include' ? order.shipping_tax_amount || 0 : 0)]] : []),
              ...(order.tax_mode === 'none' ? [] : [[order.tax_mode === 'include' ? 'PPN (termasuk)' : 'PPN', order.tax_amount]]),
              ['Total', order.total_amount],
            ] as [string, number][]).map(([label, nilai]) => (
              <div key={label} className={`contents ${label === 'Total' ? 'font-semibold' : ''}`}>
                <dt>{label}</dt>
                <dd className="text-right tabular-nums">Rp {(nilai || 0).toLocaleString('id-ID')}</dd>
              </div>
            ))}
          </dl>
        )}

        {(!order.items || order.items.length === 0) && (
          <div className="text-center py-8 text-gray-500 dark:text-gray-400">
            No items found for this sales order.
          </div>
        )}
      </div>

      {/* Documents Section */}
      <div className="bg-white dark:bg-gray-800 shadow rounded-lg p-6">
        <h2 className="text-lg font-medium text-gray-900 dark:text-white mb-1">Documents</h2>
        <div className="space-y-4">
          <div>
            <label className="mb-2 block text-sm font-medium text-gray-500 dark:text-gray-400">Cetak Pesanan Penjualan</label>
            <p className="mb-2 text-xs text-gray-400">
              Konfirmasi pesanan untuk pelanggan. Tidak memotong stok dan tidak membuat surat jalan.
            </p>
            <DocumentGenerateButton
              transactionType="sales_order_print"
              transactionId={order.id}
              transactionNumber={order.order_number}
              label="Cetak Pesanan Penjualan"
            />
          </div>
          {!['draft', 'cancelled'].includes(String(order.status || '').toLowerCase()) && (
            <div>
              <label htmlFor="persen-proforma" className="mb-2 block text-sm font-medium text-gray-500 dark:text-gray-400">Proforma Invoice</label>
              <p className="mb-2 text-xs text-gray-400">
                Ditagihkan ke {order.customer?.company_name || order.customer_name || 'pelanggan di SO ini'}. Tidak membuat jurnal, piutang, atau faktur pajak.
                Nomornya tetap sama kalau dicetak ulang. Kwitansi mengikuti nilai proforma yang terakhir dibuat.
              </p>
              <div className="flex flex-wrap items-center gap-3">
                <div className="w-24">
                  <NumberInput id="persen-proforma" className="input-field text-right" value={persenDp} onChange={(e: any) => setPersenProforma(String(e.target.value))} />
                </div>
                <span className="text-sm text-gray-500 dark:text-gray-400">% uang muka (0 = tagih penuh)</span>
                <DocumentGenerateButton
                  key={persenDp}
                  transactionType="proforma"
                  transactionId={order.id}
                  transactionNumber={`Proforma-${order.order_number}`}
                  label="Buat Proforma Invoice"
                  payload={{ percent: Number(persenDp) || 0 }}
                />
                <DocumentGenerateButton
                  transactionType="proforma_kwitansi"
                  transactionId={order.id}
                  transactionNumber={`Kwitansi-Proforma-${order.order_number}`}
                  label="Cetak Kwitansi"
                />
              </div>
            </div>
          )}
          {!['draft', 'cancelled'].includes(String(order.status || '').toLowerCase()) && (
            <div>
              <label className="mb-2 block text-sm font-medium text-gray-500 dark:text-gray-400">Uang Muka</label>
              <Link className="btn-secondary inline-flex" to={`/app/sales/down-payments/new?sales_order_id=${order.id}`}>Buat Invoice DP</Link>
            </div>
          )}
          <div>
            <label className="mb-2 block text-sm font-medium text-gray-500 dark:text-gray-400">Cetak untuk Produksi</label>
            <p className="mb-2 text-xs text-gray-400">
              Barang, jumlah, dan tanggal dibutuhkan saja - tanpa harga. Harganya tidak ikut
              disimpan di dokumen ini, jadi tidak bisa dibaca kembali dari situ.
            </p>
            <DocumentGenerateButton
              transactionType="sales_order_produksi"
              transactionId={order.id}
              transactionNumber={order.order_number}
              label="Cetak untuk Produksi"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-gray-500 dark:text-gray-400 block mb-2">Surat Jalan</label>
            <p className="mb-2 text-xs text-gray-400">Dibuat di menu Surat Jalan: stok terpotong dan HPP terjurnal saat disimpan, lalu dicetak dari sana.</p>
            <Link className="btn-secondary inline-flex" to="/app/shipping/orders/new">Buat Surat Jalan</Link>
          </div>
        </div>
      </div>

      {/* Jejak ke produksi. PPIC bingung bukan karena rantainya tidak ada, tapi
          karena tidak ada layar yang memperlihatkannya: SO dikonfirmasi, lalu
          entah jadi apa dan harus dilanjutkan di mana (2026-12-02). */}
      <JejakProduksiPanel salesOrderId={order.id} />

      {/* Notes */}
      {(order.notes || order.internal_notes) && (
        <div className="bg-white dark:bg-gray-800 shadow rounded-lg p-6">
          <h2 className="text-lg font-medium text-gray-900 dark:text-white mb-4">Notes</h2>
          <div className="space-y-4">
            {order.notes && (
              <div>
                <label className="text-sm font-medium text-gray-500 dark:text-gray-400">Customer Notes</label>
                <p className="text-gray-900 dark:text-white mt-1">{order.notes}</p>
              </div>
            )}
            {order.internal_notes && (
              <div>
                <label className="text-sm font-medium text-gray-500 dark:text-gray-400">Internal Notes</label>
                <p className="text-gray-900 dark:text-white mt-1">{order.internal_notes}</p>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Action Buttons */}
      <div className="bg-white dark:bg-gray-800 shadow rounded-lg p-6">
        <div className="flex flex-wrap gap-3">
          {order.status === 'draft' && (
            <button className="btn-primary" onClick={() => setShowConfirmModal(true)}>
              Setujui
            </button>
          )}
          {order.status !== 'draft' && (
            <Link to={`/app/finance/invoices/new?sales_order_id=${id}`} className="btn-secondary">
              Buat Invoice
            </Link>
          )}
          <Link to={`/app/sales/orders/${id}/edit`} className="btn-secondary">
            Edit Order
          </Link>
          <Link to="/app/sales/orders" className="btn-outline">
            Back to Orders
          </Link>
        </div>
      </div>

      {showConfirmModal && (
        <ApproveSalesOrderModal
          orderId={id!}
          orderNumber={order.order_number}
          itemCount={order.items?.length || 0}
          onClose={() => setShowConfirmModal(false)}
          onSuccess={() => refetch()}
        />
      )}

      <AttachmentsPanel entityType="sales_order" entityId={id} />
      <RiwayatPanel table="sales_orders" id={id} />
    </div>
  );
};

export default SalesOrderDetails;
