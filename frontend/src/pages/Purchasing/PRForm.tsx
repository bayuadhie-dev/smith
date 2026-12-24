import { PendingAttachments, uploadAttachments } from '../../components/AttachmentsPanel'
import { useDraftState, useClearTabDrafts } from '../../workspace/drafts'
import { useState, useEffect, useRef } from 'react';
import { reloadList, useItemsChanged } from '../../utils/itemsChanged';
import { Link, useParams, useNavigate, useSearchParams } from 'react-router-dom';
import axiosInstance from '../../utils/axiosConfig';
import {
  ArrowLeftIcon, PlusIcon, TrashIcon, PaperAirplaneIcon,
  CheckIcon, XMarkIcon, ArrowPathIcon, DocumentCheckIcon,
} from '@heroicons/react/24/outline';
import toast from 'react-hot-toast';
import NumberInput from '../../components/ui/NumberInput'

import { DetailSkeleton } from '../../components/ui/Skeleton'
const STATUS_CONFIG: Record<string, { label: string; color: string }> = {
  draft:     { label: 'Draft',      color: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200' },
  submitted: { label: 'Diajukan',   color: 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300' },
  approved:  { label: 'Disetujui',  color: 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300' },
  rejected:  { label: 'Ditolak',    color: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300' },
  converted: { label: 'Jadi PO',    color: 'bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-300' },
};

interface PRItem {
  id?: number;
  item_name: string;
  item_code: string;
  quantity: string;
  uom: string;
  estimated_unit_price: string;
  estimated_total: number;
  preferred_supplier_id: string;
  preferred_supplier_name: string;
  notes: string;
}

const emptyItem = (): PRItem => ({
  item_name: '', item_code: '', quantity: '', uom: 'kg',
  estimated_unit_price: '', estimated_total: 0,
  preferred_supplier_id: '', preferred_supplier_name: '', notes: '',
});

export default function PRForm() {
  const { id } = useParams<{ id: string }>();
  const isNew = !id || id === 'new';
  const navigate = useNavigate();
  const [attFiles, setAttFiles] = useState<File[]>([])
  const clearDrafts = useClearTabDrafts()

  const [pr, setPr] = useState<any>(null);
  const [loading, setLoading] = useState(!isNew);
  const [saving, setSaving] = useState(false);
  const [suppliers, setSuppliers] = useState<any[]>([]);

  const [formData, setFormData] = useDraftState('formData', {
    department: '',
    required_date: '',
    purpose: '',
    priority: 'normal',
    currency: 'IDR',
    notes: '',
  }, isNew);
  const [rate, setRate] = useState<number | null>(1);
  const [rateErr, setRateErr] = useState(false);
  useEffect(() => {
    if (formData.currency === 'IDR') { setRate(1); setRateErr(false); return; }
    setRate(null); setRateErr(false);
    axiosInstance.get('/api/purchasing/exchange-rate', { params: { currency: formData.currency } })
      .then((r) => { if (r.data?.rate) setRate(Number(r.data.rate)); else setRateErr(true); })
      .catch(() => setRateErr(true));
  }, [formData.currency]);
  const [items, setItems] = useDraftState<PRItem[]>('items', [emptyItem()], isNew);

  // For convert-to-PO modal
  const [showConvertModal, setShowConvertModal] = useState(false);
  const [searchParams] = useSearchParams();
  useEffect(() => { if (searchParams.get('buatpo') === '1' && pr?.status === 'approved') setShowConvertModal(true); }, [pr?.status]);
  const [convertSupplierId, setConvertSupplierId] = useState('');
  const [newSup, setNewSup] = useState<{ name: string; currency: string; terms: string } | null>(null);
  const [savingSup, setSavingSup] = useState(false);
  const createSupplier = async () => {
    if (!newSup || !newSup.name.trim()) { toast.error('Nama pemasok wajib diisi'); return; }
    setSavingSup(true);
    try {
      const r = await axiosInstance.post('/api/purchasing/suppliers', { name: newSup.name.trim(), currency: newSup.currency, payment_terms: newSup.terms || undefined });
      const sup = r.data?.supplier || r.data
      const sid = sup?.id ?? r.data?.supplier_id
      const list = await axiosInstance.get('/api/purchasing/suppliers?per_page=500')
      setSuppliers(list.data.suppliers || [])
      if (sid) setConvertSupplierId(String(sid))
      setNewSup(null)
      toast.success('Pemasok baru dibuat')
    } catch (e: any) {
      toast.error(e?.response?.data?.error || 'Gagal membuat pemasok')
    } finally { setSavingSup(false) }
  };

  // For approve/reject modal
  const [showApproveModal, setShowApproveModal] = useState(false);
  const [approveAction, setApproveAction] = useState<'approve' | 'reject'>('approve');
  const [rejectionReason, setRejectionReason] = useState('');

  useEffect(() => {
    axiosInstance.get('/api/purchasing/suppliers?per_page=500')
      .then(r => setSuppliers(r.data.suppliers || []))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!isNew) {
      setLoading(true);
      axiosInstance.get(`/api/purchasing/purchase-requisitions/${id}`)
        .then(r => {
          const data = r.data;
          setPr(data);
          setFormData({
            department: data.department || '',
            required_date: data.required_date || '',
            purpose: data.purpose || '',
            priority: data.priority || 'normal',
            currency: data.currency || 'IDR',
            notes: data.notes || '',
          });
          setItems(data.items.length > 0 ? data.items.map((i: any) => ({
            id: i.id,
            item_name: i.item_name,
            item_code: i.item_code || '',
            quantity: String(i.quantity),
            uom: i.uom,
            estimated_unit_price: i.estimated_unit_price ? String(i.estimated_unit_price) : '',
            estimated_total: i.estimated_total || 0,
            preferred_supplier_id: i.preferred_supplier_id ? String(i.preferred_supplier_id) : '',
            preferred_supplier_name: i.preferred_supplier_id ? '' : (i.preferred_supplier_name || ''),
            notes: i.notes || '',
          })) : [emptyItem()]);
        })
        .catch(() => toast.error('Gagal memuat data PR'))
        .finally(() => setLoading(false));
    }
  }, [id]);

  const calcTotal = (qty: string, price: string) =>
    (parseFloat(qty) || 0) * (parseFloat(price) || 0);

  const [materials, setMaterials] = useState<any[]>([]);
  const [uomOpts, setUomOpts] = useState<Record<string, string[]>>({});
  const uomLoading = useRef<Set<string>>(new Set());
  useEffect(() => {
    axiosInstance.get('/api/materials/', { params: { per_page: 2000 } })
      .then((r) => setMaterials((r.data.materials || []).filter((m: any) => m.is_active !== false)))
      .catch(() => setMaterials([]));
  }, []);
  // Items added while this form is open can be picked right away.
  useItemsChanged(() => reloadList('/api/materials/?per_page=2000', (d) => setMaterials((d.materials || []).filter((m: any) => m.is_active !== false))));

  const materialOf = (it: { item_code: string; item_name: string }) =>
    materials.find((m) => it.item_code && m.code === it.item_code) ||
    materials.find((m) => it.item_name.trim() && m.name.toLowerCase() === it.item_name.trim().toLowerCase());
  const matIds = items.map((it) => materialOf(it)?.id).filter(Boolean).join(',');
  useEffect(() => {
    items.forEach((it) => {
      const m = materialOf(it);
      if (!m || uomOpts[m.id] || uomLoading.current.has(String(m.id))) return;
      uomLoading.current.add(String(m.id));
      axiosInstance.get('/api/purchasing/uom-options', { params: { material_id: m.id } })
        .then((r) => setUomOpts((o) => ({ ...o, [m.id]: (r.data.options || []).map((x: any) => x.code) })))
        .catch(() => setUomOpts((o) => ({ ...o, [m.id]: [] })));
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [matIds, materials.length]);

  const updateItem = (idx: number, field: keyof PRItem, value: string) => {
    setItems(prev => prev.map((item, i) => {
      if (i !== idx) return item;
      const updated = { ...item, [field]: value };
      if (field === 'item_name') {
        const m = materials.find((x) => x.name.toLowerCase() === value.trim().toLowerCase());
        if (m) { updated.item_code = m.code; updated.uom = m.unit_of_measure || m.primary_uom || updated.uom; }
      }
      updated.estimated_total = calcTotal(
        field === 'quantity' ? value : updated.quantity,
        field === 'estimated_unit_price' ? value : updated.estimated_unit_price,
      );
      return updated;
    }));
  };

  const handleSave = async () => {
    if (items.filter(i => i.item_name.trim()).length === 0) {
      toast.error('Tambahkan minimal 1 item');
      return;
    }
    setSaving(true);
    try {
      const payload = {
        ...formData,
        request_date: new Date().toISOString().split('T')[0],
        items: items
          .filter(i => i.item_name.trim())
          .map(i => ({
            ...i,
            quantity: parseFloat(i.quantity) || 0,
            estimated_unit_price: parseFloat(i.estimated_unit_price) || null,
            preferred_supplier_id: parseInt(i.preferred_supplier_id) || null,
            preferred_supplier_name: i.preferred_supplier_name || null,
          })),
      };
      if (isNew) {
        const res = await axiosInstance.post('/api/purchasing/purchase-requisitions', payload);
        await uploadAttachments('purchase_request', res.data.id, attFiles);
        toast.success('PR berhasil dibuat');
        clearDrafts()
        navigate(`/app/purchasing/requisitions/${res.data.id}`);
      } else {
        await axiosInstance.put(`/api/purchasing/purchase-requisitions/${id}`, payload);
        await uploadAttachments('purchase_request', id, attFiles);
        toast.success('PR berhasil disimpan');
        navigate(0);
      }
    } catch (err: any) {
      toast.error(err?.response?.data?.error || 'Gagal menyimpan PR');
    } finally {
      setSaving(false);
    }
  };

  const handleSubmit = async () => {
    try {
      const r = await axiosInstance.post(`/api/purchasing/purchase-requisitions/${id}/submit`);
      toast.success(r.data?.message || 'PR berhasil diajukan untuk approval');
      navigate(0);
    } catch (err: any) {
      toast.error(err?.response?.data?.error || 'Gagal mengajukan PR');
    }
  };

  const handleApprove = async () => {
    try {
      await axiosInstance.post(`/api/purchasing/purchase-requisitions/${id}/approve`, {
        action: approveAction,
        rejection_reason: rejectionReason,
      });
      toast.success(approveAction === 'approve' ? 'PR disetujui' : 'PR ditolak');
      setShowApproveModal(false);
      navigate(0);
    } catch (err: any) {
      toast.error(err?.response?.data?.error || 'Gagal');
    }
  };

  // Items whose own preferred_supplier_id (set per-line in the form above)
  // already resolves a supplier - these don't need the modal's fallback
  // picker at all. Only items with NEITHER a preferred supplier NOR the
  // modal's fallback selected block the conversion.
  const itemsMissingSupplier = items.filter((i) => i.id && !i.preferred_supplier_id && !convertSupplierId);
  const distinctPreferredSuppliers = Array.from(
    new Set(items.filter((i) => i.id && i.preferred_supplier_id).map((i) => i.preferred_supplier_id))
  );

  const handleConvertToPO = async () => {
    if (itemsMissingSupplier.length > 0) {
      toast.error('Beberapa item belum punya supplier - isi preferred supplier per item atau pilih supplier fallback');
      return;
    }
    try {
      const item_suppliers: Record<string, number> = {};
      items.forEach((i) => {
        if (i.id && i.preferred_supplier_id) item_suppliers[String(i.id)] = parseInt(i.preferred_supplier_id);
      });
      const res = await axiosInstance.post(`/api/purchasing/purchase-requisitions/${id}/convert-to-po`, {
        supplier_id: convertSupplierId ? parseInt(convertSupplierId) : undefined,
        item_suppliers,
      });
      const pos = res.data.purchase_orders || [{ po_id: res.data.po_id, po_number: res.data.po_number }];
      toast.success(
        pos.length === 1
          ? `Berhasil dibuat ${pos[0].po_number}`
          : `Berhasil dibuat ${pos.length} PO (beda supplier per item): ${pos.map((p: any) => p.po_number).join(', ')}`
      );
      setShowConvertModal(false);
      if (pos.length === 1) {
        navigate(`/app/purchasing/purchase-orders/${pos[0].po_id}`);
      } else {
        navigate(0); // multiple POs created - stay on PR detail, refresh to show per-item PO links
      }
    } catch (err: any) {
      toast.error(err?.response?.data?.error || 'Gagal konversi ke PO');
    }
  };

  const isEditable = isNew || pr?.status === 'draft';
  const statusCfg = pr ? (STATUS_CONFIG[pr.status] || { label: pr.status, color: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200' }) : null;

  if (loading) {
    return (
      <DetailSkeleton />
    );
  }

  return (
    <div className="max-w-5xl mx-auto px-4 py-6 space-y-6">
      {/* Header */}
      <div className="flex items-center flex-wrap justify-between gap-3">
        <div className="flex items-center gap-3">
          <Link to="/app/purchasing/requisitions" className="p-2 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg">
            <ArrowLeftIcon className="h-5 w-5" />
          </Link>
          <div>
            <div className="fn-label mb-1.5">PEMBELIAN · PERMINTAAN PEMBELIAN</div>
            <h1 className="fn-num text-[28px] font-semibold leading-tight tracking-tight text-gray-900 dark:text-white">
              {isNew ? 'Buat Purchase Requisition' : pr?.pr_number}
            </h1>
            {pr && (
              <div className="flex items-center gap-2 mt-0.5">
                <span className={`px-2 py-0.5 rounded text-xs font-medium ${statusCfg?.color}`}>
                  {statusCfg?.label}
                </span>
                {pr.converted_po_number && (
                  <span className="text-xs text-purple-600 dark:text-purple-400">→ {pr.converted_po_number}</span>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Action buttons */}
        <div className="flex items-center gap-2 flex-wrap">
          {isEditable && (
            <button
              onClick={handleSave}
              disabled={saving}
              className="flex items-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 text-sm font-medium disabled:opacity-50"
            >
              {saving ? <ArrowPathIcon className="h-4 w-4 animate-spin" /> : <DocumentCheckIcon className="h-4 w-4" />}
              Simpan
            </button>
          )}
          {pr?.status === 'draft' && (
            <button
              onClick={handleSubmit}
              className="flex items-center gap-2 px-4 py-2 bg-green-600 text-white rounded-lg hover:bg-green-700 text-sm font-medium"
            >
              <PaperAirplaneIcon className="h-4 w-4" />
              Ajukan
            </button>
          )}
          {pr?.status === 'submitted' && (
            <>
              <button
                onClick={() => { setApproveAction('approve'); setShowApproveModal(true); }}
                className="flex items-center gap-2 px-3 py-2 bg-green-600 text-white rounded-lg hover:bg-green-700 text-sm"
              >
                <CheckIcon className="h-4 w-4" /> Setujui
              </button>
              <button
                onClick={() => { setApproveAction('reject'); setShowApproveModal(true); }}
                className="flex items-center gap-2 px-3 py-2 bg-red-600 text-white rounded-lg hover:bg-red-700 text-sm"
              >
                <XMarkIcon className="h-4 w-4" /> Tolak
              </button>
            </>
          )}
          {pr?.status === 'approved' && (
            <button
              onClick={() => setShowConvertModal(true)}
              className="flex items-center gap-2 px-4 py-2 bg-purple-600 text-white rounded-lg hover:bg-purple-700 text-sm font-medium"
            >
              <ArrowPathIcon className="h-4 w-4" />
              Buat PO
            </button>
          )}
        </div>
      </div>

      {/* Rejection reason banner */}
      {pr?.status === 'rejected' && pr.rejection_reason && (
        <div className="bg-red-50 border border-red-200 rounded-lg p-3 text-sm text-red-700 dark:bg-red-900/20 dark:text-red-300 dark:border-red-800">
          <strong>Alasan Penolakan:</strong> {pr.rejection_reason}
        </div>
      )}

      <PendingAttachments files={attFiles} onChange={setAttFiles} entityType="purchase_request" entityId={isNew ? undefined : id} />

      {/* Form */}
      <div className="bg-white dark:bg-gray-800 rounded-xl shadow p-6 space-y-4">
        <h2 className="font-semibold text-gray-900 dark:text-white">Informasi Umum</h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">Departemen</label>
            <input
              type="text"
              value={formData.department}
              onChange={(e) => setFormData(p => ({ ...p, department: e.target.value }))}
              disabled={!isEditable}
              placeholder="Contoh: Produksi, Gudang, QC..."
              className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm dark:bg-gray-700 dark:text-white disabled:bg-gray-50 disabled:text-gray-500"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">Tanggal Dibutuhkan</label>
            <input
              type="date"
              value={formData.required_date}
              onChange={(e) => setFormData(p => ({ ...p, required_date: e.target.value }))}
              disabled={!isEditable}
              className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm dark:bg-gray-700 dark:text-white disabled:bg-gray-50 disabled:text-gray-500"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">Mata Uang Harga Estimasi</label>
            <select
              value={formData.currency}
              onChange={(e) => setFormData(p => ({ ...p, currency: e.target.value }))}
              disabled={!isEditable}
              className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm dark:bg-gray-700 dark:text-white disabled:bg-gray-50 disabled:text-gray-500"
            >
              <option value="IDR">IDR - Rupiah</option>
              <option value="USD">USD - Dolar AS</option>
              <option value="CNY">CNY - Yuan</option>
            </select>
            {formData.currency !== 'IDR' && (
              <p className={`mt-1 text-xs ${rateErr ? 'text-red-600 dark:text-red-400' : 'text-emerald-700 dark:text-emerald-300'}`}>
                {rateErr ? `Kurs ${formData.currency} hari ini belum tersedia.` : rate ? `Kurs hari ini: 1 ${formData.currency} = Rp ${rate.toLocaleString('id-ID')}` : 'Mengambil kurs...'}
              </p>
            )}
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">Prioritas</label>
            <select
              value={formData.priority}
              onChange={(e) => setFormData(p => ({ ...p, priority: e.target.value }))}
              disabled={!isEditable}
              className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm dark:bg-gray-700 dark:text-white disabled:bg-gray-50 disabled:text-gray-500"
            >
              <option value="low">Rendah</option>
              <option value="normal">Normal</option>
              <option value="high">Tinggi</option>
              <option value="urgent">Urgent</option>
            </select>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">Tujuan / Keperluan</label>
            <input
              type="text"
              value={formData.purpose}
              onChange={(e) => setFormData(p => ({ ...p, purpose: e.target.value }))}
              disabled={!isEditable}
              placeholder="Untuk apa barang ini dibutuhkan?"
              className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm dark:bg-gray-700 dark:text-white disabled:bg-gray-50 disabled:text-gray-500"
            />
          </div>
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">Catatan</label>
          <textarea
            value={formData.notes}
            onChange={(e) => setFormData(p => ({ ...p, notes: e.target.value }))}
            disabled={!isEditable}
            rows={2}
            className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm dark:bg-gray-700 dark:text-white disabled:bg-gray-50 disabled:text-gray-500"
          />
        </div>
      </div>

      {/* Items */}
      <div className="bg-white dark:bg-gray-800 rounded-xl shadow p-6 space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="font-semibold text-gray-900 dark:text-white">Daftar Item</h2>
          {isEditable && (
            <button
              onClick={() => setItems(p => [...p, emptyItem()])}
              className="flex items-center gap-1 text-sm text-blue-600 hover:underline dark:text-blue-400"
            >
              <PlusIcon className="h-4 w-4" /> Tambah Item
            </button>
          )}
        </div>

        {/* Item header */}
        <div className="overflow-x-auto">
          <div className="grid min-w-[760px] grid-cols-12 gap-2 text-xs font-medium text-gray-500 uppercase px-1 dark:text-gray-400">
            <div className="col-span-3">Nama Item</div>
            <div className="col-span-1">Kode</div>
            <div className="col-span-1">Qty</div>
            <div className="col-span-1">Satuan</div>
            <div className="col-span-2">Harga Est.</div>
            <div className="col-span-2">Saran Pemasok</div>
            <div className="col-span-1 text-right">Total Est.</div>
            {isEditable && <div className="col-span-1"></div>}
          </div>
  
          <datalist id="pr-materials">
            {materials.map((m) => <option key={m.id} value={m.name}>{m.code}</option>)}
          </datalist>
          <div className="space-y-2">
            {items.map((item, idx) => (
              <div key={idx} className="grid min-w-[760px] grid-cols-12 gap-2 items-center">
                <div className="col-span-3">
                  <input
                    type="text"
                    value={item.item_name}
                    onChange={(e) => updateItem(idx, 'item_name', e.target.value)}
                    disabled={!isEditable}
                    placeholder="Nama material/barang"
                    list="pr-materials"
                    className="w-full px-2 py-1.5 border border-gray-300 dark:border-gray-600 rounded text-sm dark:bg-gray-700 dark:text-white disabled:bg-gray-50"
                  />
                </div>
                <div className="col-span-1">
                  <input
                    type="text"
                    value={item.item_code}
                    onChange={(e) => updateItem(idx, 'item_code', e.target.value)}
                    disabled={!isEditable}
                    placeholder="Kode"
                    className="w-full px-2 py-1.5 border border-gray-300 dark:border-gray-600 rounded text-sm dark:bg-gray-700 dark:text-white disabled:bg-gray-50"
                  />
                </div>
                <div className="col-span-1">
                  <NumberInput
                    value={item.quantity}
                    onChange={(e) => updateItem(idx, 'quantity', e.target.value)}
                    disabled={!isEditable}
                    placeholder="0"
                    min="0"
                    className="w-full px-2 py-1.5 border border-gray-300 dark:border-gray-600 rounded text-sm dark:bg-gray-700 dark:text-white disabled:bg-gray-50"
                  />
                </div>
                <div className="col-span-1">
                  {(() => {
                    const m = materialOf(item);
                    const opts = m ? (uomOpts[m.id] || []) : [];
                    const cls = 'w-full px-2 py-1.5 border border-gray-300 dark:border-gray-600 rounded text-sm dark:bg-gray-700 dark:text-white disabled:bg-gray-50';
                    if (opts.length > 1 || (opts.length === 1 && opts[0] !== item.uom)) {
                      const list = opts.includes(item.uom) || !item.uom ? opts : [item.uom, ...opts];
                      return (
                        <select value={item.uom} onChange={(e) => updateItem(idx, 'uom', e.target.value)} disabled={!isEditable} className={cls}>
                          {list.map((c) => <option key={c} value={c}>{c}</option>)}
                        </select>
                      );
                    }
                    return <input type="text" value={item.uom} onChange={(e) => updateItem(idx, 'uom', e.target.value)} disabled={!isEditable} placeholder="kg" className={cls} />;
                  })()}
                </div>
                <div className="col-span-2">
                  <NumberInput currency={formData.currency === 'IDR'}
                    value={item.estimated_unit_price}
                    onChange={(e) => updateItem(idx, 'estimated_unit_price', e.target.value)}
                    disabled={!isEditable}
                    placeholder="0"
                    min="0"
                    className="w-full px-2 py-1.5 border border-gray-300 dark:border-gray-600 rounded text-sm dark:bg-gray-700 dark:text-white disabled:bg-gray-50"
                  />
                </div>
                <div className="col-span-2">
                  <input
                    type="text"
                    value={item.preferred_supplier_id ? (suppliers.find((x: any) => String(x.id) === item.preferred_supplier_id)?.company_name || '') : item.preferred_supplier_name}
                    onChange={(e) => setItems(prev => prev.map((it, k) => (k === idx ? { ...it, preferred_supplier_id: '', preferred_supplier_name: e.target.value } : it)))}
                    disabled={!isEditable}
                    placeholder="Saran pemasok (opsional)"
                    maxLength={200}
                    className="w-full px-2 py-1.5 border border-gray-300 dark:border-gray-600 rounded text-sm dark:bg-gray-700 dark:text-white disabled:bg-gray-50"
                  />
                </div>
                <div className="col-span-1 text-right text-sm font-medium text-gray-700 dark:text-gray-300">
                  {item.estimated_total > 0
                    ? `${formData.currency === 'IDR' ? 'Rp' : formData.currency} ${item.estimated_total.toLocaleString('id-ID', { maximumFractionDigits: 2 })}`
                    : '—'}
                </div>
                {isEditable && (
                  <div className="col-span-1 flex justify-end">
                    <button
                      onClick={() => setItems(p => p.filter((_, i) => i !== idx))}
                      disabled={items.length === 1}
                      className="p-1 text-red-400 hover:text-red-600 disabled:opacity-30"
                    >
                      <TrashIcon className="h-4 w-4" />
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>

        {/* Total */}
        <div className="flex justify-end pt-3 border-t border-gray-100 dark:border-gray-700">
          <div className="text-sm font-semibold text-gray-700 dark:text-gray-300">
            Total Estimasi: {formData.currency === 'IDR' ? 'Rp' : formData.currency} {items.reduce((sum, i) => sum + i.estimated_total, 0).toLocaleString('id-ID', { maximumFractionDigits: 2 })}
            {formData.currency !== 'IDR' && rate ? ` (≈ Rp ${Math.round(items.reduce((sum, i) => sum + i.estimated_total, 0) * rate).toLocaleString('id-ID')})` : ''}
          </div>
        </div>
      </div>

      {/* Approve/Reject Modal */}
      {showApproveModal && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4">
          <div className="bg-white dark:bg-gray-800 rounded-xl p-6 w-full max-w-md shadow-xl max-h-[90vh] overflow-y-auto">
            <h3 className="text-lg font-bold mb-3 text-gray-900 dark:text-white">
              {approveAction === 'approve' ? '✅ Setujui PR' : '❌ Tolak PR'}
            </h3>
            {approveAction === 'reject' && (
              <div className="mb-4">
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Alasan Penolakan <span className="text-red-500">*</span>
                </label>
                <textarea
                  value={rejectionReason}
                  onChange={(e) => setRejectionReason(e.target.value)}
                  rows={3}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm dark:bg-gray-700 dark:text-white"
                  placeholder="Jelaskan alasan penolakan..."
                />
              </div>
            )}
            <div className="flex gap-2 justify-end flex-wrap">
              <button onClick={() => setShowApproveModal(false)} className="px-4 py-2 border rounded-lg text-sm">Batal</button>
              <button
                onClick={handleApprove}
                className={`px-4 py-2 text-white rounded-lg text-sm font-medium ${approveAction === 'approve' ? 'bg-green-600 hover:bg-green-700' : 'bg-red-600 hover:bg-red-700'}`}
              >
                {approveAction === 'approve' ? 'Setujui' : 'Tolak PR'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Convert to PO Modal */}
      {showConvertModal && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4">
          <div className="bg-white dark:bg-gray-800 rounded-xl p-6 w-full max-w-md shadow-xl max-h-[90vh] overflow-y-auto">
            <h3 className="text-lg font-bold mb-3 text-gray-900 dark:text-white">🛒 Buat Purchase Order</h3>

            {distinctPreferredSuppliers.length > 1 ? (
              <p className="text-sm text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 mb-4 dark:bg-amber-900/20 dark:text-amber-300 dark:border-amber-800">
                Item di PR ini punya {distinctPreferredSuppliers.length} supplier berbeda (preferred supplier per
                item) — akan dipecah otomatis jadi {distinctPreferredSuppliers.length} PO terpisah, satu per supplier.
              </p>
            ) : (
              <p className="text-sm text-gray-500 mb-2 dark:text-gray-400">PR akan dikonversi menjadi PO.</p>
            )}

            {itemsMissingSupplier.length > 0 && (
              <p className="text-sm text-red-600 mb-2 dark:text-red-400">
                {itemsMissingSupplier.length} item belum punya preferred supplier: {itemsMissingSupplier.map((i) => i.item_name).join(', ')}.
                Pilih supplier fallback di bawah untuk item-item itu, atau isi preferred supplier per item dulu.
              </p>
            )}

            <label className="block text-xs text-gray-500 mb-1 dark:text-gray-400">
              Supplier Fallback {distinctPreferredSuppliers.length > 0 ? '(hanya untuk item yang belum punya preferred supplier)' : ''}
            </label>
            <select
              value={convertSupplierId}
              onChange={(e) => setConvertSupplierId(e.target.value)}
              className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm dark:bg-gray-700 dark:text-white mb-4"
            >
              <option value="">— Pilih Supplier —</option>
              {suppliers.map(s => (
                <option key={s.id} value={s.id}>{s.company_name}</option>
              ))}
            </select>
            {!newSup ? (
              <button type="button" className="mb-4 -mt-2 text-sm text-blue-600 hover:underline dark:text-blue-400"
                onClick={() => setNewSup({ name: (items.find((i) => i.preferred_supplier_name?.trim())?.preferred_supplier_name || '').trim(), currency: formData.currency || 'IDR', terms: '30' })}>
                + Buat pemasok baru
              </button>
            ) : (
              <div className="mb-4 -mt-2 space-y-2 rounded-lg border border-gray-200 p-3 dark:border-gray-600">
                <label className="block text-xs text-gray-500 dark:text-gray-400">Nama pemasok</label>
                <input className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm dark:bg-gray-700 dark:text-white" placeholder="Nama pemasok" value={newSup.name} onChange={(e) => setNewSup({ ...newSup, name: e.target.value })} />
                <div className="flex gap-2">
                  <div className="flex-1">
                    <label className="mb-1 block text-xs text-gray-500 dark:text-gray-400">Mata uang</label>
                    <select className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm dark:bg-gray-700 dark:text-white" value={newSup.currency} onChange={(e) => setNewSup({ ...newSup, currency: e.target.value })}>
                      <option value="IDR">IDR</option><option value="USD">USD</option><option value="CNY">CNY</option>
                    </select>
                  </div>
                  <div className="w-40">
                    <label className="mb-1 block text-xs text-gray-500 dark:text-gray-400">Termin pembayaran (hari)</label>
                    <div className="flex items-center gap-1">
                      <NumberInput min="0" decimals={0} className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm dark:bg-gray-700 dark:text-white" value={newSup.terms} onChange={(e) => setNewSup({ ...newSup, terms: e.target.value })} />
                      <span className="text-xs text-gray-500 dark:text-gray-400">hari</span>
                    </div>
                  </div>
                </div>
                <div className="flex justify-end gap-2 flex-wrap">
                  <button type="button" className="px-3 py-1.5 border rounded-lg text-sm" onClick={() => setNewSup(null)}>Batal</button>
                  <button type="button" disabled={savingSup} className="px-3 py-1.5 bg-blue-600 text-white rounded-lg text-sm disabled:opacity-50" onClick={createSupplier}>{savingSup ? 'Menyimpan...' : 'Simpan pemasok'}</button>
                </div>
                <p className="text-xs text-gray-500 dark:text-gray-400">Data lengkap (alamat, NPWP, rekening) bisa dilengkapi nanti di master pemasok.</p>
              </div>
            )}
            <div className="flex gap-2 justify-end flex-wrap">
              <button onClick={() => setShowConvertModal(false)} className="px-4 py-2 border rounded-lg text-sm">Batal</button>
              <button
                onClick={handleConvertToPO}
                className="px-4 py-2 bg-purple-600 text-white rounded-lg text-sm font-medium hover:bg-purple-700"
              >
                Buat PO
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
