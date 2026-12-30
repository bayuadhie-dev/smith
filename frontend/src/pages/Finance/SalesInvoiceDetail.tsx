import DocActions from '../../components/DocActions'
import RiwayatPanel from '../../components/RiwayatPanel'
import AttachmentsPanel from '../../components/AttachmentsPanel'
import React, { useEffect, useState } from 'react';
import { Link, useParams, useNavigate } from 'react-router-dom';
import axiosInstance from '../../utils/axiosConfig';
import { DetailSkeleton } from '../../components/ui/Skeleton'
import { kembali } from '../../utils/kembali'
import DocumentGenerateButton from '../../components/DocumentGenerateButton'
import { KotakFakturPajak } from '../../components/Finance/FakturPajak'
import { KotakTukarFaktur } from '../../components/Finance/TukarFaktur'
import { uang } from '../../utils/uangMuka'

interface SalesInvoiceItem {
  id: number;
  description: string | null;
  quantity: number;
  unit_price: number;
  amount: number;
}

interface SalesInvoiceDetailData {
  id: number;
  invoice_number: string;
  invoice_type: string;
  invoice_date: string | null;
  due_date: string | null;
  customer_id: number | null;
  work_order_number: string | null;
  subtotal: number;
  tax_amount: number;
  discount_amount: number;
  total_amount: number;
  paid_amount: number;
  balance_due: number;
  status: string;
  notes: string | null;
  customer_name?: string | null;
  currency: string;
  exchange_rate: number;
  is_down_payment: boolean;
  tax_mode?: 'exclude' | 'include' | 'none';
  tax_invoice_number: string | null;
  tax_invoice_date: string | null;
  customer_received_date: string | null;
  bpb_number: string | null;
  bpb_date: string | null;
  due_date_received: string | null;
  down_payment_amount: number;
  down_payment_remaining?: number;
  used_in?: { invoice_id: number; invoice_number: string; amount: number }[];
  down_payments?: { dp_invoice_id: number; invoice_number: string; amount: number }[];
  items: SalesInvoiceItem[];
}

/**
 * Read-only detail page for a single Sales Invoice - previously missing
 * (AccountingManagement.tsx's getReferenceLink() redirected reference_type
 * 'sales_invoice' straight to the edit form). Mirrors ReimbursementDetail.tsx's
 * pattern. Uses the shared /api/finance/invoices/<id> endpoint (Invoice model
 * is unified across Sales+Purchasing).
 */
const SalesInvoiceDetail: React.FC = () => {
  const { id } = useParams();
  const navigate = useNavigate();
  const [data, setData] = useState<SalesInvoiceDetailData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    axiosInstance
      .get(`/api/finance/invoices/${id}`)
      .then((res) => {
        setData(res.data.invoice);
        setLoading(false);
      })
      .catch(() => {
        setError('Gagal memuat detail invoice.');
        setLoading(false);
      });
  }, [id]);

  if (loading) {
    return <div className="p-6"><DetailSkeleton /></div>;
  }

  if (error || !data) {
    return (
      <div className="p-6">
        <p className="text-red-600 dark:text-red-400">{error || 'Invoice tidak ditemukan.'}</p>
        <button onClick={() => kembali(navigate)} className="mt-4 text-primary-600 hover:underline dark:text-primary-400">
          &larr; Kembali
        </button>
      </div>
    );
  }

  return (
    <div className="p-6 max-w-3xl">
      <button onClick={() => kembali(navigate)} className="text-sm text-gray-500 hover:text-gray-700 mb-4 dark:text-gray-400 dark:hover:text-white">
        &larr; Kembali
      </button>

      <div className="fn-label mb-1.5">FINANCE · {data.is_down_payment ? 'INVOICE UANG MUKA (DP)' : 'FAKTUR PENJUALAN'}</div>
      <h1 className="text-[28px] font-semibold text-gray-900 dark:text-white mb-1 tracking-tight leading-tight">{data.invoice_number}</h1>
      <p className="text-sm text-gray-500 dark:text-gray-400 mb-6">{data.work_order_number ? `WO: ${data.work_order_number}` : '\u00A0'}</p>
<div className="mb-4 flex flex-wrap items-center gap-2"><DocumentGenerateButton transactionType="invoice" transactionId={data.id} transactionNumber={data.invoice_number} label={data.is_down_payment ? 'Cetak Invoice DP' : 'Cetak Faktur'} />{data.status !== 'cancelled' && <DocumentGenerateButton transactionType="invoice_kwitansi" transactionId={data.id} transactionNumber={`Kwitansi ${data.invoice_number}`} label="Cetak Kwitansi" />}{data.status !== 'cancelled' && data.paid_amount <= 0 && !data.used_in?.length && <Link className="btn-secondary" to={`/app/sales/${data.is_down_payment ? 'down-payments' : 'invoices'}/${data.id}/edit`}>Ubah</Link>}<DocActions docType="sales_invoice" docId={data.id} number={data.invoice_number} listPath="/app/finance/invoices" /></div>

      <div className="bg-white dark:bg-gray-800 rounded-lg shadow border border-gray-200 dark:border-gray-700 p-6 mb-6">
        <div className="grid grid-cols-2 gap-4 text-sm">
          <div>
            <div className="text-gray-500 dark:text-gray-400">Status</div>
            <div className="font-medium text-gray-900 dark:text-white capitalize">{data.status}</div>
          </div>
          <div>
            <div className="text-gray-500 dark:text-gray-400">Pelanggan</div>
            <div className="font-medium text-gray-900 dark:text-white">{data.customer_name || '-'}</div>
          </div>
          <div>
            <div className="text-gray-500 dark:text-gray-400">Tanggal Invoice</div>
            <div className="font-medium text-gray-900 dark:text-white">
              {data.invoice_date ? new Date(data.invoice_date).toLocaleDateString('id-ID') : '-'}
            </div>
          </div>
          <div>
            <div className="text-gray-500 dark:text-gray-400">Jatuh Tempo</div>
            <div className="font-medium text-gray-900 dark:text-white">
              {data.due_date ? new Date(data.due_date).toLocaleDateString('id-ID') : '-'}
            </div>
          </div>
          <div>
            <div className="text-gray-500 dark:text-gray-400">Total</div>
            <div className="font-medium text-gray-900 dark:text-white">
              {uang(data.total_amount, data.currency)}{data.currency !== 'IDR' && ` (kurs ${data.exchange_rate.toLocaleString('id-ID')})`}
            </div>
          </div>
          <div>
            <div className="text-gray-500 dark:text-gray-400">Sisa Tagihan</div>
            <div className="font-medium text-gray-900 dark:text-white">
              {uang(data.balance_due, data.currency)}
            </div>
          </div>
          <KotakFakturPajak invoiceId={data.id} nomor={data.tax_invoice_number} tanggal={data.tax_invoice_date} batal={data.status === 'cancelled'} />
          <KotakTukarFaktur invoiceId={data.id} awal={data} batal={data.status === 'cancelled'} />
          {data.notes && (
            <div className="col-span-2">
              <div className="text-gray-500 dark:text-gray-400">Catatan</div>
              <div className="font-medium text-gray-900 dark:text-white">{data.notes}</div>
            </div>
          )}
        </div>
      </div>

      <h2 className="text-lg font-semibold text-gray-900 dark:text-white mb-3">Item Invoice</h2>
      {data.items.length === 0 ? (
        <p className="text-sm text-gray-500 dark:text-gray-400">Tidak ada item.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm bg-white dark:bg-gray-800 rounded-lg shadow border border-gray-200 dark:border-gray-700">
            <thead>
              <tr className="text-left text-gray-500 dark:text-gray-400 border-b border-gray-200 dark:border-gray-700">
                <th className="p-3">Deskripsi</th>
                {/* Invoice DP cukup nama barang dan nominal, sama dengan cetakannya. */}
                {!data.is_down_payment && <th className="p-3 text-right">Qty</th>}
                {!data.is_down_payment && <th className="p-3 text-right">Harga Satuan</th>}
                <th className="p-3 text-right">{data.tax_mode === 'include' ? 'Jumlah (sebelum PPN)' : 'Jumlah'}</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((item) => (
                <tr key={item.id} className="border-b border-gray-100 dark:border-gray-800">
                  <td className="whitespace-pre-line p-3">{item.description || '-'}</td>
                  {!data.is_down_payment && <td className="p-3 text-right">{item.quantity.toLocaleString('id-ID')}</td>}
                  {!data.is_down_payment && <td className="p-3 text-right">{item.unit_price.toLocaleString('id-ID')}</td>}
                  <td className="p-3 text-right">{item.amount.toLocaleString('id-ID')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <dl className="ml-auto mt-4 grid w-full max-w-sm grid-cols-2 gap-y-1 text-sm text-gray-900 dark:text-white">
        {([
          ['Subtotal', data.subtotal],
          ...(data.discount_amount ? [['Diskon', -data.discount_amount]] : []),
          ...(data.down_payment_amount ? [['Uang muka', -data.down_payment_amount]] : []),
          ...(data.tax_mode === 'none' ? [] : [[data.tax_mode === 'include' ? 'PPN (termasuk)' : 'PPN', data.tax_amount]]),
          ['Total', data.total_amount],
        ] as [string, number][]).map(([label, n]) => (
          <div key={label} className={`contents ${label === 'Total' ? 'font-semibold' : ''}`}>
            <dt>{label}</dt><dd className="text-right tabular-nums">{uang(n, data.currency)}</dd>
          </div>
        ))}
      </dl>

      {data.is_down_payment && (
        <div className="mt-6 text-sm text-gray-700 dark:text-gray-300">
          <p>Sisa uang muka (DPP) yang belum dipotongkan: <strong>{uang(data.down_payment_remaining, data.currency)}</strong></p>
          {data.used_in?.map((u) => (
            <p key={u.invoice_id}>Dipotongkan di <Link className="text-primary-700 hover:underline dark:text-primary-300" to={`/app/sales/invoices/${u.invoice_id}`}>{u.invoice_number}</Link>: {uang(u.amount, data.currency)}</p>
          ))}
        </div>
      )}
      {(data.down_payments?.length ?? 0) > 0 && (
        <div className="mt-6 text-sm text-gray-700 dark:text-gray-300">
          {data.down_payments!.map((u) => (
            <p key={u.dp_invoice_id}>Uang muka dari <Link className="text-primary-700 hover:underline dark:text-primary-300" to={`/app/sales/invoices/${u.dp_invoice_id}`}>{u.invoice_number}</Link>: {uang(u.amount, data.currency)}</p>
          ))}
        </div>
      )}
      <AttachmentsPanel entityType="sales_invoice" entityId={id} />
      <RiwayatPanel table="invoices" id={id} />
    </div>
  );
};

export default SalesInvoiceDetail;
