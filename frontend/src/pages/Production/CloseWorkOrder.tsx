import { useEffect, useState } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { ArrowLeftIcon, CheckCircleIcon, ExclamationTriangleIcon, PlusIcon, LockClosedIcon, LockOpenIcon } from '@heroicons/react/24/outline';
import axiosInstance from '../../utils/axiosConfig';
import { toast } from 'react-hot-toast';
import PackingListTab from '../../components/Production/PackingListTab';
import NumberInput from '../../components/ui/NumberInput'
import { DetailSkeleton } from '../../components/ui/Skeleton'

interface WasteRecord {
  id: number;
  record_number: string;
  category_name: string;
  quantity: number;
  uom: string;
  waste_date: string;
  batch_number: string | null;
}

interface WasteCategory {
  id: number;
  name: string;
}

interface ProductionBatchOption {
  id: number;
  batch_number: string;
  status: string;
  planned_qty: number;
  realized_qty: number;
  admin_closed?: boolean;
}

interface BarisRekonsiliasi {
  material_id: number | null;
  item_code: string | null;
  item_name: string;
  uom: string;
  bom: number;
  pemakaian: number | null;
  selisih: number | null;
  waste_persen: number | null;
  waste_tercatat: number;
  waste_satuan_beda: { uom: string; quantity: number }[];
  produk_bagus: number | null;
  belum_diisi: number;
}

interface MaterialIssueRow {
  id: number;
  issue_number: string;
  status: string;
  total_items: number;
  issue_date: string;
}

interface QcWarning {
  material_id: number;
  material_name: string;
  material_code: string | null;
  batch_number: string;
  stock_status: string;
  qc_notes: string | null;
  was_previously_flagged: boolean;
  history_reason: string | null;
}

const SUSUT_CLASS: Record<string, string> = {
  negatif: 'text-red-600 dark:text-red-400',
  tinggi: 'text-amber-700 dark:text-amber-300',
  rendah: 'text-amber-700 dark:text-amber-300',
  wajar: 'text-emerald-700 dark:text-emerald-300',
};

const angka = (n: number | null | undefined) =>
  Number(n || 0).toLocaleString('id-ID', { maximumFractionDigits: 3 });

const kgFmt = (n: number | null | undefined) =>
  `${Number(n || 0).toLocaleString('id-ID', { maximumFractionDigits: 2 })} kg`;

export default function CloseWorkOrder() {
  const { id: workOrderId } = useParams();
  const navigate = useNavigate();

  const [workOrder, setWorkOrder] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  const [batches, setBatches] = useState<ProductionBatchOption[]>([]);
  const [wasteRecords, setWasteRecords] = useState<WasteRecord[]>([]);
  const [wasteCategories, setWasteCategories] = useState<WasteCategory[]>([]);
  const [wasteForm, setWasteForm] = useState({ category_id: '', production_batch_id: '', material_id: '', quantity: '', uom: 'KG', reason: '' });
  const [rekon, setRekon] = useState<BarisRekonsiliasi[]>([]);
  const [wasteTanpaBahan, setWasteTanpaBahan] = useState<any[]>([]);
  const [savingWaste, setSavingWaste] = useState(false);

  const [materialIssues, setMaterialIssues] = useState<MaterialIssueRow[]>([]);

  const [completing, setCompleting] = useState(false);
  const [missingRequirements, setMissingRequirements] = useState<string[]>([]);
  const [qcWarnings, setQcWarnings] = useState<QcWarning[]>([]);
  const [spunlace, setSpunlace] = useState<any>(null);
  const [showQcConfirm, setShowQcConfirm] = useState(false);

  useEffect(() => {
    fetchAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workOrderId]);

  const fetchAll = async () => {
    setLoading(true);
    try {
      const woRes = await axiosInstance.get(`/api/production/work-orders/${workOrderId}`);
      setWorkOrder(woRes.data.work_order);

      await Promise.all([fetchWaste(), fetchWasteCategories(), fetchBatches(), fetchMaterialIssues(), fetchQcWarnings(), fetchSpunlace(), fetchRekon()]);
    } catch (error) {
      console.error(error);
      toast.error('Gagal memuat data SPK');
    } finally {
      setLoading(false);
    }
  };

  const fetchQcWarnings = async () => {
    try {
      const res = await axiosInstance.get(`/api/production/work-orders/${workOrderId}/qc-warnings`);
      setQcWarnings(res.data.warnings || []);
    } catch (error) {
      console.error(error);
    }
  };

  const fetchSpunlace = async () => {
    // SPK spunlace keluarannya roll: tidak lewat batch dan packing list, jadi
    // halaman ini menampilkan neraca fiber vs berat roll sebagai gantinya.
    try {
      const res = await axiosInstance.get(`/api/production/rolls/spk/${workOrderId}/summary`);
      setSpunlace(res.data?.is_spunlace ? res.data : null);
    } catch (error) {
      setSpunlace(null);
    }
  };

  const fetchRekon = async () => {
    // Rekap BOM vs pemakaian untuk seluruh SPK - inilah rekonsiliasi
    // terhadap lembar MBR/PBR yang diisi tangan di lini.
    try {
      const res = await axiosInstance.get(`/api/production/work-orders/${workOrderId}/rekonsiliasi`);
      setRekon(res.data.baris || []);
      setWasteTanpaBahan(res.data.waste_tanpa_bahan || []);
    } catch (error) {
      console.error(error);
    }
  };

  const fetchWaste = async () => {
    const res = await axiosInstance.get('/api/waste/records?days=365');
    const all = res.data.records || [];
    setWasteRecords(all.filter((r: any) => String(r.work_order_id) === String(workOrderId)));
  };

  const fetchWasteCategories = async () => {
    const res = await axiosInstance.get('/api/waste/categories');
    setWasteCategories(res.data.categories || res.data || []);
  };

  const fetchBatches = async () => {
    const res = await axiosInstance.get(`/api/batch-scheduling/batches?work_order_id=${workOrderId}`);
    setBatches(res.data.batches || res.data || []);
  };

  const fetchMaterialIssues = async () => {
    const res = await axiosInstance.get('/api/production/material-issues', { params: { work_order_id: workOrderId, per_page: 100 } });
    setMaterialIssues(res.data.material_issues || []);
  };

  const handleAddWaste = async () => {
    if (!wasteForm.category_id || !wasteForm.quantity) {
      toast.error('Kategori dan quantity waste wajib diisi');
      return;
    }
    setSavingWaste(true);
    try {
      await axiosInstance.post('/api/waste/records', {
        category_id: Number(wasteForm.category_id),
        waste_date: new Date().toISOString(),
        work_order_id: Number(workOrderId),
        production_batch_id: wasteForm.production_batch_id ? Number(wasteForm.production_batch_id) : undefined,
        // Tanpa bahannya, waste tidak bisa memecah angka pemakaian bahan mana
        // pun - kolomnya sudah lama ada di tabel tapi tidak pernah dikirim
        // dari sini, jadi catatan waste lama menggantung tanpa bahan.
        material_id: wasteForm.material_id ? Number(wasteForm.material_id) : undefined,
        quantity: Number(wasteForm.quantity),
        uom: wasteForm.uom,
        reason: wasteForm.reason || undefined,
      });
      toast.success('Waste tercatat');
      setWasteForm({ category_id: '', production_batch_id: '', material_id: '', quantity: '', uom: 'KG', reason: '' });
      await Promise.all([fetchWaste(), fetchRekon()]);
    } catch (error: any) {
      toast.error(error?.response?.data?.error || 'Gagal mencatat waste');
    } finally {
      setSavingWaste(false);
    }
  };

  const handleCompleteSpkClick = () => {
    if (qcWarnings.length > 0) {
      setShowQcConfirm(true);
      return;
    }
    handleCompleteSpk();
  };

  const handleCompleteSpk = async () => {
    setShowQcConfirm(false);
    setCompleting(true);
    setMissingRequirements([]);
    try {
      await axiosInstance.put(`/api/production/work-orders/${workOrderId}/complete`, {});
      toast.success('SPK berhasil diselesaikan');
      navigate(`/app/production/work-orders/${workOrderId}`);
    } catch (error: any) {
      const missing = error?.response?.data?.missing;
      if (missing) {
        setMissingRequirements(missing);
        toast.error('Syarat penutupan SPK belum lengkap');
      } else {
        toast.error(error?.response?.data?.error || 'Gagal menyelesaikan SPK');
      }
    } finally {
      setCompleting(false);
    }
  };

  if (loading) {
    return <DetailSkeleton />;
  }

  if (!workOrder) {
    return <div className="text-center py-12 text-red-500">SPK tidak ditemukan</div>;
  }

  const packPerCarton = workOrder.pack_per_carton || 1;
  const totalAktualKarton = packPerCarton > 0 ? Math.floor((workOrder.quantity_good || 0) / packPerCarton) : 0;

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Link to={`/app/production/work-orders/${workOrderId}`} className="text-gray-500 hover:text-gray-700 dark:text-gray-400 dark:hover:text-white">
          <ArrowLeftIcon className="h-5 w-5" />
        </Link>
        <div>
          <div className="fn-label mb-1.5">PRODUKSI · TUTUP SPK</div>
          <h1 className="text-[28px] font-semibold text-gray-900 dark:text-white tracking-tight leading-tight">Tutup SPK — {workOrder.wo_number}</h1>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            {workOrder.product_name} · Penyelesaian barang jadi: bahan aktual, waste, packing list
          </p>
        </div>
      </div>

      {missingRequirements.length > 0 && (
        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-4">
          <div className="flex items-center gap-2 text-red-700 dark:text-red-400 font-medium mb-2">
            <ExclamationTriangleIcon className="h-5 w-5" />
            Syarat penutupan SPK belum lengkap
          </div>
          <ul className="list-disc pl-6 text-sm text-red-600 dark:text-red-400">
            {missingRequirements.map((m, i) => <li key={i}>{m}</li>)}
          </ul>
        </div>
      )}

      {qcWarnings.length > 0 && (
        <div className="bg-orange-50 dark:bg-orange-900/20 border-2 border-orange-400 dark:border-orange-700 rounded-lg p-4">
          <div className="flex items-center gap-2 text-orange-800 dark:text-orange-300 font-bold mb-2">
            <ExclamationTriangleIcon className="h-5 w-5" />
            PERINGATAN: {qcWarnings.length} bahan baku bermasalah QC incoming dipakai di SPK ini
          </div>
          <ul className="list-disc pl-6 text-sm text-orange-700 dark:text-orange-300 space-y-1">
            {qcWarnings.map((w, i) => (
              <li key={i}>
                <strong>{w.material_code} - {w.material_name}</strong>, batch <strong>{w.batch_number}</strong> —
                {' '}status stok saat ini: <strong>{w.stock_status}</strong>
                {w.qc_notes && <> ({w.qc_notes})</>}
                {w.was_previously_flagged && (
                  <> — <strong>pernah di-quarantine/reject QC sebelumnya</strong>{w.history_reason && <>: {w.history_reason}</>}</>
                )}
              </li>
            ))}
          </ul>
          <p className="text-xs text-orange-600 dark:text-orange-400 mt-2">
            SPK tetap bisa diselesaikan, tapi pastikan sudah dicek ulang sebelum barang jadi ini dikirim ke customer.
          </p>
        </div>
      )}

      {spunlace && (
        <div className="bg-white dark:bg-gray-800 shadow rounded-lg p-6">
          <h2 className="text-lg font-medium text-gray-900 dark:text-white mb-1">Hasil Roll Spunlace</h2>
          <p className="text-sm text-gray-500 dark:text-gray-400 mb-4">
            SPK spunlace keluarannya roll, bukan karton - stoknya sudah masuk Gudang Kain waktu tiap roll dicatat.
            Selisih di bawah ini susut proses (trim, serat terbuang, air), ditampilkan sebagai informasi.
          </p>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
            {[
              { label: 'Jumlah roll', value: `${spunlace.rolls} roll` },
              { label: 'Berat bersih', value: kgFmt(spunlace.net_kg) },
              { label: 'Grade A + B', value: kgFmt(spunlace.net_good_kg) },
              { label: 'Grade C (waste)', value: kgFmt(spunlace.net_reject_kg) },
            ].map((x) => (
              <div key={x.label} className="rounded-lg border border-gray-200 dark:border-gray-700 p-3">
                <div className="text-xs text-gray-500 dark:text-gray-400">{x.label}</div>
                <div className="text-lg font-semibold text-gray-900 dark:text-white">{x.value}</div>
              </div>
            ))}
          </div>
          <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
            <div>
              <div className="text-sm font-medium text-gray-900 dark:text-white mb-2">Bahan yang keluar gudang</div>
              {(spunlace.materials || []).length === 0 ? (
                <div className="text-sm text-gray-400">Belum ada permintaan bahan yang dikeluarkan untuk SPK ini.</div>
              ) : (
                <ul className="text-sm text-gray-700 dark:text-gray-300 space-y-1">
                  {spunlace.materials.map((m: any, i: number) => (
                    <li key={i} className="flex justify-between gap-4">
                      <span className="truncate">{m.name}</span>
                      <span className="whitespace-nowrap">
                        {Number(m.qty).toLocaleString('id-ID')} {m.uom}
                        {/* Komposisi campurannya: rayon berapa persen, polyester
                            berapa persen. Hanya untuk bahan bersatuan kg. */}
                        {m.pct != null && <span className="ml-2 text-gray-500 dark:text-gray-400">{m.pct}%</span>}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div className="rounded-lg border border-gray-200 dark:border-gray-700 p-3">
              <div className="text-sm font-medium text-gray-900 dark:text-white mb-2">Neraca</div>
              {spunlace.fiber_kg > 0 ? (
                <ul className="text-sm text-gray-700 dark:text-gray-300 space-y-1">
                  <li className="flex justify-between"><span>Bahan keluar (kg)</span><span>{kgFmt(spunlace.fiber_kg)}</span></li>
                  <li className="flex justify-between"><span>Berat roll</span><span>{kgFmt(spunlace.net_kg)}</span></li>
                  <li className="flex justify-between font-semibold border-t border-gray-200 dark:border-gray-700 pt-1">
                    <span>Susut</span>
                    <span className={SUSUT_CLASS[spunlace.susut_status] || ''}>
                      {kgFmt(spunlace.susut_kg)} ({spunlace.susut_pct}%)
                    </span>
                  </li>
                </ul>
              ) : (
                <div className="text-sm text-gray-400">Belum bisa dihitung - bahan baku belum dikeluarkan lewat permintaan bahan.</div>
              )}
              {spunlace.susut_status && spunlace.susut_status !== 'belum' && (
                <p className={`mt-2 text-xs ${SUSUT_CLASS[spunlace.susut_status] || 'text-gray-500 dark:text-gray-400'}`}>
                  {spunlace.susut_status === 'negatif' && 'Berat roll melebihi bahan yang keluar. Periksa lagi penimbangan atau permintaan bahannya.'}
                  {spunlace.susut_status === 'tinggi' && `Di atas batas wajar ${spunlace.susut_min_pct}-${spunlace.susut_max_pct}%. Cek bahan yang terbuang atau roll yang belum dicatat.`}
                  {spunlace.susut_status === 'rendah' && `Di bawah batas wajar ${spunlace.susut_min_pct}-${spunlace.susut_max_pct}%. Cek timbangan atau BON yang belum dicatat.`}
                  {spunlace.susut_status === 'wajar' && `Masih dalam batas wajar ${spunlace.susut_min_pct}-${spunlace.susut_max_pct}%.`}
                </p>
              )}
              {(spunlace.pembagian || []).length > 0 && (
                <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">
                  Hari yang dipakai dua NJO, bahannya dibagi menurut berat roll:{' '}
                  {spunlace.pembagian.map((d: any) => `${d.tanggal} ${d.bagian_pct}%`).join(', ')}.
                </p>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Section 1: Tutup Batch - partial/bertahap, satu baris = satu event produksi fisik */}
      {!spunlace && (
      <div className="bg-white dark:bg-gray-800 shadow rounded-lg p-6">
        <h2 className="text-lg font-medium text-gray-900 dark:text-white mb-1">1. Tutup Batch (Bahan Aktual per Batch)</h2>
        <p className="text-sm text-gray-500 dark:text-gray-400 mb-4">
          Setiap batch ditutup satu-satu begitu produksinya selesai — tidak perlu menunggu semua batch SPK ini kelar.
        </p>
        {batches.length === 0 ? (
          <div className="text-sm text-gray-400">Belum ada batch produksi untuk SPK ini.</div>
        ) : (
          <div className="table-container">
            <table className="table">
              <thead>
                <tr>
                  <th>Batch</th>
                  <th>Target</th>
                  <th>Realisasi</th>
                  <th>Status Produksi</th>
                  <th>Status Tutup</th>
                  <th></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                {batches.map((b) => (
                  <tr key={b.id}>
                    <td className="font-medium">{b.batch_number}</td>
                    <td>{b.planned_qty}</td>
                    <td>{b.realized_qty}</td>
                    <td><span className="badge badge-info">{b.status}</span></td>
                    <td>
                      {b.admin_closed ? (
                        <span className="inline-flex items-center gap-1 text-green-600 text-sm dark:text-green-400"><LockClosedIcon className="h-4 w-4" /> Tertutup</span>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-amber-600 text-sm dark:text-amber-400"><LockOpenIcon className="h-4 w-4" /> Belum ditutup</span>
                      )}
                    </td>
                    <td>
                      <Link to={`/app/production/batches/${b.id}/close`} className="text-primary-600 hover:underline text-sm dark:text-primary-400">
                        {b.admin_closed ? 'Lihat' : 'Tutup Batch'}
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      )}

      {/* Section 2: Material Issue (review) */}
      <div className="bg-white dark:bg-gray-800 shadow rounded-lg p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-medium text-gray-900 dark:text-white">2. Material Issue (Bahan Pembantu)</h2>
          <Link to="/app/production/material-issues/new" className="btn-secondary text-sm inline-flex items-center gap-1">
            <PlusIcon className="h-4 w-4" /> Buat Material Issue
          </Link>
        </div>
        {materialIssues.length === 0 ? (
          <div className="text-sm text-gray-400">Belum ada Material Issue (selotip, lem, dll) tercatat untuk SPK ini.</div>
        ) : (
          <div className="table-container">
            <table className="table">
              <thead>
                <tr>
                  <th>No. Issue</th>
                  <th>Status</th>
                  <th>Jumlah Item</th>
                  <th>Tanggal</th>
                  <th></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                {materialIssues.map((mi) => (
                  <tr key={mi.id}>
                    <td className="font-medium">{mi.issue_number}</td>
                    <td><span className="badge badge-info">{mi.status}</span></td>
                    <td>{mi.total_items}</td>
                    <td>{mi.issue_date}</td>
                    <td>
                      <Link to={`/app/production/material-issues/${mi.id}`} className="text-primary-600 hover:underline text-sm dark:text-primary-400">
                        Detail
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Section 3: Waste */}
      <div className="bg-white dark:bg-gray-800 shadow rounded-lg p-6">
        <h2 className="text-lg font-medium text-gray-900 dark:text-white mb-4">3. Waste / Reject</h2>
        <p className="mb-3 text-sm text-gray-500 dark:text-gray-400">
          Waste di sini <strong>rincian</strong> dari angka pemakaian, bukan tambahan: stoknya sudah
          keluar lewat Pemakaian Barang sebesar angka pemakaian yang sudah termasuk waste. Pilih
          bahannya supaya bisa dipecah di tabel rekonsiliasi di bawah.
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3 mb-4">
          <select
            className="input-field"
            value={wasteForm.category_id}
            onChange={(e) => setWasteForm({ ...wasteForm, category_id: e.target.value })}
          >
            <option value="">Kategori waste...</option>
            {wasteCategories.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
          <select
            className="input-field"
            value={wasteForm.production_batch_id}
            onChange={(e) => setWasteForm({ ...wasteForm, production_batch_id: e.target.value })}
          >
            <option value="">Batch (opsional)...</option>
            {batches.map((b) => (
              <option key={b.id} value={b.id}>{b.batch_number}</option>
            ))}
          </select>
          <select
            className="input-field"
            value={wasteForm.material_id}
            onChange={(e) => {
              const b = rekon.find((r) => String(r.material_id) === e.target.value);
              setWasteForm({ ...wasteForm, material_id: e.target.value, uom: b ? b.uom : wasteForm.uom });
            }}
          >
            <option value="">Bahan (biar bisa direkap)...</option>
            {rekon.filter((r) => r.material_id).map((r) => (
              <option key={r.material_id} value={String(r.material_id)}>
                {r.item_code ? `${r.item_code} - ` : ''}{r.item_name}
              </option>
            ))}
          </select>
          <NumberInput
            step="any"
            placeholder="Quantity"
            className="input-field"
            value={wasteForm.quantity}
            onChange={(e) => setWasteForm({ ...wasteForm, quantity: e.target.value })}
          />
          <input
            type="text"
            placeholder="UOM"
            className="input-field"
            value={wasteForm.uom}
            onChange={(e) => setWasteForm({ ...wasteForm, uom: e.target.value })}
          />
          <input
            type="text"
            placeholder="Alasan (opsional)"
            className="input-field"
            value={wasteForm.reason}
            onChange={(e) => setWasteForm({ ...wasteForm, reason: e.target.value })}
          />
        </div>
        <button className="btn-secondary" disabled={savingWaste} onClick={handleAddWaste}>
          {savingWaste ? 'Menyimpan...' : 'Tambah Waste'}
        </button>

        {wasteRecords.length > 0 && (
          <div className="mt-4 table-container">
            <table className="table">
              <thead>
                <tr>
                  <th>No. Record</th>
                  <th>Kategori</th>
                  <th>Batch</th>
                  <th>Quantity</th>
                  <th>Tanggal</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                {wasteRecords.map((w) => (
                  <tr key={w.id}>
                    <td>{w.record_number}</td>
                    <td>{w.category_name}</td>
                    <td>{w.batch_number || '-'}</td>
                    <td>{w.quantity} {w.uom}</td>
                    <td>{new Date(w.waste_date).toLocaleDateString('id-ID')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Section 4: Rekonsiliasi pemakaian terhadap lembar MBR/PBR */}
      <div className="bg-white dark:bg-gray-800 shadow rounded-lg p-6">
        <h2 className="text-lg font-medium text-gray-900 dark:text-white mb-1">4. Rekonsiliasi Pemakaian</h2>
        <p className="mb-4 text-sm text-gray-500 dark:text-gray-400">
          BOM dibanding pemakaian nyata untuk seluruh SPK. Angka pemakaian sudah termasuk waste,
          jadi selisihnya terhadap BOM itulah wastenya. Diisi dari lembar MBR/PBR yang sudah
          selesai di lini.
        </p>
        {rekon.length === 0 ? (
          <div className="text-sm text-gray-400">
            Belum ada rincian bahan — muat BOM di Tutup Batch dulu.
          </div>
        ) : (
          <div className="table-container">
            <table className="table">
              <thead>
                <tr>
                  <th>Bahan</th>
                  <th className="text-right">BOM</th>
                  <th className="text-right">Pemakaian</th>
                  <th className="text-right">Produk bagus</th>
                  <th className="text-right">Waste tercatat</th>
                  <th className="text-right">Selisih</th>
                  <th className="text-right" title="Selisih dibagi BOM">Waste</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                {rekon.map((r, i) => (
                  <tr key={r.material_id ?? `n${i}`}>
                    <td>
                      {r.item_code ? `${r.item_code} - ` : ''}{r.item_name}
                      {r.belum_diisi > 0 && (
                        <span className="ml-2 text-xs text-amber-600 dark:text-amber-400">
                          {r.belum_diisi} batch belum diisi
                        </span>
                      )}
                      {r.waste_satuan_beda.length > 0 && (
                        <div className="text-xs text-amber-600 dark:text-amber-400">
                          Waste bersatuan lain, tidak ikut dipecah:{' '}
                          {r.waste_satuan_beda.map((w) => `${angka(w.quantity)} ${w.uom}`).join(', ')}
                        </div>
                      )}
                    </td>
                    <td className="text-right tabular-nums">{angka(r.bom)} {r.uom}</td>
                    <td className="text-right tabular-nums">
                      {r.pemakaian === null ? '—' : `${angka(r.pemakaian)} ${r.uom}`}
                    </td>
                    <td className="text-right tabular-nums text-gray-500 dark:text-gray-400">
                      {r.produk_bagus === null ? '—' : angka(r.produk_bagus)}
                    </td>
                    <td className="text-right tabular-nums text-gray-500 dark:text-gray-400">
                      {r.waste_tercatat ? angka(r.waste_tercatat) : '—'}
                    </td>
                    <td className={`text-right tabular-nums ${
                      r.selisih === null ? '' : r.selisih > 0
                        ? 'text-amber-700 dark:text-amber-400'
                        : r.selisih < 0 ? 'text-blue-700 dark:text-blue-400' : ''}`}>
                      {r.selisih === null ? '—' : `${r.selisih > 0 ? '+' : ''}${angka(r.selisih)}`}
                    </td>
                    <td className="text-right tabular-nums">
                      {r.waste_persen === null
                        ? '—'
                        : `${r.waste_persen > 0 ? '+' : ''}${r.waste_persen.toFixed(2)}%`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {wasteTanpaBahan.length > 0 && (
          <p className="mt-3 text-sm text-amber-700 dark:text-amber-400">
            {wasteTanpaBahan.length} catatan waste SPK ini belum menyebut bahannya
            ({wasteTanpaBahan.map((w) => w.record_number).join(', ')}), jadi tidak bisa dipecah
            per bahan di tabel ini.
          </p>
        )}
      </div>

      {/* Section 5: Packing List */}
      {!spunlace && (
      <div className="bg-white dark:bg-gray-800 shadow rounded-lg p-6">
        <h2 className="text-lg font-medium text-gray-900 dark:text-white mb-4">5. Packing List</h2>
        {packPerCarton > 0 ? (
          <PackingListTab
            workOrderId={Number(workOrderId)}
            productName={workOrder.product_name}
            totalAktualKarton={totalAktualKarton}
            packPerCarton={packPerCarton}
          />
        ) : (
          <div className="text-sm text-gray-400">Pack per carton belum diatur untuk produk ini.</div>
        )}
      </div>
      )}

      {/* Complete button */}
      <div className="bg-white dark:bg-gray-800 shadow rounded-lg p-6">
        <button
          className="btn-primary inline-flex items-center gap-2"
          disabled={completing}
          onClick={handleCompleteSpkClick}
        >
          <CheckCircleIcon className="h-5 w-5" />
          {completing ? 'Menyelesaikan...' : 'Selesaikan SPK'}
        </button>
      </div>

      {showQcConfirm && (
        <div className="fixed inset-0 bg-black/40 flex items-start justify-center z-50 p-4 overflow-y-auto">
          <div className="card w-full max-w-lg p-6 space-y-4 my-16 bg-white dark:bg-gray-800 rounded-lg shadow-xl max-h-[90vh] overflow-y-auto">
            <div className="flex items-center gap-2 text-orange-700 dark:text-orange-400 font-bold text-lg">
              <ExclamationTriangleIcon className="h-6 w-6" />
              Konfirmasi: ada masalah QC bahan baku
            </div>
            <p className="text-sm text-gray-600 dark:text-gray-300">
              SPK ini memakai {qcWarnings.length} batch bahan baku yang bermasalah di QC incoming (lihat daftar di atas).
              Barang jadi dari SPK ini <strong>tetap bisa diselesaikan</strong>, tapi pastikan sudah benar-benar dicek sebelum lanjut - terutama sebelum barang ini dikirim ke customer.
            </p>
            <div className="flex justify-end gap-3 flex-wrap">
              <button className="btn-secondary" onClick={() => setShowQcConfirm(false)}>
                Batal, cek dulu
              </button>
              <button className="btn-primary bg-orange-600 hover:bg-orange-700" onClick={handleCompleteSpk}>
                Saya paham risikonya, tetap lanjutkan
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
