import { useState } from 'react';
import { DocumentTextIcon, PrinterIcon, EyeIcon } from '@heroicons/react/24/outline';
import axiosInstance from '../utils/axiosConfig';
import { toast } from 'react-hot-toast';
import PurchaseInvoicePrintDialog from './PurchaseInvoicePrintDialog';

interface DocumentGenerateButtonProps {
  transactionType: 'exit_permit' | 'packing_list' | 'proforma' | 'proforma_kwitansi' | 'quotation' | 'invoice_kwitansi' | 'sales_order_print' | 'sales_order_produksi' | 'work_order' | 'purchase_order' | 'invoice' | 'purchase_invoice' | 'three_way_match' | 'payment' | 'shipping_order' | 'grn' | 'purchase_requisition' | 'reimbursement' | 'material_issue' | 'stock_transfer';
  transactionId: number;
  transactionNumber: string;
  label?: string;
  detail?: boolean;
  /** Dikirim sebagai isi permintaan, mis. persen uang muka di proforma. */
  payload?: Record<string, unknown>;
}

export default function DocumentGenerateButton({
  transactionType,
  transactionId,
  transactionNumber,
  label,
  detail,
  payload
}: DocumentGenerateButtonProps) {
  const [loading, setLoading] = useState(false);
  const [generatedDocId, setGeneratedDocId] = useState<number | null>(null);
  const [previewHtml, setPreviewHtml] = useState<string | null>(null);
  // Faktur pembelian punya layar cetaknya sendiri: barangnya bisa dicentang
  // dulu, dan pratinjaunya tidak menyimpan dokumen apa pun (2026-12-09).
  const [pilihBarang, setPilihBarang] = useState(false);

  const getDocumentType = () => {
    switch (transactionType) {
      case 'sales_order_print':
        return { type: 'Pesanan Penjualan', endpoint: 'generate-sales-order' };
      case 'proforma':
        return { type: 'Proforma Invoice', endpoint: 'generate-proforma' };
      case 'proforma_kwitansi':
        return { type: 'Kwitansi', endpoint: 'generate-kwitansi-from-proforma' };
      case 'sales_order_produksi':
        return { type: 'Pesanan Penjualan (Produksi)', endpoint: 'generate-sales-order-produksi' };
      case 'work_order':
        return { type: 'SPK', endpoint: 'generate-from-work-order' };
      case 'purchase_order':
        return { type: 'Purchase Order', endpoint: 'generate-from-purchase-order' };
      case 'quotation':
        return { type: 'Penawaran', endpoint: 'generate-from-quotation' };
      case 'invoice_kwitansi':
        return { type: 'Kwitansi', endpoint: 'generate-kwitansi-from-invoice' };
      case 'invoice':
        return { type: 'Invoice', endpoint: 'generate-from-invoice' };
      case 'three_way_match':
        return { type: 'Pencocokan 3 Arah', endpoint: 'generate-from-three-way-match' };
      case 'purchase_invoice':
        return { type: 'Faktur Pembelian', endpoint: 'generate-from-purchase-invoice' };
      case 'payment':
        return { type: 'Kwitansi', endpoint: 'generate-from-payment' };
      case 'reimbursement':
        return { type: 'Bukti Reimbursement', endpoint: 'generate-from-reimbursement' };
      case 'purchase_requisition':
        return { type: 'Bon Permintaan Pembelian', endpoint: 'generate-from-purchase-requisition' };
      case 'grn':
        return { type: 'Penerimaan Barang', endpoint: 'generate-from-grn' };
      case 'material_issue':
        return { type: 'Permintaan Barang', endpoint: 'generate-from-material-issue' };
      case 'stock_transfer':
        return { type: 'Pemindahan Barang', endpoint: 'generate-from-stock-transfer' };
      case 'packing_list':
        return { type: 'Packing List', endpoint: 'generate-packing-list' };
      case 'exit_permit':
        return { type: 'Surat Ijin Keluar', endpoint: 'generate-exit-permit' };
      case 'shipping_order':
        return { type: 'Surat Jalan', endpoint: 'generate-from-shipping-order' };
      default:
        return { type: 'Document', endpoint: 'generate' };
    }
  };

  const handleGenerate = async () => {
    try {
      setLoading(true);
      const { type, endpoint } = getDocumentType();
      
      const response = await axiosInstance.post(
        `/api/documents/${endpoint}/${transactionId}`,
        payload ?? (detail ? { detail: true } : undefined)
      );
      
      setGeneratedDocId(response.data.document_id);
      toast.success(`${type} berhasil dibuat: ${response.data.document_number}`);
      
    } catch (error: any) {
      console.error('Error generating document:', error);
      toast.error(error.response?.data?.error || 'Gagal membuat dokumen');
    } finally {
      setLoading(false);
    }
  };

  const handlePreview = async () => {
    if (!generatedDocId) return;
    
    try {
      const res = await axiosInstance.get(`/api/documents/${generatedDocId}/preview`);
      setPreviewHtml(res.data.document.html_content);
    } catch (error) {
      console.error('Error previewing document:', error);
      toast.error('Gagal preview dokumen');
    }
  };

  const handleDownloadPDF = async () => {
    if (!generatedDocId) return;
    
    try {
      const response = await axiosInstance.get(
        `/api/documents/${generatedDocId}/pdf`,
        { responseType: 'blob' }
      );
      
      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', `${transactionNumber}.pdf`);
      document.body.appendChild(link);
      link.click();
      link.remove();
      
      toast.success('PDF berhasil didownload');
    } catch (error) {
      console.error('Error downloading PDF:', error);
      toast.error('Gagal download PDF');
    }
  };

  const handleDownloadExcel = async () => {
    if (!generatedDocId) return;
    
    try {
      const response = await axiosInstance.get(
        `/api/documents/${generatedDocId}/excel`,
        { responseType: 'blob' }
      );
      
      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', `${transactionNumber}.xlsx`);
      document.body.appendChild(link);
      link.click();
      link.remove();
      
      toast.success('Excel berhasil didownload');
    } catch (error) {
      console.error('Error downloading Excel:', error);
      toast.error('Gagal download Excel');
    }
  };

  const { type } = getDocumentType();

  if (transactionType === 'purchase_invoice') {
    return (
      <>
        <button
          onClick={() => setPilihBarang(true)}
          className="inline-flex items-center px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700"
        >
          <PrinterIcon className="h-5 w-5 mr-2" />
          {label || `Cetak ${type}`}
        </button>
        {pilihBarang && (
          <PurchaseInvoicePrintDialog
            invoiceId={transactionId}
            invoiceNumber={transactionNumber}
            onClose={() => setPilihBarang(false)}
          />
        )}
      </>
    );
  }

  return (
    <div className="flex items-center space-x-2 flex-wrap">
      {!generatedDocId ? (
        <button
          onClick={handleGenerate}
          disabled={loading}
          className="inline-flex items-center px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          <DocumentTextIcon className="h-5 w-5 mr-2" />
          {loading ? 'Generating...' : label || `Generate ${type}`}
        </button>
      ) : (
        <>
          <button
            onClick={handlePreview}
            className="inline-flex items-center px-3 py-2 bg-gray-600 text-white rounded-lg hover:bg-gray-700"
            title="Preview"
          >
            <EyeIcon className="h-5 w-5 mr-1" />
            Preview
          </button>
          
          <button
            onClick={handleDownloadPDF}
            className="inline-flex items-center px-3 py-2 bg-red-600 text-white rounded-lg hover:bg-red-700"
            title="Download PDF"
          >
            <PrinterIcon className="h-5 w-5 mr-1" />
            PDF
          </button>
          
          <button
            onClick={handleDownloadExcel}
            className="inline-flex items-center px-3 py-2 bg-green-600 text-white rounded-lg hover:bg-green-700"
            title="Download Excel"
          >
            <DocumentTextIcon className="h-5 w-5 mr-1" />
            Excel
          </button>
          
          <button
            onClick={handleGenerate}
            disabled={loading}
            className="inline-flex items-center px-3 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700"
            title="Generate New"
          >
            <DocumentTextIcon className="h-5 w-5 mr-1" />
            New
          </button>
        </>
      )}

      {previewHtml && (
        <div className="fixed inset-0 bg-black/50 flex items-start justify-center z-50 p-4 overflow-y-auto" onClick={() => setPreviewHtml(null)}>
          <div className="bg-white rounded-lg shadow-xl w-full max-w-4xl my-8 dark:bg-gray-800 max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between px-4 py-3 border-b border-gray-200 dark:border-gray-700">
              <h3 className="font-semibold text-gray-900 dark:text-white">Preview Dokumen</h3>
              <button
                onClick={() => { const f = document.getElementById('doc-preview-frame') as HTMLIFrameElement | null; f?.contentWindow?.focus(); f?.contentWindow?.print() }}
                className="ml-auto mr-3 px-3 py-1.5 text-sm rounded-md bg-blue-600 text-white hover:bg-blue-700"
              >
                Cetak
              </button>
              <button onClick={() => setPreviewHtml(null)} className="text-gray-400 hover:text-gray-600 text-2xl leading-none dark:hover:text-white">
                &times;
              </button>
            </div>
            <iframe
              id="doc-preview-frame"
              title="Document preview"
              srcDoc={previewHtml}
              className="w-full"
              style={{ height: '75vh', border: 'none' }}
            />
          </div>
        </div>
      )}
    </div>
  );
}
