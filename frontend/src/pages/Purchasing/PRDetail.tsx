import DocumentGenerateButton from '../../components/DocumentGenerateButton'
import RiwayatPanel from '../../components/RiwayatPanel'
import AttachmentsPanel from '../../components/AttachmentsPanel'
import { useState, useEffect } from 'react';
import { Link, useParams, useNavigate } from 'react-router-dom';
import { useAppSelector } from '../../hooks/redux';
import axiosInstance from '../../utils/axiosConfig';
import AccessibleModal from '../../components/ui/AccessibleModal';
import { confirmDialog } from '../../components/ui/ConfirmDialog';
import { toast } from 'react-hot-toast';
import {
  ArrowLeftIcon, PencilSquareIcon, ArrowPathIcon, CubeIcon,
  ArrowTopRightOnSquareIcon, CheckCircleIcon, XCircleIcon, ClockIcon,
} from '@heroicons/react/24/outline';
import { formatRupiah, formatCurrencyAmount } from '../../utils/currencyUtils';

import { DetailSkeleton } from '../../components/ui/Skeleton';
const STEP_STATUS_CONFIG: Record<string, { label: string; color: string; icon: any }> = {
  pending:  { label: 'Menunggu', color: 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300', icon: ClockIcon },
  approved: { label: 'Disetujui', color: 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300', icon: CheckCircleIcon },
  rejected: { label: 'Ditolak', color: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300', icon: XCircleIcon },
};

const STATUS_CONFIG: Record<string, { label: string; color: string }> = {
  draft:     { label: 'Draft',      color: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200' },
  submitted: { label: 'Diajukan',   color: 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300' },
  approved:  { label: 'Disetujui',  color: 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300' },
  rejected:  { label: 'Ditolak',    color: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300' },
  converted: { label: 'Jadi PO',    color: 'bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-300' },
};

export default function PRDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const me = useAppSelector((st: any) => st.auth?.user);
  const [submitting, setSubmitting] = useState(false);
  const [pr, setPr] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  // Drill-down modal: material stock detail
  const [materialModal, setMaterialModal] = useState<{ open: boolean; loading: boolean; data: any; itemName: string }>({
    open: false, loading: false, data: null, itemName: '',
  });

  // Drill-down modal: approval step detail
  const [stepModal, setStepModal] = useState<{ open: boolean; step: any }>({ open: false, step: null });
  const [actingLevel, setActingLevel] = useState<number | null>(null);
  const [rejectReason, setRejectReason] = useState('');
  const [showRejectFor, setShowRejectFor] = useState<number | null>(null);

  const fetchPr = () => {
    setLoading(true);
    return axiosInstance.get(`/api/purchasing/purchase-requisitions/${id}`)
      .then(r => setPr(r.data))
      .finally(() => setLoading(false));
  };

  useEffect(() => { fetchPr(); }, [id]);

  const submitPr = async () => {
    setSubmitting(true);
    try {
      const r = await axiosInstance.post(`/api/purchasing/purchase-requisitions/${id}/submit`);
      toast.success(r.data?.message || 'PR diajukan');
      await fetchPr();
    } catch (err: any) {
      toast.error(err?.response?.data?.error || 'Gagal mengajukan PR');
    } finally { setSubmitting(false); }
  };

  // Tombol Hapus sebelumnya TIDAK ADA sama sekali di layar PR - PR otomatis
  // dari kekurangan bahan SO jadi buntu: tidak bisa diedit (sudah dibetulkan
  // 2026-12-02) dan tidak bisa dibuang (2026-12-08).
  const hapusPr = async () => {
    const ya = await confirmDialog(
      `Hapus ${pr.pr_number}? Permintaan pembelian ini dan isinya akan hilang permanen.`,
      { confirmText: 'Hapus', danger: true },
    );
    if (!ya) return;
    setSubmitting(true);
    try {
      const r = await axiosInstance.delete(`/api/purchasing/purchase-requisitions/${id}`);
      toast.success(r.data?.message || 'PR dihapus');
      navigate('/app/purchasing/requisitions');
    } catch (err: any) {
      toast.error(err?.response?.data?.error || 'Gagal menghapus PR');
    } finally { setSubmitting(false); }
  };

  const actOnStep = async (level: number, action: 'approve' | 'reject', reason?: string) => {
    setActingLevel(level);
    try {
      await axiosInstance.post(`/api/purchasing/purchase-requisitions/${id}/approval-steps/${level}/action`, {
        action,
        rejection_reason: reason,
      });
      toast.success(action === 'approve' ? `Level ${level} disetujui` : `PR ditolak pada level ${level}`);
      setShowRejectFor(null);
      setRejectReason('');
      await fetchPr();
    } catch (err: any) {
      toast.error(err?.response?.data?.error || 'Gagal memproses approval');
    } finally {
      setActingLevel(null);
    }
  };

  const openMaterialDrillDown = async (item: any) => {
    if (!item.material_id) return; // drill-down only meaningful for real material master data
    setMaterialModal({ open: true, loading: true, data: null, itemName: item.item_name });
    try {
      const res = await axiosInstance.get(`/api/materials/${item.material_id}/inventory`);
      setMaterialModal({ open: true, loading: false, data: res.data, itemName: item.item_name });
    } catch {
      setMaterialModal({ open: true, loading: false, data: null, itemName: item.item_name });
    }
  };

  const statusCfg = pr ? (STATUS_CONFIG[pr.status] || { label: pr.status, color: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200' }) : null;

  if (loading) {
    return (
      <DetailSkeleton />
    );
  }

  if (!pr) {
    return <div className="p-6 text-center text-gray-500 dark:text-gray-400">Purchase Requisition tidak ditemukan.</div>;
  }

  return (
    <div className="max-w-5xl mx-auto px-4 py-6 space-y-6">
      {/* Header */}
      <div className="flex items-center flex-wrap justify-between gap-3">
        <div className="flex items-center gap-3 flex-wrap">
          <Link to="/app/purchasing/requisitions" className="p-2 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg">
            <ArrowLeftIcon className="h-5 w-5" />
          </Link>
          <div>
            <div className="fn-label mb-1.5">PEMBELIAN · PERMINTAAN PEMBELIAN</div>
            <h1 className="fn-num text-[28px] font-semibold leading-tight tracking-tight text-gray-900 dark:text-white">{pr.pr_number}</h1>
            <div className="flex items-center gap-2 mt-0.5">
              <span className={`px-2 py-0.5 rounded text-xs font-medium ${statusCfg?.color}`}>{statusCfg?.label}</span>
              {pr.converted_po_number && (
                <Link
                  to={`/app/purchasing/purchase-orders/${pr.converted_to_po_id}`}
                  className="text-xs text-purple-600 hover:underline flex items-center gap-0.5 dark:text-purple-400"
                >
                  &rarr; {pr.converted_po_number} <ArrowTopRightOnSquareIcon className="h-3 w-3" />
                </Link>
              )}
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
        <DocumentGenerateButton transactionType="purchase_requisition" transactionId={pr.id} transactionNumber={pr.pr_number} label="Cetak Bon" />
        {pr.status === 'draft' && (
          <button type="button" onClick={submitPr} disabled={submitting} className="flex items-center gap-2 px-4 py-2 bg-green-600 text-white rounded-lg hover:bg-green-700 text-sm font-medium disabled:opacity-50">
            {submitting ? 'Mengajukan...' : 'Ajukan'}
          </button>
        )}
        {pr.status === 'approved' && !pr.converted_to_po_id && (
          <button type="button" onClick={() => navigate(`/app/purchasing/requisitions/${id}/edit?buatpo=1`)} className="flex items-center gap-2 px-4 py-2 bg-purple-600 text-white rounded-lg hover:bg-purple-700 text-sm font-medium">
            Buat PO
          </button>
        )}
        {/* Dulu hanya draft. PR yang dibuat otomatis dari kekurangan bahan SO
            lahir berstatus 'submitted', jadi qty/supplier/harganya tidak bisa
            dibetulkan sama sekali (2026-12-02). Sekarang backend mengizinkan
            selama belum ada approval yang disetujui, dan mengembalikannya ke
            draft begitu diedit - jadi tombolnya ikut aturan itu. */}
        {pr.bisa_dihapus && (
          <button
            type="button"
            onClick={hapusPr}
            disabled={submitting}
            className="flex items-center gap-2 px-4 py-2 border border-red-300 text-red-700 rounded-lg hover:bg-red-50 text-sm font-medium disabled:opacity-50 dark:border-red-800 dark:text-red-300 dark:hover:bg-red-900/20"
          >
            Hapus
          </button>
        )}
        {pr.bisa_diedit && (
          <Link
            to={`/app/purchasing/requisitions/${id}/edit`}
            className="flex items-center gap-2 px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-emerald-700 text-sm font-medium"
            title={pr.edit_mengembalikan_ke_draft
              ? 'PR akan dikembalikan ke draft dan perlu diajukan ulang untuk approval'
              : undefined}
          >
            <PencilSquareIcon className="h-4 w-4" /> Edit
          </Link>
        )}
        </div>
      </div>

      {pr.bisa_diedit && pr.edit_mengembalikan_ke_draft && (
        <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 text-sm text-amber-800 dark:bg-amber-900/20 dark:text-amber-200 dark:border-amber-800">
          PR ini sudah diajukan tapi belum disetujui. Kalau diedit, statusnya kembali ke draft dan
          perlu diajukan ulang.
        </div>
      )}

      {pr.status === 'rejected' && pr.rejection_reason && (
        <div className="bg-red-50 border border-red-200 rounded-lg p-3 text-sm text-red-700 dark:bg-red-900/20 dark:text-red-300 dark:border-red-800">
          <strong>Alasan Penolakan:</strong> {pr.rejection_reason}
        </div>
      )}

      {/* Informasi Umum */}
      <div className="bg-white dark:bg-gray-800 rounded-2xl shadow-md p-5">
        <h2 className="text-base font-bold text-gray-900 dark:text-white mb-4">Informasi Umum</h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-x-6 gap-y-3 text-sm">
          {pr.sales_order_id && (
            <div className="md:col-span-2 flex items-center gap-2">
              <span className="text-xs text-gray-400">Dibuat otomatis dari kekurangan bahan baku</span>
              <Link
                to={`/app/sales/orders/${pr.sales_order_id}`}
                className="text-sm font-medium text-blue-600 hover:text-blue-700 underline dark:text-blue-400"
              >
                {pr.sales_order_number || `SO #${pr.sales_order_id}`}
              </Link>
            </div>
          )}
          <InfoRow label="Diajukan oleh" value={pr.requester_name || '-'} />
          <InfoRow label="Departemen" value={pr.department || '-'} />
          <InfoRow label="Tanggal Pengajuan" value={pr.request_date || '-'} />
          <InfoRow label="Tanggal Dibutuhkan" value={pr.required_date || '-'} />
          <InfoRow label="Prioritas" value={pr.priority} />
          <InfoRow label="Tujuan/Keperluan" value={pr.purpose || '-'} />
          {pr.approver_name && (
            <>
              <InfoRow label="Disetujui oleh" value={pr.approver_name} />
              <InfoRow label="Tanggal Disetujui" value={pr.approved_at ? new Date(pr.approved_at).toLocaleString('id-ID') : '-'} />
            </>
          )}
        </div>
        {pr.notes && (
          <div className="mt-4 pt-4 border-t border-gray-100 dark:border-gray-700">
            <p className="text-xs text-gray-400 mb-1">Catatan</p>
            <p className="text-sm text-gray-700 dark:text-gray-300">{pr.notes}</p>
          </div>
        )}
      </div>

      {/* Approval Berjenjang - hanya muncul untuk PR dengan nilai di atas
          batas auto-approve (punya PRApproval rows). Tiap baris bisa
          diklik untuk drill-down detail (siapa, kapan, komentar). */}
      {pr.approval_steps && pr.approval_steps.length > 0 && (
        <div className="bg-white dark:bg-gray-800 rounded-2xl shadow-md p-5">
          <h2 className="text-base font-bold text-gray-900 dark:text-white mb-4">Approval Berjenjang</h2>
          <div className="space-y-2">
            {pr.approval_steps.map((step: any, idx: number) => {
              const cfg = STEP_STATUS_CONFIG[step.status] || STEP_STATUS_CONFIG.pending;
              const StepIcon = cfg.icon;
              const priorApproved = pr.approval_steps.slice(0, idx).every((s: any) => s.status === 'approved');
              const mine = !step.assigned_user_id || !me || me.is_super_admin || me.id === step.assigned_user_id;
              const isActionable = step.status === 'pending' && priorApproved && mine;
              return (
                <div key={step.id} className="border border-gray-100 dark:border-gray-700 rounded-xl overflow-hidden">
                  <div
                    onClick={() => setStepModal({ open: true, step })}
                    className="flex items-center justify-between p-3 cursor-pointer hover:bg-gray-50 dark:hover:bg-gray-700/40"
                    title="Klik untuk lihat detail"
                  >
                    <div className="flex items-center gap-3">
                      <span className="w-7 h-7 rounded-full bg-gray-100 dark:bg-gray-700 flex items-center justify-center text-xs font-bold text-gray-600 dark:text-gray-300">
                        {step.approval_level}
                      </span>
                      <div>
                        <p className="text-sm font-medium text-gray-900 dark:text-white">{step.assigned_user_name ? `${step.kind === 'mengetahui' ? 'Mengetahui' : 'Menyetujui'}: ${step.assigned_user_name}` : (step.required_role_name || `Role #${step.required_role_id}`)}</p>
                        {step.approver_name && (
                          <p className="text-xs text-gray-400">{step.approver_name} &middot; {step.approved_at ? new Date(step.approved_at).toLocaleString('id-ID') : ''}</p>
                        )}
                      </div>
                    </div>
                    <span className={`flex items-center gap-1 px-2 py-0.5 rounded text-xs font-medium ${cfg.color}`}>
                      <StepIcon className="h-3.5 w-3.5" /> {cfg.label}
                    </span>
                  </div>
                  {isActionable && (
                    <div className="border-t border-gray-100 dark:border-gray-700 p-3 bg-gray-50 dark:bg-gray-700/20">
                      {showRejectFor === step.approval_level ? (
                        <div className="space-y-2">
                          <textarea
                            value={rejectReason}
                            onChange={(e) => setRejectReason(e.target.value)}
                            placeholder="Alasan penolakan..."
                            className="w-full text-sm border border-gray-200 dark:border-gray-600 rounded-lg p-2 bg-white dark:bg-gray-800"
                            rows={2}
                          />
                          <div className="flex gap-2 flex-wrap">
                            <button
                              onClick={() => actOnStep(step.approval_level, 'reject', rejectReason)}
                              disabled={actingLevel === step.approval_level}
                              className="px-3 py-1.5 bg-red-600 text-white rounded-lg text-xs font-medium hover:bg-red-700 disabled:opacity-50"
                            >
                              Konfirmasi Tolak
                            </button>
                            <button
                              onClick={() => { setShowRejectFor(null); setRejectReason(''); }}
                              className="px-3 py-1.5 border border-gray-200 dark:border-gray-600 rounded-lg text-xs font-medium"
                            >
                              Batal
                            </button>
                          </div>
                        </div>
                      ) : (
                        <div className="flex gap-2 flex-wrap">
                          <button
                            onClick={() => actOnStep(step.approval_level, 'approve')}
                            disabled={actingLevel === step.approval_level}
                            className="px-3 py-1.5 bg-primary-600 text-white rounded-lg text-xs font-medium hover:bg-emerald-700 disabled:opacity-50"
                          >
                            {actingLevel === step.approval_level ? 'Memproses...' : 'Setujui'}
                          </button>
                          <button
                            onClick={() => setShowRejectFor(step.approval_level)}
                            disabled={actingLevel === step.approval_level}
                            className="px-3 py-1.5 border border-red-200 text-red-600 rounded-lg text-xs font-medium hover:bg-red-50 dark:text-red-400 dark:border-red-800"
                          >
                            Tolak
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Items */}
      <div className="bg-white dark:bg-gray-800 rounded-2xl shadow-md p-5">
        <h2 className="text-base font-bold text-gray-900 dark:text-white mb-4">Daftar Item</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-gray-500 dark:text-gray-400 border-b border-gray-200 dark:border-gray-700">
                <th className="pb-2 pr-3">Nama Item</th>
                <th className="pb-2 pr-3">Kode</th>
                <th className="pb-2 pr-3 text-right">Qty</th>
                <th className="pb-2 pr-3">Satuan</th>
                <th className="pb-2 pr-3 text-right">Harga Est.</th>
                <th className="pb-2 pr-3">Saran Pemasok</th>
                <th className="pb-2 pr-3">PO</th>
                <th className="pb-2 text-right">Total Est.</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {pr.items.map((item: any) => (
                <tr
                  key={item.id}
                  onClick={() => openMaterialDrillDown(item)}
                  className={item.material_id ? 'cursor-pointer hover:bg-emerald-50 dark:hover:bg-emerald-900/10' : ''}
                  title={item.material_id ? 'Klik untuk lihat stok bahan ini' : undefined}
                >
                  <td className="py-2 pr-3 font-medium text-gray-900 dark:text-white">
                    <span className="flex items-center gap-1.5">
                      {item.material_id && <CubeIcon className="h-3.5 w-3.5 text-primary-600 flex-shrink-0 dark:text-primary-400" />}
                      {item.item_name}
                    </span>
                  </td>
                  <td className="py-2 pr-3 text-gray-500 dark:text-gray-400">{item.item_code || '-'}</td>
                  <td className="py-2 pr-3 text-right tabular-nums">{item.quantity.toLocaleString('id-ID')}</td>
                  <td className="py-2 pr-3 text-gray-500 dark:text-gray-400">{item.uom}</td>
                  <td className="py-2 pr-3 text-right tabular-nums">{item.estimated_unit_price ? formatCurrencyAmount(item.estimated_unit_price, pr.currency) : '-'}</td>
                  <td className="py-2 pr-3 text-gray-500 dark:text-gray-400">{item.preferred_supplier_name || '-'}</td>
                  <td className="py-2 pr-3">
                    {item.converted_po_number ? (
                      <Link
                        to={`/app/purchasing/purchase-orders/${item.converted_to_po_id}`}
                        onClick={(e) => e.stopPropagation()}
                        className="text-emerald-600 dark:text-emerald-400 hover:underline inline-flex items-center gap-1"
                      >
                        {item.converted_po_number} <ArrowTopRightOnSquareIcon className="h-3 w-3" />
                      </Link>
                    ) : '-'}
                  </td>
                  <td className="py-2 text-right tabular-nums font-medium">{item.estimated_total ? formatCurrencyAmount(item.estimated_total, pr.currency) : '-'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="flex justify-end pt-3 mt-3 border-t border-gray-100 dark:border-gray-700">
          <p className="text-sm font-bold text-gray-900 dark:text-white">
            Total Estimasi: {pr.currency && pr.currency !== 'IDR' ? `${pr.currency} ${Number(pr.total_estimated).toLocaleString('id-ID', { maximumFractionDigits: 2 })} (≈ ${formatRupiah(pr.total_estimated_idr)}, kurs ${Number(pr.exchange_rate || 0).toLocaleString('id-ID')})` : formatRupiah(pr.total_estimated)}
          </p>
        </div>
      </div>

      {/* Drill-down modal: material stock */}
      <AccessibleModal
        isOpen={materialModal.open}
        onClose={() => setMaterialModal(m => ({ ...m, open: false }))}
        title={`Stok - ${materialModal.itemName}`}
        description="Data stok real per lokasi/batch gudang untuk bahan ini"
        size="lg"
      >
        {materialModal.loading ? (
          <div className="flex justify-center py-8 text-gray-400"><ArrowPathIcon className="h-5 w-5 animate-spin" /></div>
        ) : !materialModal.data ? (
          <p className="text-sm text-gray-500 text-center py-6 dark:text-gray-400">Gagal memuat data stok.</p>
        ) : materialModal.data.locations?.length === 0 ? (
          <p className="text-sm text-gray-500 text-center py-6 dark:text-gray-400">Belum ada stok untuk bahan ini di gudang.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-gray-500 border-b border-gray-200 dark:border-gray-700 dark:text-gray-400">
                  <th className="pb-2 pr-3">Lokasi</th>
                  <th className="pb-2 pr-3">No. Batch</th>
                  <th className="pb-2 pr-3 text-right">Qty Tersedia</th>
                  <th className="pb-2 text-right">Qty Reserved</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {materialModal.data.locations.map((loc: any) => (
                  <tr key={loc.inventory_id}>
                    <td className="py-2 pr-3">{loc.location_code || '-'}</td>
                    <td className="py-2 pr-3 text-gray-500 dark:text-gray-400">{loc.batch_number || '-'}</td>
                    <td className="py-2 pr-3 text-right tabular-nums">{loc.quantity_available.toLocaleString('id-ID')}</td>
                    <td className="py-2 text-right tabular-nums">{loc.quantity_reserved.toLocaleString('id-ID')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </AccessibleModal>

      {/* Drill-down modal: approval step detail */}
      <AccessibleModal
        isOpen={stepModal.open}
        onClose={() => setStepModal({ open: false, step: null })}
        title={stepModal.step ? `Detail Approval Level ${stepModal.step.approval_level}` : 'Detail Approval'}
        description="Rincian status approval berjenjang untuk PR ini"
        size="md"
      >
        {stepModal.step && (
          <div className="space-y-3 text-sm">
            <DetailRow label="Level" value={String(stepModal.step.approval_level)} />
            <DetailRow label={stepModal.step.assigned_user_name ? 'Penyetuju' : 'Role yang Dibutuhkan'} value={stepModal.step.assigned_user_name || stepModal.step.required_role_name || `Role #${stepModal.step.required_role_id}`} />
            <DetailRow
              label="Status"
              value={(STEP_STATUS_CONFIG[stepModal.step.status] || STEP_STATUS_CONFIG.pending).label}
            />
            <DetailRow label="Diproses oleh" value={stepModal.step.approver_name || '-'} />
            <DetailRow
              label="Tanggal Diproses"
              value={stepModal.step.approved_at ? new Date(stepModal.step.approved_at).toLocaleString('id-ID') : '-'}
            />
            <DetailRow label="Komentar" value={stepModal.step.comments || '-'} />
          </div>
        )}
      </AccessibleModal>
      <AttachmentsPanel entityType="purchase_request" entityId={id} />
      <RiwayatPanel table="purchase_requisitions" id={id} />
    </div>
  );
}

function DetailRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-4 py-1.5 border-b border-gray-100 dark:border-gray-700 last:border-0">
      <span className="text-gray-400">{label}</span>
      <span className="text-gray-900 dark:text-white font-medium text-right">{value}</span>
    </div>
  );
}

function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="text-xs text-gray-400 dark:text-gray-500">{label}</p>
      <p className="text-gray-900 dark:text-white capitalize">{value}</p>
    </div>
  );
}
