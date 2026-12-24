import React, { useState, useEffect, useCallback } from 'react';
import NumberInput from '../../components/ui/NumberInput'
import { Link, useSearchParams } from 'react-router-dom';
import axiosInstance from '../../utils/axiosConfig';
import RefreshCw from 'lucide-react/dist/esm/icons/refresh-cw'
import CheckCircle2 from 'lucide-react/dist/esm/icons/check-circle-2'
import Printer from 'lucide-react/dist/esm/icons/printer'
import Pencil from 'lucide-react/dist/esm/icons/pencil'
import X from 'lucide-react/dist/esm/icons/x'
import AlertTriangle from 'lucide-react/dist/esm/icons/alert-triangle'
import Eye from 'lucide-react/dist/esm/icons/eye'
import Download from 'lucide-react/dist/esm/icons/download'
import Filter from 'lucide-react/dist/esm/icons/filter'
import Plus from 'lucide-react/dist/esm/icons/plus'
import { Skeleton } from '../../components/ui/Skeleton'

interface Batch {
  id: number;
  batch_number: string;
  admin_closed?: boolean;
  nomor_spk?: string | null;
  jenis_spk?: string | null;
  work_order_id: number;
  wo_number: string | null;
  machine_id: number;
  machine_code: string | null;
  recipe_id: number;
  product_id: number | null;
  product_name: string | null;
  product_code: string | null;
  required_date: string | null;
  scheduled_date: string | null;
  shift_number: number | null;
  sequence_in_shift: number | null;
  planned_qty: number | null;
  realized_qty: number | null;
  status: string;
  is_over_capacity_warning: boolean;
  spk_document_id: number | null;
  spk_is_outdated: boolean;
  material_status?: 'cukup' | 'kurang' | 'tanpa_bom' | null;
  material_shortages?: { material_id: number; nama: string; uom: string | null; kurang: number }[];
}

interface Recipe {
  id: number;
  product_id: number;
  machine_id: number;
  machine_code: string | null;
  machine_name: string | null;
  batch_size: number;
  rate_per_hour: number;
  duration_hours: number | null;
  is_default: boolean;
  is_active: boolean;
}

const STATUS_LABEL: Record<string, string> = {
  draft: 'Draft',
  approved: 'Approved',
  in_progress: 'Berjalan',
  completed: 'Selesai',
  cancelled: 'Dibatalkan',
  unplaceable: 'Tidak Bisa Dijadwalkan',
};

const STATUS_COLOR: Record<string, string> = {
  draft: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200',
  approved: 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300',
  in_progress: 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300',
  completed: 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300',
  cancelled: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300',
  unplaceable: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300',
};

const DocumentPreviewModal: React.FC<{ documentId: number; onClose: () => void }> = ({ documentId, onClose }) => {
  const [doc, setDoc] = useState<{ id: number; document_number: string; html_content: string; status: string; is_superseded: boolean } | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    axiosInstance.get(`/api/documents/${documentId}/preview`)
      .then((res) => setDoc(res.data.document))
      .finally(() => setLoading(false));
  }, [documentId]);

  const handleDownload = async () => {
    const res = await axiosInstance.get(`/api/documents/${documentId}/pdf`, { responseType: 'blob' });
    const url = window.URL.createObjectURL(new Blob([res.data]));
    const link = document.createElement('a');
    link.href = url;
    link.download = `${doc?.document_number || 'spk'}.pdf`;
    link.click();
    window.URL.revokeObjectURL(url);
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white dark:bg-gray-900 rounded-lg max-w-3xl w-full max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between p-4 border-b border-gray-200 dark:border-gray-700">
          <div className="font-medium">{doc?.document_number || 'Memuat...'}</div>
          <div className="flex items-center gap-2 flex-wrap">
            <button onClick={handleDownload} className="p-2 text-gray-500 hover:text-blue-600 dark:text-gray-400" title="Unduh PDF">
              <Download className="w-4 h-4" />
            </button>
            <button onClick={onClose} className="p-2 text-gray-500 hover:text-red-600 dark:text-gray-400">
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>
        {loading && <div className="p-8 text-center text-gray-500 dark:text-gray-400">Memuat dokumen...</div>}
        {!loading && doc?.is_superseded && (
          <div className="m-4 p-4 bg-red-600 text-white font-bold text-center rounded-lg border-2 border-red-900">
            DOKUMEN INI SUDAH USANG — nomor batch sudah berubah, JANGAN DIPAKAI. Minta cetak ulang SPK yang berlaku saat ini.
          </div>
        )}
        {!loading && doc && (
          <div className="p-4" dangerouslySetInnerHTML={{ __html: doc.html_content }} />
        )}
      </div>
    </div>
  );
};

interface SpkMenunggu {
  work_order_id: number;
  wo_number: string;
  product_code: string | null;
  product_name: string | null;
  uom: string | null;
  required_date: string | null;
  machine_code: string | null;
  machine_name: string | null;
  batch_size: number | null;
  rate_per_hour: number | null;
  qty_total: number;
  qty_sudah_dibatch: number;
  qty_sisa: number;
  siap: boolean;
  sebab: string | null;
}

interface BarisUsulan {
  urut: number;
  planned_qty: number;
  scheduled_date: string;
  shift_number: number;
  jam: number;
  selesai_tanggal: string;
  selesai_shift: number;
  lewat_shift: boolean;
  batch_number: string;
  lewat_tenggat: boolean;
}

interface Usulan {
  siap: boolean;
  sebab: string | null;
  wo_number?: string;
  product_code?: string | null;
  product_name?: string | null;
  required_date?: string | null;
  machine_code?: string | null;
  machine_name?: string | null;
  uom?: string;
  batch_size?: number;
  rate_per_hour?: number;
  jam_per_batch?: number;
  jam_per_shift?: number;
  qty_per_shift?: number;
  batch_per_shift?: number;
  batch_utuh_per_shift?: number;
  qty_total?: number;
  qty_sudah_dibatch?: number;
  qty_sisa?: number;
  jumlah_batch?: number;
  belum_tertampung?: number;
  usulan: BarisUsulan[];
  shift: { tanggal: string; shift: number; kapasitas_jam: number; jam_terpakai_batch_lain: number; batch_baru: number; qty_baru: number; jam_sisa: number }[];
  catatan: string[];
}

type BarisKerja = { kunci: number; planned_qty: number; scheduled_date: string; shift_number: number };

const angka = (v: number | null | undefined, desimal = 0) =>
  v == null ? '-' : v.toLocaleString('id-ID', { minimumFractionDigits: desimal, maximumFractionDigits: desimal });

/** Papan hitung batch: sistem menghitung, PPIC yang memutuskan barisnya.
 *  Sampai 2026-12-02 pembagian batch diputuskan sistem lewat satu tombol
 *  Generate/Re-plan. Yang dipakai PPIC untuk memutuskan adalah dua
 *  perbandingan: qty SPK terhadap ukuran batch resep, dan lama satu batch
 *  terhadap jam satu shift mesin. Keduanya ditampilkan di atas, barisnya
 *  bisa diubah, dan tidak ada batch yang lahir sebelum tombol Buat ditekan. */
const PapanBatch: React.FC<{ workOrderId: number; onClose: () => void; onSelesai: () => void }> = ({ workOrderId, onClose, onSelesai }) => {
  const [data, setData] = useState<Usulan | null>(null);
  const [memuat, setMemuat] = useState(true);
  // Tanggal mulai perhitungan. Dikosongkan = mulai hari ini. Dipakai PPIC untuk
  // membackdate: nomor batch disusun dari tanggal batch, jadi menghitung mulai
  // tanggal lampau sudah membuat nomornya ikut backdate - tidak perlu mengetik
  // nomornya satu per satu seperti sebelumnya.
  const [mulai, setMulai] = useState('');
  const [baris, setBaris] = useState<BarisKerja[]>([]);
  const [galat, setGalat] = useState<string | null>(null);
  const [peringatan, setPeringatan] = useState<string[]>([]);
  const [menyimpan, setMenyimpan] = useState(false);

  useEffect(() => {
    let batal = false;
    setMemuat(true);
    axiosInstance.get(`/api/batch-scheduling/work-orders/${workOrderId}/usulan-batch`,
                      { params: mulai ? { mulai } : {} })
      .then((r) => {
        if (batal) return;
        const d: Usulan = r.data;
        setData(d);
        setBaris((d.usulan || []).map((u, i) => ({
          kunci: i + 1, planned_qty: u.planned_qty, scheduled_date: u.scheduled_date, shift_number: u.shift_number,
        })));
      })
      .catch((e) => !batal && setGalat(e?.response?.data?.error || 'Gagal menghitung usulan batch.'))
      .finally(() => !batal && setMemuat(false));
    return () => { batal = true; };
  }, [workOrderId, mulai]);

  const rate = data?.rate_per_hour || 0;
  const jamBaris = (qty: number) => (rate > 0 ? qty / rate : 0);
  const totalBaris = baris.reduce((a, b) => a + (Number(b.planned_qty) || 0), 0);
  const sisa = data?.qty_sisa ?? 0;
  const belumTerbagi = sisa - totalBaris;

  const ubah = (kunci: number, patch: Partial<BarisKerja>) =>
    setBaris((prev) => prev.map((b) => (b.kunci === kunci ? { ...b, ...patch } : b)));

  const buang = (kunci: number) => setBaris((prev) => prev.filter((b) => b.kunci !== kunci));

  const tambah = () => setBaris((prev) => {
    const akhir = prev[prev.length - 1];
    const sisaBelum = Math.max(sisa - prev.reduce((a, b) => a + (Number(b.planned_qty) || 0), 0), 0);
    const qty = Math.min(sisaBelum || (data?.batch_size || 0), data?.batch_size || 0);
    return [...prev, {
      kunci: Math.max(0, ...prev.map((b) => b.kunci)) + 1,
      planned_qty: qty,
      scheduled_date: akhir?.scheduled_date || new Date().toISOString().slice(0, 10),
      shift_number: akhir?.shift_number || 1,
    }];
  });

  /** Pecah satu baris jadi dua - ini titik "pindah ke batch baru" yang
   *  sekarang jadi keputusan PPIC. Separuhnya ditaruh di shift berikutnya. */
  const pecah = (kunci: number) => setBaris((prev) => {
    const i = prev.findIndex((b) => b.kunci === kunci);
    if (i < 0) return prev;
    const b = prev[i];
    const separuh = Math.floor((Number(b.planned_qty) || 0) / 2);
    if (separuh <= 0) return prev;
    const baru = {
      kunci: Math.max(0, ...prev.map((x) => x.kunci)) + 1,
      planned_qty: (Number(b.planned_qty) || 0) - separuh,
      scheduled_date: b.scheduled_date,
      shift_number: b.shift_number + 1,
    };
    const salin = [...prev];
    salin[i] = { ...b, planned_qty: separuh };
    salin.splice(i + 1, 0, baru);
    return salin;
  });

  const simpan = async () => {
    setMenyimpan(true);
    setGalat(null);
    setPeringatan([]);
    try {
      const r = await axiosInstance.post(`/api/batch-scheduling/work-orders/${workOrderId}/batches`, {
        batches: baris.map((b) => ({
          planned_qty: Number(b.planned_qty),
          scheduled_date: b.scheduled_date,
          shift_number: Number(b.shift_number),
        })),
      });
      setPeringatan(r.data.peringatan || []);
      onSelesai();
      if (!(r.data.peringatan || []).length) onClose();
    } catch (e: any) {
      setGalat(e?.response?.data?.error || 'Gagal membuat batch.');
    } finally {
      setMenyimpan(false);
    }
  };

  const satuan = data?.uom || '';

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-start justify-center p-4 overflow-y-auto" onClick={onClose}>
      <div className="bg-white dark:bg-gray-900 rounded-lg max-w-4xl w-full my-8" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between p-4 border-b border-gray-200 dark:border-gray-700">
          <div>
            <div className="fn-label mb-1">BUAT BATCH</div>
            <div className="text-lg font-semibold text-gray-900 dark:text-white">
              {data?.wo_number || `SPK #${workOrderId}`}
            </div>
            <div className="text-sm text-gray-500 dark:text-gray-400">
              {data?.product_code} {data?.product_name}
              {data?.machine_code ? ` · ${data.machine_code} ${data.machine_name || ''}` : ''}
            </div>
          </div>
          <button onClick={onClose} className="p-2 text-gray-400 hover:text-red-600"><X className="w-4 h-4" /></button>
        </div>

        {memuat && <div className="p-8 space-y-2" role="status" aria-label="Menghitung"><Skeleton className="h-5 w-full" /><Skeleton className="h-5 w-2/3" /></div>}

        {!memuat && data && !data.siap && (
          <div className="p-6">
            <div className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-100">
              <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
              <div>SPK ini belum bisa dibuatkan batch. {data.sebab}</div>
            </div>
          </div>
        )}

        {!memuat && data?.siap && (
          <div className="p-4 space-y-4">
            {/* Dua perbandingan yang dipakai PPIC memutuskan: qty terhadap
                ukuran batch, dan lama 1 batch terhadap jam 1 shift. */}
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              {[
                { l: 'Ukuran 1 batch', v: `${angka(data.batch_size)} ${satuan}` },
                { l: 'Lama 1 batch', v: `${angka(data.jam_per_batch, 2)} jam` },
                { l: 'Kapasitas 1 shift', v: `${angka(data.qty_per_shift)} ${satuan} / ${angka(data.jam_per_shift)} jam` },
                { l: 'Batch utuh per shift', v: `${data.batch_utuh_per_shift} dari ${angka(data.batch_per_shift, 2)}` },
              ].map((k) => (
                <div key={k.l} className="rounded-lg border border-gray-200 bg-gray-50 p-3 dark:border-gray-700 dark:bg-gray-800/50">
                  <div className="text-[11px] uppercase tracking-wide text-gray-500 dark:text-gray-400">{k.l}</div>
                  <div className="text-sm font-semibold text-gray-900 dark:text-white mt-0.5">{k.v}</div>
                </div>
              ))}
            </div>

            <div className="rounded-lg border border-gray-200 p-3 text-sm text-gray-600 dark:border-gray-700 dark:text-gray-300">
              <ul className="space-y-1">
                {(data.catatan || []).map((c, i) => <li key={i}>· {c}</li>)}
              </ul>
            </div>

            <div className="flex flex-wrap items-end gap-3">
              <label className="text-sm">
                <div className="text-gray-500 dark:text-gray-400 mb-1">Hitung mulai tanggal</div>
                <input
                  type="date"
                  value={mulai}
                  onChange={(e) => setMulai(e.target.value)}
                  className="px-2 py-1.5 border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-900"
                />
              </label>
              {mulai && (
                <button onClick={() => setMulai('')} className="text-sm text-blue-600 hover:underline dark:text-blue-400 pb-2">
                  mulai hari ini
                </button>
              )}
              <div className="text-xs text-gray-400 pb-2 max-w-md">
                Isi tanggal lampau kalau batch-nya mau di-backdate — nomor batch ikut tanggalnya.
              </div>
            </div>

            <div className="overflow-x-auto border border-gray-200 dark:border-gray-700 rounded-lg">
              <table className="min-w-full text-sm">
                <thead className="bg-gray-50 dark:bg-gray-800">
                  <tr>
                    <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">#</th>
                    <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Qty ({satuan})</th>
                    <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Tanggal</th>
                    <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Shift</th>
                    <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Jam</th>
                    <th className="px-3 py-2"></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {baris.length === 0 && (
                    <tr><td colSpan={6} className="px-3 py-6 text-center text-gray-400">Belum ada baris batch. Tekan "Tambah batch".</td></tr>
                  )}
                  {baris.map((b, i) => {
                    const lewat = !!(data.required_date && b.scheduled_date > data.required_date);
                    return (
                      <tr key={b.kunci} className={lewat ? 'bg-amber-50 dark:bg-amber-900/10' : ''}>
                        <td className="px-3 py-2 text-gray-400">{i + 1}</td>
                        <td className="px-3 py-2 text-right">
                          <NumberInput
                            value={b.planned_qty}
                            onChange={(e) => ubah(b.kunci, { planned_qty: parseFloat(e.target.value) || 0 })}
                            className="w-24 px-2 py-1 text-right border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-900"
                          />
                          {(data.batch_size || 0) > 0 && b.planned_qty > (data.batch_size || 0) && (
                            <div className="text-[11px] text-red-600 dark:text-red-400 mt-0.5">di atas ukuran batch</div>
                          )}
                        </td>
                        <td className="px-3 py-2">
                          <input
                            type="date"
                            value={b.scheduled_date}
                            onChange={(e) => ubah(b.kunci, { scheduled_date: e.target.value })}
                            className="px-2 py-1 border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-900"
                          />
                          {lewat && <div className="text-[11px] text-amber-700 dark:text-amber-300 mt-0.5">lewat tanggal dibutuhkan</div>}
                        </td>
                        <td className="px-3 py-2">
                          <select
                            value={b.shift_number}
                            onChange={(e) => ubah(b.kunci, { shift_number: parseInt(e.target.value, 10) })}
                            className="px-2 py-1 border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-900"
                          >
                            {[1, 2, 3].map((s) => <option key={s} value={s}>Shift {s}</option>)}
                          </select>
                        </td>
                        <td className="px-3 py-2 text-right text-gray-500 dark:text-gray-400">
                          {angka(jamBaris(Number(b.planned_qty) || 0), 2)}
                          {(data.jam_per_shift || 0) > 0 && jamBaris(Number(b.planned_qty) || 0) > (data.jam_per_shift || 0) + 0.001 && (
                            <div className="text-[11px] text-gray-400 mt-0.5">menerus ke shift berikutnya</div>
                          )}
                        </td>
                        <td className="px-3 py-2">
                          <div className="flex items-center gap-2 justify-end">
                            <button onClick={() => pecah(b.kunci)} title="Pecah jadi 2 batch, separuhnya ke shift berikutnya"
                                    className="text-xs text-blue-600 hover:underline dark:text-blue-400">Pecah</button>
                            <button onClick={() => buang(b.kunci)} title="Hapus baris"
                                    className="text-gray-400 hover:text-red-600"><X className="w-3.5 h-3.5" /></button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
                <tfoot className="bg-gray-50 dark:bg-gray-800">
                  <tr>
                    <td className="px-3 py-2 text-gray-500 dark:text-gray-400">Total</td>
                    <td className="px-3 py-2 text-right font-semibold">{angka(totalBaris)}</td>
                    <td className="px-3 py-2 text-gray-500 dark:text-gray-400" colSpan={2}>
                      dari sisa SPK {angka(sisa)} {satuan}
                      {Math.abs(belumTerbagi) > 0.009 && (
                        <span className={belumTerbagi > 0 ? 'text-amber-700 dark:text-amber-300' : 'text-red-600 dark:text-red-400'}>
                          {belumTerbagi > 0 ? ` · ${angka(belumTerbagi)} belum dibagi` : ` · kelebihan ${angka(-belumTerbagi)}`}
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2 text-right text-gray-500 dark:text-gray-400">{angka(jamBaris(totalBaris), 2)}</td>
                    <td className="px-3 py-2"></td>
                  </tr>
                </tfoot>
              </table>
            </div>

            <button onClick={tambah} className="text-sm text-blue-600 hover:underline dark:text-blue-400">+ Tambah batch</button>

            {galat && <div className="p-3 bg-red-50 dark:bg-red-900/20 text-red-700 dark:text-red-300 text-sm rounded-lg">{galat}</div>}
            {peringatan.length > 0 && (
              <div className="p-3 rounded-lg border border-amber-300 bg-amber-50 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-100">
                <div className="font-medium">Batch dibuat, dengan catatan:</div>
                <ul className="mt-1 space-y-0.5">{peringatan.map((p, i) => <li key={i}>· {p}</li>)}</ul>
              </div>
            )}
          </div>
        )}

        <div className="flex items-center justify-end gap-2 p-4 border-t border-gray-200 dark:border-gray-700">
          <button onClick={onClose} className="px-4 py-2 text-sm text-gray-600 dark:text-gray-300">Tutup</button>
          <button
            onClick={simpan}
            disabled={!data?.siap || baris.length === 0 || menyimpan || belumTerbagi < -0.009}
            className="inline-flex items-center gap-2 px-4 py-2 bg-indigo-600 text-white text-sm rounded-lg hover:bg-indigo-700 disabled:opacity-50"
          >
            <CheckCircle2 className="w-4 h-4" />
            {menyimpan ? 'Menyimpan...' : `Buat ${baris.length} batch`}
          </button>
        </div>
      </div>
    </div>
  );
};

const BatchPlanning: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const woFilter = searchParams.get('work_order_id');
  const [batches, setBatches] = useState<Batch[]>([]);
  const [loading, setLoading] = useState(true);
  const [menunggu, setMenunggu] = useState<SpkMenunggu[]>([]);
  const [papanWoId, setPapanWoId] = useState<number | null>(null);
  // Kalau datang dari panel "Batch/SPK terkait" di WorkOrderDetail (Temuan 2,
  // UX_AUDIT_REPORT.md), tampilkan SEMUA status batch WO ini, bukan cuma draft.
  const [statusFilter, setStatusFilter] = useState(woFilter ? '' : 'draft');
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [editingNumberId, setEditingNumberId] = useState<number | null>(null);
  const [numberDraft, setNumberDraft] = useState('');
  const [previewDocId, setPreviewDocId] = useState<number | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Kabar baik perlu tempatnya sendiri - `error` dipakai untuk yang gagal.
  const [info, setInfo] = useState<string | null>(null);
  const [recipesByProduct, setRecipesByProduct] = useState<Record<number, Recipe[]>>({});

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const params: any = {};
      if (statusFilter) params.status = statusFilter;
      if (woFilter) params.work_order_id = woFilter;
      // Kecukupan bahan dihitung dengan memperhitungkan batch draft lain yang
      // antre lebih dulu - batch draft belum menahan stok apa pun.
      params.bahan = 1;
      const res = await axiosInstance.get('/api/batch-scheduling/batches', { params });
      const loadedBatches: Batch[] = res.data.batches || [];
      setBatches(loadedBatches);
      setSelected(new Set());

      // Ambil daftar resep per produk (dropdown "mesin" sekarang sebenarnya dropdown resep -
      // 1 resep = 1 kombinasi mesin+kecepatan+ukuran batch tertentu untuk produk itu).
      const productIds = Array.from(new Set(
        loadedBatches
          .filter((b) => b.status === 'draft' && b.product_id != null)
          .map((b) => b.product_id as number)
      ));
      if (productIds.length > 0) {
        const results = await Promise.all(
          productIds.map((pid) =>
            axiosInstance.get('/api/batch-scheduling/recipes', { params: { product_id: pid } })
              .then((r) => [pid, r.data.recipes || []] as [number, Recipe[]])
              .catch(() => [pid, []] as [number, Recipe[]])
          )
        );
        setRecipesByProduct((prev) => {
          const next = { ...prev };
          for (const [pid, recipes] of results) next[pid] = recipes;
          return next;
        });
      }
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  }, [statusFilter, woFilter]);

  const loadMenunggu = useCallback(async () => {
    try {
      const res = await axiosInstance.get('/api/batch-scheduling/work-orders-menunggu');
      setMenunggu(res.data.work_orders || []);
    } catch (e) {
      console.error(e);
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { loadMenunggu(); }, [loadMenunggu]);

  const toggleSelect = (id: number) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  };

  const toggleSelectAll = () => {
    const eligible = batches.filter((b) => b.status === 'draft').map((b) => b.id);
    setSelected((prev) => (prev.size === eligible.length ? new Set() : new Set(eligible)));
  };

  const handleApprove = async () => {
    if (selected.size === 0) return;
    setError(null);
    try {
      const res = await axiosInstance.post('/api/batch-scheduling/batches/approve', { batch_ids: Array.from(selected) });
      if (res.data.errors?.length) {
        setError(res.data.errors.map((e: any) => `Batch #${e.batch_id}: ${e.error}`).join('; '));
      }
      // Dulu layar ini diam saja setelah approve - tidak ada kabar berhasil,
      // apalagi kabar bahwa bahannya TIDAK disiapkan otomatis. Yang menyetujui
      // batch perlu tahu itu, kalau tidak bahannya ditunggu-tunggu di lini.
      const ok = res.data.approved || [];
      if (ok.length) {
        const alasan = ok.find((b: any) => b.staging_skipped_reason)?.staging_skipped_reason;
        setInfo(`${ok.length} batch disetujui, SPK terbit.`
          + (alasan ? ` Bahannya tidak disiapkan otomatis — buat Permintaan Barang sendiri.` : ''));
      }
      load();
    } catch (e: any) {
      setError(e?.response?.data?.error || 'Gagal approve batch.');
    }
  };

  const handleReschedule = async (batch: Batch, patch: Partial<Pick<Batch, 'scheduled_date' | 'shift_number'>> & { recipe_id?: number }) => {
    setBusyId(batch.id);
    setError(null);
    try {
      await axiosInstance.put(`/api/batch-scheduling/batches/${batch.id}/reschedule`, patch);
      load();
    } catch (e: any) {
      setError(e?.response?.data?.error || 'Gagal menggeser jadwal batch.');
    } finally {
      setBusyId(null);
    }
  };

  const startEditNumber = (batch: Batch) => {
    setEditingNumberId(batch.id);
    setNumberDraft(batch.batch_number);
  };

  const saveNumber = async (batch: Batch) => {
    setError(null);
    try {
      await axiosInstance.put(`/api/batch-scheduling/batches/${batch.id}/batch-number`, { batch_number: numberDraft });
      setEditingNumberId(null);
      load();
    } catch (e: any) {
      setError(e?.response?.data?.error || 'Gagal mengubah nomor batch.');
    }
  };

  const handleReprint = async (batch: Batch) => {
    setBusyId(batch.id);
    setError(null);
    try {
      await axiosInstance.post(`/api/batch-scheduling/batches/${batch.id}/reprint-spk`);
      load();
    } catch (e: any) {
      setError(e?.response?.data?.error || 'Gagal cetak ulang SPK.');
    } finally {
      setBusyId(null);
    }
  };

  const eligibleForApprove = batches.filter((b) => b.status === 'draft').length;

  return (
    <div className="p-4 md:p-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 mb-4">
        <div>
          <div className="fn-label mb-1.5">PRODUKSI · RENCANA BATCH</div>
          <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-gray-900 dark:text-white">Rencana Batch</h1>
          <p className="text-sm text-gray-500 dark:text-gray-400">PPIC membuat batch per SPK, lalu Approve untuk menerbitkan SPK batch.</p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <button
            onClick={() => { load(); loadMenunggu(); }}
            className="inline-flex items-center gap-2 px-4 py-2 border border-gray-300 dark:border-gray-600 text-sm rounded-lg text-gray-700 dark:text-gray-200"
          >
            <RefreshCw className="w-4 h-4" /> Muat ulang
          </button>
          <button
            onClick={handleApprove}
            disabled={selected.size === 0}
            className="inline-flex items-center gap-2 px-4 py-2 bg-green-600 text-white text-sm rounded-lg hover:bg-green-700 disabled:opacity-50"
          >
            <CheckCircle2 className="w-4 h-4" /> Approve ({selected.size})
          </button>
        </div>
      </div>

      {woFilter && (
        <div className="mb-4 p-3 bg-blue-50 dark:bg-blue-900/20 text-blue-800 dark:text-blue-200 text-sm rounded-lg flex items-center justify-between">
          <span>Menampilkan batch/SPK untuk SPK #{woFilter} saja.</span>
          <button onClick={() => setSearchParams({})} className="underline hover:no-underline">Tampilkan semua</button>
        </div>
      )}

      {error && (
        <div className="mb-4 p-3 bg-red-50 dark:bg-red-900/20 text-red-700 dark:text-red-300 text-sm rounded-lg">{error}</div>
      )}

      {info && (
        <div className="mb-4 flex items-start justify-between gap-3 rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800 dark:bg-emerald-900/20 dark:text-emerald-200">
          <span>{info}</span>
          <button type="button" onClick={() => setInfo(null)}
                  className="shrink-0 text-emerald-700 hover:underline dark:text-emerald-300">tutup</button>
        </div>
      )}

      {/* Daftar SPK yang masih menunggu dibuatkan batch. Batch TIDAK lagi lahir
          sendiri (lihat utils/batch_scheduling_algorithm.py): PPIC membuka
          papan hitung per SPK lalu memutuskan pembagiannya. SPK yang belum
          bisa tetap ditampilkan beserta sebabnya - dulu keadaan itu diam
          sepenuhnya dan menghasilkan layar kosong tanpa penjelasan. */}
      {!woFilter && menunggu.length > 0 && (
        <div className="mb-6">
          <div className="flex items-center justify-between mb-2">
            <h2 className="text-sm font-semibold text-gray-900 dark:text-white">
              SPK menunggu dibuatkan batch ({menunggu.length})
            </h2>
          </div>
          <div className="overflow-x-auto border border-gray-200 dark:border-gray-700 rounded-lg">
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 dark:bg-gray-800">
                <tr>
                  <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">SPK</th>
                  <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Produk</th>
                  <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Mesin</th>
                  <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Qty SPK</th>
                  <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Sudah dibatch</th>
                  <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Sisa</th>
                  <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Dibutuhkan</th>
                  <th className="px-3 py-2"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {menunggu.map((w) => (
                  <tr key={w.work_order_id} className={w.siap ? '' : 'bg-amber-50/60 dark:bg-amber-900/10'}>
                    <td className="px-3 py-2 align-top font-medium">{w.wo_number}</td>
                    <td className="px-3 py-2 align-top">
                      <div>{w.product_code}</div>
                      <div className="text-gray-400 text-xs">{w.product_name}</div>
                    </td>
                    <td className="px-3 py-2 align-top">{w.machine_code || <span className="text-gray-400">belum diisi</span>}</td>
                    <td className="px-3 py-2 align-top text-right">{angka(w.qty_total)} {w.uom}</td>
                    <td className="px-3 py-2 align-top text-right text-gray-500 dark:text-gray-400">{angka(w.qty_sudah_dibatch)}</td>
                    <td className="px-3 py-2 align-top text-right font-semibold">{angka(w.qty_sisa)}</td>
                    <td className="px-3 py-2 align-top text-gray-500 dark:text-gray-400">{w.required_date || '-'}</td>
                    <td className="px-3 py-2 align-top text-right">
                      {w.siap ? (
                        <button
                          onClick={() => setPapanWoId(w.work_order_id)}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-indigo-600 text-white text-xs rounded-lg hover:bg-indigo-700"
                        >
                          <Plus className="w-3.5 h-3.5" /> Buat batch
                        </button>
                      ) : (
                        <div className="flex items-start gap-1.5 text-xs text-amber-800 dark:text-amber-200 text-left max-w-sm">
                          <AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />
                          <span>{w.sebab}</span>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <div className="flex items-center gap-2 mb-3">
        <Filter className="w-4 h-4 text-gray-400" />
        {['draft', 'approved', 'in_progress', 'completed', 'unplaceable', ''].map((s) => (
          <button
            key={s || 'all'}
            onClick={() => setStatusFilter(s)}
            className={`px-3 py-1.5 text-xs rounded-full border ${statusFilter === s ? 'bg-gray-900 text-white border-gray-900 dark:bg-gray-100 dark:text-gray-900' : 'border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-300'}`}
          >
            {s ? STATUS_LABEL[s] : 'Semua'}
          </button>
        ))}
      </div>

      <div className="overflow-x-auto border border-gray-200 dark:border-gray-700 rounded-lg">
        <table className="min-w-full text-sm">
          <thead className="bg-gray-50 dark:bg-gray-800">
            <tr>
              <th className="px-3 py-2 text-left">
                <input type="checkbox" checked={selected.size > 0 && selected.size === eligibleForApprove} onChange={toggleSelectAll} />
              </th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Nomor Batch</th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">WO / Produk</th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Mesin</th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Jadwal</th>
              <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Qty</th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Bahan</th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Status</th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">SPK</th>
              <th className="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {loading && (
              <tr><td colSpan={10} className="px-4 py-4"><div className="space-y-2" role="status" aria-label="Memuat data">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-5 w-full" />)}</div></td></tr>
            )}
            {!loading && batches.length === 0 && (
              <tr><td colSpan={10} className="px-3 py-6 text-center text-gray-400">Tidak ada batch</td></tr>
            )}
            {batches.map((b) => (
              <tr key={b.id} className={b.is_over_capacity_warning ? 'bg-amber-50 dark:bg-amber-900/10' : ''}>
                <td className="px-3 py-2 align-top">
                  {b.status === 'draft' && (
                    <input type="checkbox" checked={selected.has(b.id)} onChange={() => toggleSelect(b.id)} />
                  )}
                </td>
                <td className="px-3 py-2 align-top">
                  {editingNumberId === b.id ? (
                    <div className="flex items-center gap-1 flex-wrap">
                      <input
                        value={numberDraft}
                        onChange={(e) => setNumberDraft(e.target.value)}
                        className="w-32 px-2 py-1 border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-900 text-xs"
                      />
                      <button onClick={() => saveNumber(b)} className="text-green-600 text-xs dark:text-green-400">Simpan</button>
                      <button onClick={() => setEditingNumberId(null)} className="text-gray-400 text-xs">Batal</button>
                    </div>
                  ) : (
                    <div className="flex items-center gap-1">
                      {b.nomor_spk && <span className="mr-1 text-xs font-medium text-gray-600 dark:text-gray-300">{b.nomor_spk}</span>}
                      <span className="font-mono">{b.batch_number}</span>
                      <button onClick={() => startEditNumber(b)} title="Edit nomor batch" className="text-gray-400 hover:text-blue-600">
                        <Pencil className="w-3 h-3" />
                      </button>
                    </div>
                  )}
                  {b.is_over_capacity_warning && (
                    <div className="flex items-center gap-1 text-amber-600 text-xs mt-1 dark:text-amber-400">
                      <AlertTriangle className="w-3 h-3" /> Lewat required date SO
                    </div>
                  )}
                </td>
                <td className="px-3 py-2 align-top">
                  <div>{b.wo_number}</div>
                  <div className="text-gray-400 text-xs">{b.product_code} {b.product_name}</div>
                  {['approved', 'in_progress', 'completed'].includes(b.status) && !b.admin_closed && (
                    <Link to={b.jenis_spk ? `/app/production/spk/${b.id}/hasil` : `/app/production/work-orders/${b.work_order_id}/input?batch=${b.id}`}
                      className="mt-1 inline-block rounded bg-emerald-700 px-2 py-0.5 text-xs font-medium text-white hover:bg-emerald-800">
                      Input hasil
                    </Link>
                  )}
                </td>
                <td className="px-3 py-2 align-top">
                  {b.status === 'draft' ? (
                    <select
                      value={b.recipe_id}
                      disabled={busyId === b.id}
                      onChange={(e) => handleReschedule(b, { recipe_id: parseInt(e.target.value, 10) })}
                      className="w-44 px-1.5 py-1 border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-900 text-xs"
                      title="Pilih resep - mesin & kapasitas batch ikut resep yang dipilih"
                    >
                      {(b.product_id != null ? recipesByProduct[b.product_id] : undefined)?.map((r) => (
                        <option key={r.id} value={r.id}>
                          {r.machine_code} - {r.batch_size}pcs @ {r.rate_per_hour}/jam{r.is_default ? ' (default)' : ''}
                        </option>
                      )) ?? <option value={b.recipe_id}>{b.machine_code}</option>}
                    </select>
                  ) : (
                    b.machine_code
                  )}
                </td>
                <td className="px-3 py-2 align-top">
                  {b.status === 'draft' ? (
                    <div className="flex items-center gap-1">
                      <input
                        type="date"
                        value={b.scheduled_date || ''}
                        disabled={busyId === b.id}
                        onChange={(e) => handleReschedule(b, { scheduled_date: e.target.value })}
                        className="px-1 py-1 border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-900 text-xs"
                      />
                      <select
                        value={b.shift_number ?? ''}
                        disabled={busyId === b.id}
                        onChange={(e) => handleReschedule(b, { shift_number: parseInt(e.target.value) })}
                        className="px-1 py-1 border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-900 text-xs"
                      >
                        {[1, 2, 3].map((s) => <option key={s} value={s}>Shift {s}</option>)}
                      </select>
                    </div>
                  ) : (
                    <div className="text-xs">{b.scheduled_date} · Shift {b.shift_number}</div>
                  )}
                </td>
                <td className="px-3 py-2 align-top text-right">
                  {b.planned_qty}{b.realized_qty ? ` / ${b.realized_qty}` : ''}
                </td>
                <td className="px-3 py-2 align-top">
                  {b.material_status === 'kurang' ? (
                    <span
                      className="px-2 py-0.5 rounded-full text-xs font-medium bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300"
                      title={(b.material_shortages || []).map((k) => `${k.nama} kurang ${k.kurang} ${k.uom || ''}`.trim()).join('\n')}
                    >
                      Kurang {(b.material_shortages || []).length > 1 ? `${(b.material_shortages || []).length} bahan` : (b.material_shortages || [])[0]?.nama}
                    </span>
                  ) : b.material_status === 'cukup' ? (
                    <span className="px-2 py-0.5 rounded-full text-xs font-medium bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300">Cukup</span>
                  ) : b.material_status === 'tanpa_bom' ? (
                    <span className="text-xs text-gray-400" title="Produk ini belum punya BOM aktif">belum ada BOM</span>
                  ) : (
                    <span className="text-xs text-gray-400">-</span>
                  )}
                </td>
                <td className="px-3 py-2 align-top">
                  <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_COLOR[b.status] || ''}`}>{STATUS_LABEL[b.status] || b.status}</span>
                </td>
                <td className="px-3 py-2 align-top">
                  {b.spk_document_id ? (
                    <div className="flex items-center gap-1 flex-wrap">
                      <button onClick={() => setPreviewDocId(b.spk_document_id)} className="text-blue-600 hover:underline text-xs flex items-center gap-1 dark:text-blue-400">
                        <Eye className="w-3 h-3" /> Lihat
                      </button>
                      {b.spk_is_outdated && (
                        <button
                          onClick={() => handleReprint(b)}
                          disabled={busyId === b.id}
                          title="SPK usang — nomor batch berubah, cetak ulang"
                          className="text-red-600 hover:underline text-xs flex items-center gap-1 dark:text-red-400"
                        >
                          <Printer className="w-3 h-3" /> Cetak Ulang
                        </button>
                      )}
                    </div>
                  ) : (
                    <span className="text-gray-400 text-xs">—</span>
                  )}
                  {b.spk_is_outdated && (
                    <div className="text-red-600 text-xs font-medium mt-0.5 dark:text-red-400">SPK usang</div>
                  )}
                </td>
                <td className="px-3 py-2"></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {papanWoId != null && (
        <PapanBatch
          workOrderId={papanWoId}
          onClose={() => setPapanWoId(null)}
          onSelesai={() => { load(); loadMenunggu(); }}
        />
      )}

      {previewDocId && <DocumentPreviewModal documentId={previewDocId} onClose={() => setPreviewDocId(null)} />}
    </div>
  );
};

export default BatchPlanning;
