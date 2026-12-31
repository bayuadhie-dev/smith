import DocActions from '../../components/DocActions'
import DocumentGenerateButton from '../../components/DocumentGenerateButton'
import RiwayatPanel from '../../components/RiwayatPanel'
import AttachmentsPanel from '../../components/AttachmentsPanel'
import { useState, useEffect } from 'react';
import { Link, useParams, useNavigate } from 'react-router-dom';
import axiosInstance from '../../utils/axiosConfig';
import {
  ArrowLeftIcon, ArrowPathIcon, CheckCircleIcon,
  ShieldCheckIcon, XCircleIcon,
} from '@heroicons/react/24/outline';
import toast from 'react-hot-toast';
import NumberInput from '../../components/ui/NumberInput'
import { confirmDialog } from '../../components/ui/ConfirmDialog'

import { DetailSkeleton } from '../../components/ui/Skeleton'
const STATUS_CONFIG: Record<string, { label: string; color: string }> = {
  pending:   { label: 'Pending',    color: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200' },
  inspected: { label: 'Inspeksi',   color: 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300' },
  approved:  { label: 'Disetujui',  color: 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300' },
  rejected:  { label: 'Ditolak',    color: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300' },
};

const QC_CONFIG: Record<string, { label: string; color: string }> = {
  passed:  { label: '✅ Lulus QC',   color: 'bg-green-50 text-green-700 border-green-200 dark:bg-green-900/20 dark:text-green-300 dark:border-green-800' },
  partial: { label: '⚠️ Sebagian',  color: 'bg-yellow-50 text-yellow-700 border-yellow-200 dark:bg-yellow-900/20 dark:text-yellow-300 dark:border-yellow-800' },
  failed:  { label: '❌ Gagal QC',  color: 'bg-red-50 text-red-700 border-red-200 dark:bg-red-900/20 dark:text-red-300 dark:border-red-800' },
};

interface InspectItem {
  id: number;
  item_name: string;
  master_name?: string | null;
  notes?: string | null;
  quantity_ordered: number;
  quantity_received: number;
  quantity_accepted: string;
  quantity_rejected: string;
  rejection_reason: string;
  uom: string;
  display_qty?: number;
  display_uom?: string;
  batch_number: string;
  batch_internal?: string | null;
  status_batch?: string | null;
  expiry_date: string;
  zone_name?: string | null;
  zone_id?: number | null;
  location_code?: string | null;
}

// Quantities reach millions, so their columns have a minimum width and the unit may wrap below the number.
const KOLOM_INSPEKSI = 'grid min-w-[820px] gap-3 grid-cols-[minmax(0,3fr)_minmax(110px,1.3fr)_minmax(110px,1.3fr)_minmax(0,1.7fr)_minmax(0,1.7fr)_minmax(0,2.4fr)]';

export default function GRNDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const [grn, setGrn] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [inspectItems, setInspectItems] = useState<InspectItem[]>([]);
  const [inspectNotes, setInspectNotes] = useState('');

  const fetchGRN = async () => {
    setLoading(true);
    try {
      const res = await axiosInstance.get(`/api/purchasing/grn/${id}`);
      const data = res.data;
      setGrn(data);
      setInspectItems(
        data.items.map((item: any) => ({
          id: item.id,
          item_name: item.item_name,
          master_name: item.master_name,
          notes: item.notes,
          quantity_ordered: item.quantity_ordered,
          quantity_received: item.quantity_received,
          quantity_accepted: String(item.quantity_accepted > 0 ? item.quantity_accepted : item.quantity_received),
          quantity_rejected: String(item.quantity_rejected || 0),
          rejection_reason: '',
          uom: item.uom,
          zone_name: item.zone_name,
          zone_id: item.zone_id,
          location_code: item.location_code,
          display_qty: item.display_qty,
          display_uom: item.display_uom,
          batch_number: item.batch_number || '',
          batch_internal: item.batch_internal,
          status_batch: item.status_batch,
          expiry_date: item.expiry_date || '',
        })),
      );
    } catch (err) {
      toast.error('Gagal memuat data GRN');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { fetchGRN(); }, [id]);

  const updateItem = (idx: number, field: keyof InspectItem, value: string) => {
    setInspectItems(prev =>
      prev.map((item, i) => {
        if (i !== idx) return item;
        // Qty ditolak tidak diisi otomatis: diisi sendiri oleh pemeriksa, supaya tidak rancu dengan selisih jumlah.
        const updated = { ...item, [field]: value };
        return updated;
      }),
    );
  };

  const handleAcceptAll = () => {
    setInspectItems(prev =>
      prev.map(item => ({
        ...item,
        quantity_accepted: String(item.quantity_received),
        quantity_rejected: '0',
        rejection_reason: '',
      })),
    );
  };

  const handleInspect = async () => {
    setSaving(true);
    try {
      const payload = {
        notes: inspectNotes,
        items: inspectItems.map(item => ({
          id: item.id,
          quantity_accepted: parseFloat(item.quantity_accepted) || 0,
          quantity_rejected: parseFloat(item.quantity_rejected) || 0,
          rejection_reason: item.rejection_reason,
        })),
      };
      const res = await axiosInstance.post(`/api/purchasing/grn/${id}/inspect`, payload);
      toast.success(res.data.message || 'Inspeksi berhasil disimpan');
      fetchGRN();
    } catch (err: any) {
      toast.error(err?.response?.data?.error || 'Gagal menyimpan inspeksi');
    } finally {
      setSaving(false);
    }
  };

  const handleHapus = async () => {
    const setuju = await confirmDialog(
      'Stok yang lahir dari penerimaan ini ditarik kembali, jumlah diterima di PO dihitung ulang, '
      + 'dan kalau sudah menyentuh buku besar jurnalnya dibalik. Tidak bisa dibatalkan.',
      { title: `Hapus penerimaan ${grn?.grn_number}?`, confirmText: 'Hapus penerimaan', danger: true },
    )
    if (!setuju) return
    setSaving(true)
    try {
      const r = await axiosInstance.delete(`/api/purchasing/grn/${id}`)
      toast.success(r.data?.message || 'Penerimaan dihapus')
      navigate('/app/purchasing/grn')
    } catch (err: any) {
      toast.error(err?.response?.data?.error || 'Gagal menghapus penerimaan')
    } finally {
      setSaving(false)
    }
  }

  const handleApprove = async () => {
    try {
      await axiosInstance.post(`/api/purchasing/grn/${id}/approve`);
      toast.success('GRN disetujui');
      fetchGRN();
    } catch (err: any) {
      toast.error(err?.response?.data?.error || 'Gagal approve GRN');
    }
  };

  if (loading) {
    return (
      <DetailSkeleton />
    );
  }

  if (!grn) return <div className="p-6 text-red-500">GRN tidak ditemukan</div>;

  const isEditable = grn.status !== 'approved';
  const statusCfg = STATUS_CONFIG[grn.status] || { label: grn.status, color: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200' };
  const qcCfg = grn.quality_status ? QC_CONFIG[grn.quality_status] : null;

  const totalReceived = grn.items.reduce((s: number, i: any) => s + i.quantity_received, 0);
  const totalAccepted = inspectItems.reduce((s, i) => s + (parseFloat(i.quantity_accepted) || 0), 0);
  const totalRejected = inspectItems.reduce((s, i) => s + (parseFloat(i.quantity_rejected) || 0), 0);
  const acceptRate = totalReceived > 0 ? (totalAccepted / totalReceived * 100).toFixed(1) : '0';

  return (
    <div className="max-w-5xl mx-auto px-4 py-6 space-y-5">
      {/* Header */}
      <div className="flex items-center flex-wrap justify-between gap-3">
        <div className="flex items-center gap-3">
          <Link to="/app/purchasing/grn" className="p-2 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg">
            <ArrowLeftIcon className="h-5 w-5" />
          </Link>
          <div>
            <div className="fn-label mb-1.5">PEMBELIAN · PENERIMAAN BARANG</div>
            <h1 className="fn-num text-[28px] font-semibold leading-tight tracking-tight text-gray-900 dark:text-white">{grn.grn_number}</h1>
<div className="my-2"><DocActions docType="grn" docId={grn.id} number={grn.grn_number} listPath="/app/purchasing/grn" /></div>
            <div className="flex items-center gap-2 mt-0.5">
              <span className={`px-2 py-0.5 rounded text-xs font-medium ${statusCfg.color}`}>
                {statusCfg.label}
              </span>
              {qcCfg && (
                <span className={`px-2 py-0.5 rounded text-xs font-medium border ${qcCfg.color}`}>
                  {qcCfg.label}
                </span>
              )}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          {isEditable && (
            <button
              onClick={handleAcceptAll}
              className="px-3 py-1.5 border border-green-300 text-green-700 rounded-lg text-sm hover:bg-green-50 dark:text-green-300"
            >
              ✅ Terima Semua
            </button>
          )}
          {isEditable && (
            <button
              onClick={handleInspect}
              disabled={saving}
              className="flex items-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 text-sm font-medium disabled:opacity-50"
            >
              {saving ? <ArrowPathIcon className="h-4 w-4 animate-spin" /> : <ShieldCheckIcon className="h-4 w-4" />}
              Simpan Inspeksi
            </button>
          )}
          <Link to={`/app/purchasing/grn/${grn.id}/edit`} className="px-3 py-1.5 border border-gray-300 text-gray-700 rounded-lg text-sm hover:bg-gray-50 dark:hover:bg-gray-700 dark:text-gray-200 dark:border-gray-600">Ubah</Link>
          {/* Sampai 2026-11-24 penerimaan yang salah catat tidak bisa dibuang sama
              sekali - tidak ada tombolnya, tidak ada endpoint-nya. Yang menolak
              penghapusan sekarang server (sudah difakturkan / stoknya sudah terpakai),
              jadi alasannya tersampaikan, bukan tombolnya yang disembunyikan. */}
          <button
            type="button"
            onClick={handleHapus}
            disabled={saving}
            className="px-3 py-1.5 border border-red-300 text-red-700 rounded-lg text-sm hover:bg-red-50 disabled:opacity-50 dark:border-red-800 dark:text-red-300 dark:hover:bg-red-900/20"
          >
            Hapus
          </button>
          <DocumentGenerateButton transactionType="grn" transactionId={grn.id} transactionNumber={grn.grn_number} label="Cetak" />
          <DocumentGenerateButton transactionType="grn" transactionId={grn.id} transactionNumber={grn.grn_number} label="Cetak + rincian batch" detail />
          {grn.status === 'approved' ? (
            <Link
              to={grn.po_id ? `/app/purchasing/invoices/new?po_id=${grn.po_id}` : `/app/purchasing/invoices/new?grn_id=${grn.id}`}
              className="flex items-center gap-2 px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-emerald-700 text-sm font-medium"
            >
              Buat Faktur Pembelian
            </Link>
          ) : (
            /* Tombolnya tetap kelihatan walau belum bisa ditekan: kalau disembunyikan,
               orang mengira faktur memang tidak bisa dibuat dari penerimaan. */
            <span
              className="flex cursor-not-allowed items-center gap-2 rounded-lg bg-gray-100 px-4 py-2 text-sm font-medium text-gray-400 dark:bg-gray-700 dark:text-gray-500"
              title="Faktur pembelian baru bisa dibuat setelah penerimaan ini disetujui"
            >
              Buat Faktur Pembelian
            </span>
          )}
          {grn.status === 'inspected' && (
            <button
              onClick={handleApprove}
              className="flex items-center gap-2 px-4 py-2 bg-green-600 text-white rounded-lg hover:bg-green-700 text-sm font-medium"
            >
              <CheckCircleIcon className="h-4 w-4" />
              Approve GRN
            </button>
          )}
        </div>
      </div>

      {/* Finance asked why a receipt cannot be deleted. Say it on the page instead of
          leaving them to guess, and point at the two documents that do undo it. */}
      {grn.status === 'approved' && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-900/20 dark:text-amber-100">
          <p className="font-medium">Penerimaan ini sudah disetujui - stok dan jurnalnya sudah terbentuk.</p>
          <p className="mt-1">
            Masih bisa <strong>Hapus</strong> selama stoknya belum terpakai dan belum difakturkan: stoknya ditarik lagi dan
            jurnalnya dibalik. Kalau sudah terpakai, pakai <strong>Ubah</strong> untuk membetulkan tanggal, nomor surat jalan,
            nomor faktur pemasok, sopir/kendaraan, catatan, nomor batch dan lot.
            Jumlah dan gudang terkunci - untuk mengurangi stok buat{' '}
            <Link to="/app/purchasing/returns/new" className="underline">Retur Pembelian</Link>{' '}
            (barang dikembalikan ke pemasok) atau{' '}
            <Link to="/app/warehouse/adjustments/new" className="underline">Penyesuaian Stok</Link>{' '}
            (salah hitung, barang tidak dikembalikan).
          </p>
        </div>
      )}

      {/* Info cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {[
          { label: 'No. PO', value: grn.po_id ? <Link to={`/app/purchasing/purchase-orders/${grn.po_id}`} className="text-blue-600 hover:underline dark:text-blue-400">{grn.po_number}</Link> : 'Tanpa PO' },
          { label: 'Pemasok', value: grn.supplier_name },
          { label: 'Tgl Terima', value: grn.receipt_date ? new Date(grn.receipt_date).toLocaleDateString('id-ID') : '—' },
          { label: 'Diterima oleh', value: grn.received_by_name || '—' },
        ].map(({ label, value }) => (
          <div key={label} className="bg-white dark:bg-gray-800 rounded-lg p-3 shadow-sm">
            <p className="text-xs text-gray-500 mb-0.5 dark:text-gray-400">{label}</p>
            <p className="text-sm font-medium text-gray-900 dark:text-white truncate">{value}</p>
          </div>
        ))}
      </div>

      {/* QC Summary bar */}
      {totalReceived > 0 && (
        <div className="bg-white dark:bg-gray-800 rounded-xl shadow p-4">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm font-medium text-gray-700 dark:text-gray-300">
              Ringkasan QC — {acceptRate}% diterima
            </span>
            <span className="text-xs text-gray-500 dark:text-gray-400">
              Diterima: <strong className="text-green-600 dark:text-green-400">{totalAccepted.toLocaleString('id-ID')}</strong> |
              Ditolak: <strong className="text-red-600 dark:text-red-400">{totalRejected.toLocaleString('id-ID')}</strong>
            </span>
          </div>
          <div className="h-2.5 bg-gray-100 dark:bg-gray-700 rounded-full overflow-hidden">
            <div
              className="h-full bg-green-500 rounded-full transition-all"
              style={{ width: `${acceptRate}%` }}
            />
          </div>
        </div>
      )}

      {/* Inspection table */}
      <div className="bg-white dark:bg-gray-800 rounded-xl shadow p-5 space-y-3">
        <h2 className="font-semibold text-gray-900 dark:text-white">
          🔍 Inspeksi Item
          {grn.inspected_by_name && (
            <span className="ml-2 text-xs font-normal text-gray-400">
              oleh {grn.inspected_by_name}
            </span>
          )}
        </h2>

        {/* Header */}
        <div className="overflow-x-auto">
          <div className={`${KOLOM_INSPEKSI} text-xs font-medium text-gray-500 uppercase px-2 dark:text-gray-400`}>
            <div>Item</div>
            <div className="text-right">Dipesan</div>
            <div className="text-right">Diterima</div>
            <div>Qty Diterima</div>
            <div>Qty Ditolak</div>
            <div>Alasan Penolakan</div>
          </div>
  
          <div className="space-y-2">
            {inspectItems.map((item, idx) => {
              const accepted = parseFloat(item.quantity_accepted) || 0;
              const rejected = parseFloat(item.quantity_rejected) || 0;
              const isPartial = rejected > 0 && accepted > 0;
              const isAllRejected = accepted === 0 && rejected > 0;
              const rowColor = isAllRejected
                ? 'bg-red-50 dark:bg-red-900/20'
                : isPartial
                ? 'bg-yellow-50 dark:bg-yellow-900/20'
                : 'bg-gray-50 dark:bg-gray-700';
  
              return (
                <div key={item.id} className={`${KOLOM_INSPEKSI} items-start p-2 rounded-lg ${rowColor}`}>
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-gray-800 dark:text-gray-200">{item.item_name}</p>
                    {item.master_name && item.master_name !== item.item_name && <p className="text-xs text-gray-400">{item.master_name}</p>}
                    {item.notes && <p className="text-xs text-gray-500 italic dark:text-gray-400">Ket: {item.notes}</p>}
                    {item.batch_number && (
                      <p className="text-xs text-gray-400">{item.status_batch ? 'Batch pemasok' : 'Batch'}: {item.batch_number}</p>
                    )}
                    {item.batch_internal && <p className="text-xs text-gray-500 dark:text-gray-400">Batch internal: {item.batch_internal}</p>}
                    {item.status_batch === 'menunggu' && <p className="text-xs text-amber-700 dark:text-amber-400">Terkunci, menunggu nomor batch internal dari QC</p>}
                    {item.expiry_date && (
                      <p className="text-xs text-gray-400">Exp: {item.expiry_date}</p>
                    )}
                    {/* Gudang tujuan barang ini - pertanyaan pertama orang gudang,
                        dan namanya membuka isi gudangnya. */}
                    {item.zone_name && (
                      <p className="text-xs text-gray-500 dark:text-gray-400">
                        Gudang:{' '}
                        {item.zone_id ? (
                          <Link to={`/app/warehouse/gudang/${item.zone_id}`} className="text-emerald-700 hover:underline dark:text-emerald-300">
                            {item.zone_name}
                          </Link>
                        ) : item.zone_name}
                        {item.location_code ? ` (${item.location_code})` : ''}
                      </p>
                    )}
                  </div>
                  <div className="text-right text-sm text-gray-500 dark:text-gray-400">
                    {item.quantity_ordered.toLocaleString('id-ID')}{' '}
                    <span className="text-xs text-gray-400">{item.uom}</span>
                  </div>
                  <div className="text-right text-sm font-medium text-gray-700 dark:text-gray-300">
                    {item.display_uom && item.display_uom !== item.uom
                      ? <>{Number(item.display_qty).toLocaleString('id-ID')}{' '}<span className="text-xs text-gray-400">{item.display_uom}</span>
                          <div className="text-xs font-normal text-gray-400">= {item.quantity_received.toLocaleString('id-ID')} {item.uom}</div></>
                      : <>{item.quantity_received.toLocaleString('id-ID')}{' '}<span className="text-xs text-gray-400">{item.uom}</span></>}
                  </div>
                  <div>
                    <NumberInput
                      value={item.quantity_accepted}
                      onChange={(e) => updateItem(idx, 'quantity_accepted', e.target.value)}
                      disabled={!isEditable}
                      min={0}
                      max={item.quantity_received}
                      step="any"
                      className="w-full px-2 py-1 border border-gray-300 dark:border-gray-600 rounded text-sm dark:bg-gray-800 dark:text-white disabled:bg-gray-100 disabled:text-gray-500 focus:ring-1 focus:ring-green-500"
                    />
                  </div>
                  <div>
                    <NumberInput
                      value={item.quantity_rejected}
                      onChange={(e) => updateItem(idx, 'quantity_rejected', e.target.value)}
                      disabled={!isEditable}
                      min={0}
                      max={item.quantity_received}
                      step="any"
                      className="w-full px-2 py-1 border border-gray-300 dark:border-gray-600 rounded text-sm dark:bg-gray-800 dark:text-white disabled:bg-gray-100 disabled:text-gray-500 focus:ring-1 focus:ring-red-500"
                    />
                  </div>
                  <div className="min-w-0">
                    {isEditable && Math.abs(item.quantity_received - accepted - rejected) > 0.001 && (
                      <p className="mb-1 text-xs text-amber-600 dark:text-amber-400">
                        {item.quantity_received - accepted - rejected > 0
                          ? `Belum dialokasikan: ${(item.quantity_received - accepted - rejected).toLocaleString('id-ID')} ${item.uom} (isi Qty Ditolak bila memang ditolak)`
                          : `Melebihi jumlah diterima ${(accepted + rejected - item.quantity_received).toLocaleString('id-ID')} ${item.uom}; jumlah diterima ikut disesuaikan`}
                      </p>
                    )}
                    <input
                      type="text"
                      value={item.rejection_reason}
                      onChange={(e) => updateItem(idx, 'rejection_reason', e.target.value)}
                      disabled={!isEditable || rejected === 0}
                      placeholder={rejected > 0 ? 'Alasan...' : '—'}
                      className="w-full px-2 py-1 border border-gray-300 dark:border-gray-600 rounded text-sm dark:bg-gray-800 dark:text-white disabled:bg-transparent disabled:border-transparent"
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {isEditable && (
          <div className="pt-3 border-t border-gray-100 dark:border-gray-700">
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              Catatan Inspeksi
            </label>
            <textarea
              value={inspectNotes}
              onChange={(e) => setInspectNotes(e.target.value)}
              rows={2}
              placeholder="Catatan umum hasil inspeksi..."
              className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm dark:bg-gray-700 dark:text-white"
            />
          </div>
        )}

        {grn.notes && (
          <div className="pt-2 text-xs text-gray-500 whitespace-pre-line dark:text-gray-400">{grn.notes}</div>
        )}
      </div>
      <AttachmentsPanel entityType="grn" entityId={id} />
      <RiwayatPanel table="goods_received_notes" id={id} />
    </div>
  );
}
