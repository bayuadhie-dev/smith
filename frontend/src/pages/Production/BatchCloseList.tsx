import { useState, useEffect, useMemo } from 'react';
import { Link } from 'react-router-dom';
import axiosInstance from '../../utils/axiosConfig';
import { LockClosedIcon, CheckCircleIcon } from '@heroicons/react/24/outline';
import { useListTools, type ListColumn } from '../../hooks/useListTools';
import { ListToolbar, SortTh } from '../../components/ui/ListTools';
import { Skeleton } from '../../components/ui/Skeleton';

interface Baris {
  id: number;
  batch_number: string;
  wo_number: string | null;
  product_name: string | null;
  scheduled_date: string | null;
  shift_number: number | null;
  machine_code: string | null;
  uom: string | null;
  status: string;
  planned_qty: number;
  realized_qty: number;
  admin_closed: boolean;
  admin_closed_at: string | null;
}

const STATUS_LABEL: Record<string, string> = {
  draft: 'Draft', approved: 'Disetujui', in_progress: 'Berjalan',
  completed: 'Selesai', cancelled: 'Dibatalkan', unplaceable: 'Belum Terjadwal',
};

type Saringan = 'siap' | 'berjalan' | 'ditutup';

const SARINGAN: { key: Saringan; label: string; cocok: (b: Baris) => boolean }[] = [
  // Yang dicari Admin Closing: batch yang produksinya sudah selesai tapi
  // bahan aktual, waste, dan packing-nya belum dikonfirmasi.
  { key: 'siap', label: 'Siap ditutup', cocok: (b) => !b.admin_closed && b.status === 'completed' },
  { key: 'berjalan', label: 'Masih berjalan', cocok: (b) => !b.admin_closed && !['completed', 'cancelled'].includes(b.status) },
  { key: 'ditutup', label: 'Sudah ditutup', cocok: (b) => b.admin_closed },
];

const COLUMNS: ListColumn<Baris>[] = [
  { key: 'batch_number', label: 'No. Batch', value: (b) => b.batch_number },
  { key: 'wo_number', label: 'No. SPK', value: (b) => b.wo_number },
  { key: 'product_name', label: 'Produk', value: (b) => b.product_name },
  { key: 'machine_code', label: 'Mesin', value: (b) => b.machine_code },
  { key: 'scheduled_date', label: 'Tanggal', value: (b) => b.scheduled_date, type: 'date' },
  { key: 'planned_qty', label: 'Rencana', value: (b) => b.planned_qty, type: 'number' },
  { key: 'realized_qty', label: 'Realisasi', value: (b) => b.realized_qty, type: 'number' },
  { key: 'status', label: 'Status', value: (b) => b.status, exportValue: (b) => STATUS_LABEL[b.status] || b.status },
  { key: 'admin_closed', label: 'Penutupan', value: (b) => (b.admin_closed ? 1 : 0), exportValue: (b) => (b.admin_closed ? 'Sudah ditutup' : 'Belum ditutup') },
];

export default function BatchCloseList() {
  const [semua, setSemua] = useState<Baris[]>([]);
  const [memuat, setMemuat] = useState(true);
  const [saringan, setSaringan] = useState<Saringan>('siap');

  useEffect(() => {
    setMemuat(true);
    axiosInstance.get('/api/production/batches/records', { params: { page: 1, per_page: 1000 } })
      .then((r) => setSemua(r.data.items || []))
      .finally(() => setMemuat(false));
  }, []);

  const jumlah = useMemo(() => {
    const n: Record<Saringan, number> = { siap: 0, berjalan: 0, ditutup: 0 };
    for (const s of SARINGAN) n[s.key] = semua.filter(s.cocok).length;
    return n;
  }, [semua]);

  const baris = useMemo(() => {
    const s = SARINGAN.find((x) => x.key === saringan)!;
    return semua.filter(s.cocok);
  }, [semua, saringan]);

  const tools = useListTools<Baris>(baris, COLUMNS, {
    filename: 'Tutup_Batch', initialSort: { key: 'scheduled_date', dir: 'desc' },
  });

  return (
    <div className="space-y-6">
      <div className="flex items-center flex-wrap justify-between gap-3">
        <div>
          <div className="fn-label mb-1.5">PRODUKSI · BATCH</div>
          <h1 className="text-[28px] font-semibold text-gray-900 dark:text-white tracking-tight leading-tight">Tutup Batch</h1>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Konfirmasi bahan aktual, waste, dan packing per batch. SPK baru boleh ditutup setelah
            semua batch-nya ditutup.
          </p>
        </div>
      </div>

      <div className="flex gap-1 border-b border-gray-200 dark:border-gray-700 overflow-x-auto">
        {SARINGAN.map((s) => (
          <button
            key={s.key}
            onClick={() => setSaringan(s.key)}
            className={`px-4 py-2 text-sm font-medium whitespace-nowrap border-b-2 transition-colors ${
              saringan === s.key
                ? 'border-blue-600 text-blue-600 dark:text-blue-400'
                : 'border-transparent text-gray-500 hover:text-gray-700 dark:text-gray-400 dark:hover:text-gray-200'
            }`}
          >
            {s.label} ({jumlah[s.key]})
          </button>
        ))}
      </div>

      <ListToolbar tools={tools} placeholder="Cari nomor batch, SPK, atau produk" />

      <div className="bg-white dark:bg-gray-800 rounded-2xl shadow-md overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-gray-500 dark:text-gray-400 border-b border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-900/40">
                <SortTh tools={tools} col="batch_number" className="px-4 py-3">No. Batch</SortTh>
                <SortTh tools={tools} col="wo_number" className="px-4 py-3">No. SPK</SortTh>
                <SortTh tools={tools} col="product_name" className="px-4 py-3">Produk</SortTh>
                <SortTh tools={tools} col="machine_code" className="px-4 py-3">Mesin</SortTh>
                <SortTh tools={tools} col="scheduled_date" className="px-4 py-3">Jadwal</SortTh>
                <SortTh tools={tools} col="planned_qty" align="right" className="px-4 py-3 text-right">Rencana</SortTh>
                <SortTh tools={tools} col="realized_qty" align="right" className="px-4 py-3 text-right">Realisasi</SortTh>
                <SortTh tools={tools} col="status" className="px-4 py-3">Status</SortTh>
                <th className="px-4 py-3 text-right">Aksi</th>
              </tr>
            </thead>
            <tbody key={tools.rowsKey} className="ui-rows divide-y divide-gray-100 dark:divide-gray-700">
              {memuat ? (
                <tr><td colSpan={9} className="px-4 py-4">
                  <div className="space-y-2" role="status" aria-label="Memuat data">
                    {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-5 w-full" />)}
                  </div>
                </td></tr>
              ) : tools.rows.length === 0 ? (
                <tr><td colSpan={9} className="text-center py-8 text-gray-500 dark:text-gray-400">
                  {saringan === 'siap'
                    ? 'Tidak ada batch yang siap ditutup. Batch muncul di sini setelah produksinya selesai.'
                    : tools.total === 0 ? 'Belum ada batch.' : 'Tidak ada batch yang cocok.'}
                </td></tr>
              ) : tools.rows.map((b) => (
                <tr key={b.id} className="hover:bg-gray-50 dark:hover:bg-gray-700/40">
                  <td className="px-4 py-3 font-medium text-gray-900 dark:text-white">{b.batch_number}</td>
                  <td className="px-4 py-3 text-gray-500 dark:text-gray-400">{b.wo_number || '-'}</td>
                  <td className="px-4 py-3">{b.product_name || '-'}</td>
                  <td className="px-4 py-3 text-gray-500 dark:text-gray-400">{b.machine_code || '-'}</td>
                  <td className="px-4 py-3 text-gray-500 dark:text-gray-400">
                    {b.scheduled_date || '-'}
                    {b.shift_number ? <span className="text-xs"> · shift {b.shift_number}</span> : null}
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums">{b.planned_qty.toLocaleString('id-ID')}</td>
                  <td className="px-4 py-3 text-right tabular-nums">
                    {b.realized_qty.toLocaleString('id-ID')}
                    {b.realized_qty < b.planned_qty && (
                      <div className="text-[11px] text-amber-600 dark:text-amber-400">
                        kurang {(b.planned_qty - b.realized_qty).toLocaleString('id-ID')} {b.uom || ''}
                      </div>
                    )}
                  </td>
                  <td className="px-4 py-3">
                    {b.admin_closed ? (
                      <span className="inline-flex items-center gap-1 text-xs text-emerald-600 dark:text-emerald-400">
                        <CheckCircleIcon className="h-3.5 w-3.5" /> Ditutup
                        {b.admin_closed_at ? ` ${b.admin_closed_at.slice(0, 10)}` : ''}
                      </span>
                    ) : (
                      <span className="text-xs text-gray-500 dark:text-gray-400">{STATUS_LABEL[b.status] || b.status}</span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <Link
                      to={`/app/production/batches/${b.id}/close`}
                      className="inline-flex items-center gap-1 text-primary-600 hover:underline text-xs font-medium dark:text-primary-400"
                    >
                      <LockClosedIcon className="h-3.5 w-3.5" /> {b.admin_closed ? 'Lihat' : 'Tutup'}
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
