import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import axiosInstance from '../utils/axiosConfig';
import ArrowRight from 'lucide-react/dist/esm/icons/arrow-right'
import AlertTriangle from 'lucide-react/dist/esm/icons/alert-triangle'
import { Skeleton } from './ui/Skeleton';

interface LangkahBerikut {
  judul: string;
  keterangan: string;
  tautan: string | null;
  siapa: string | null;
}

interface Anak {
  work_order_id: number;
  wo_number: string;
  status: string;
  package_role: string | null;
  package_role_label: string | null;
  product_name: string | null;
  quantity: number;
  uom: string | null;
}

interface Spk {
  work_order_id: number;
  wo_number: string;
  jenis_spk?: string | null;
  product_code: string | null;
  product_name: string | null;
  quantity: number;
  uom: string | null;
  status: string;
  machine_code: string | null;
  required_date: string | null;
  batch: {
    total: number;
    per_status: Record<string, number>;
    qty_dibatch: number;
    qty_realisasi: number;
    belum_ditutup: number;
    sudah_ditutup: number;
  };
  langkah_berikut: LangkahBerikut;
  anak: Anak[];
}

interface Karton {
  isi_karton: number | null;
  sumber_isi_karton: string | null;
  sebab: string | null;
  karton_pesan: number | null;
  sisa_pack_pesan: number | null;
  karton_jadi: number | null;
  sisa_pack_jadi: number | null;
}

interface Barang {
  product_id: number;
  product_code: string | null;
  product_name: string | null;
  uom: string | null;
  qty_pesan: number;
  qty_spk: number;
  qty_jadi: number;
  karton: Karton;
}

interface Jejak {
  order_number: string;
  status: string;
  barang: Barang[];
  rencana: {
    production_plan_id: number;
    plan_number: string;
    product_name: string | null;
    planned_quantity: number;
    uom: string | null;
    status: string;
    machine_code: string | null;
  }[];
  spk: Spk[];
  belum_jadi_spk: {
    product_code: string | null;
    product_name: string | null;
    qty_belum_spk: number;
    uom: string | null;
    sebab: string | null;
  }[];
  purchase_requisition: {
    id: number;
    pr_number: string;
    status: string;
    jumlah_item: number;
    bisa_diedit: boolean;
  }[];
}

const angka = (v: number | null | undefined) =>
  v == null ? '—' : v.toLocaleString('id-ID', { maximumFractionDigits: 2 });

const STATUS_SPK: Record<string, string> = {
  planned: 'Direncanakan', released: 'Dirilis', in_progress: 'Berjalan',
  completed: 'Selesai', cancelled: 'Dibatalkan',
};

/** Jejak SO -> produksi. PPIC bingung bukan karena rantainya tidak ada, tapi
 *  karena tidak ada satu layar pun yang memperlihatkannya: SO dikonfirmasi,
 *  lalu entah jadi apa dan harus dilanjutkan di layar mana (2026-12-02). */
const JejakProduksiPanel: React.FC<{
  salesOrderId: number;
  /** 'sales' (bawaan) atau 'produksi' - jalur produksi dipakai layar Jejak
   *  Produksi supaya PPIC tidak butuh izin penjualan. Dua-duanya tanpa harga. */
  jalur?: 'sales' | 'produksi';
}> = ({ salesOrderId, jalur = 'sales' }) => {
  const [data, setData] = useState<Jejak | null>(null);
  const [memuat, setMemuat] = useState(true);

  useEffect(() => {
    let batal = false;
    setMemuat(true);
    const alamat = jalur === 'produksi'
      ? `/api/production/jejak-so/${salesOrderId}`
      : `/api/sales/orders/${salesOrderId}/jejak-produksi`;
    axiosInstance.get(alamat)
      .then((r) => !batal && setData(r.data))
      .catch(() => !batal && setData(null))
      .finally(() => !batal && setMemuat(false));
    return () => { batal = true; };
  }, [salesOrderId, jalur]);

  if (memuat) {
    return (
      <div className="bg-white dark:bg-gray-800 rounded-2xl shadow-md p-5 space-y-2">
        <Skeleton className="h-5 w-48" />
        <Skeleton className="h-4 w-full" />
      </div>
    );
  }
  if (!data) return null;

  const adaApaApa = (data.barang?.length || 0) > 0 || data.spk.length > 0 || data.rencana.length > 0
    || data.belum_jadi_spk.length > 0 || data.purchase_requisition.length > 0;
  if (!adaApaApa) return null;

  return (
    <div className="bg-white dark:bg-gray-800 rounded-2xl shadow-md p-5 space-y-4">
      <div>
        <h3 className="text-lg font-medium text-gray-900 dark:text-white">Jejak ke Produksi</h3>
        <p className="text-sm text-gray-500 dark:text-gray-400">
          Apa saja yang lahir dari pesanan ini, dan langkah berikutnya ada di layar mana.
        </p>
      </div>

      {/* Rantainya, supaya urutannya kelihatan sekali lihat. */}
      <div className="flex items-center gap-1.5 flex-wrap text-xs text-gray-500 dark:text-gray-400">
        {['Sales Order', 'Rencana Produksi', 'SPK', 'Batch', 'SPK batch terbit', 'Hasil shift', 'Tutup'].map((t, i) => (
          <React.Fragment key={t}>
            {i > 0 && <ArrowRight className="w-3 h-3 shrink-0" />}
            <span className={i === 0 ? 'font-medium text-gray-900 dark:text-white' : ''}>{t}</span>
          </React.Fragment>
        ))}
      </div>

      {data.barang?.length > 0 && (
        <div>
          <div className="fn-label mb-1.5">BARANG & PEMBAGIAN KARTON</div>
          <div className="overflow-x-auto border border-gray-200 dark:border-gray-700 rounded-lg">
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 dark:bg-gray-800">
                <tr>
                  <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Barang</th>
                  <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Dipesan</th>
                  <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Isi/karton</th>
                  <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Jadi karton</th>
                  <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Sisa pack</th>
                  <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Sudah jadi</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {data.barang.map((b) => (
                  <tr key={b.product_id}>
                    <td className="px-3 py-2">
                      <div>{b.product_code}</div>
                      <div className="text-xs text-gray-400">{b.product_name}</div>
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">{angka(b.qty_pesan)} {b.uom}</td>
                    <td className="px-3 py-2 text-right tabular-nums">
                      {b.karton.isi_karton ?? '—'}
                      {b.karton.sumber_isi_karton && (
                        <div className="text-[11px] text-gray-400">{b.karton.sumber_isi_karton}</div>
                      )}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums font-semibold">
                      {b.karton.karton_pesan == null ? '—' : angka(b.karton.karton_pesan)}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">
                      {b.karton.sisa_pack_pesan == null ? '—' : `${angka(b.karton.sisa_pack_pesan)} ${b.uom || ''}`}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">
                      {angka(b.qty_jadi)} {b.uom}
                      {b.karton.karton_jadi != null && b.karton.karton_jadi > 0 && (
                        <div className="text-[11px] text-gray-400">{angka(b.karton.karton_jadi)} karton</div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.barang.some((b) => b.karton.sebab) && (
            <p className="mt-1.5 text-xs text-amber-700 dark:text-amber-300">
              {data.barang.find((b) => b.karton.sebab)?.karton.sebab}
            </p>
          )}
        </div>
      )}

      {data.belum_jadi_spk.length > 0 && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm dark:border-amber-700 dark:bg-amber-900/20">
          <div className="flex items-start gap-2 text-amber-900 dark:text-amber-100">
            <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
            <div>
              <div className="font-medium">Belum turun jadi SPK</div>
              <ul className="mt-1 space-y-1">
                {data.belum_jadi_spk.map((b) => (
                  <li key={b.product_code || b.product_name}>
                    {b.product_code} {b.product_name} — {angka(b.qty_belum_spk)} {b.uom}
                    {b.sebab && <div className="text-xs">{b.sebab}</div>}
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      )}

      {data.rencana.length > 0 && (
        <div>
          <div className="fn-label mb-1.5">RENCANA PRODUKSI</div>
          <ul className="space-y-1 text-sm">
            {data.rencana.map((r) => (
              <li key={r.production_plan_id} className="flex items-center gap-2 flex-wrap">
                <Link to="/app/production/planning" className="text-primary-600 hover:underline dark:text-primary-400">
                  {r.plan_number}
                </Link>
                <span className="text-gray-500 dark:text-gray-400">
                  {r.product_name} · {angka(r.planned_quantity)} {r.uom}
                  {r.machine_code ? ` · ${r.machine_code}` : ''} · {r.status}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {data.spk.length > 0 && (
        <div className="space-y-3">
          <div className="fn-label">SPK / WORK ORDER</div>
          {data.spk.map((w) => (
            <div key={w.work_order_id} className="rounded-lg border border-gray-200 p-3 dark:border-gray-700">
              <div className="flex items-start justify-between gap-3 flex-wrap">
                <div>
                  <Link to={w.jenis_spk ? `/app/production/spk/${w.work_order_id}` : `/app/production/work-orders/${w.work_order_id}`}
                        className="font-medium text-primary-600 hover:underline dark:text-primary-400">
                    {w.wo_number}
                  </Link>
                  <div className="text-sm text-gray-500 dark:text-gray-400">
                    {w.product_code} {w.product_name} · {angka(w.quantity)} {w.uom}
                    {w.machine_code ? ` · ${w.machine_code}` : ' · mesin belum diisi'}
                  </div>
                  <div className="text-xs text-gray-400">
                    {STATUS_SPK[w.status] || w.status}
                    {w.required_date ? ` · dibutuhkan ${w.required_date}` : ''}
                    {w.batch.total > 0 && ` · ${w.batch.total} batch, ${angka(w.batch.qty_dibatch)} ${w.uom} terbagi`}
                    {w.batch.qty_realisasi > 0 && `, realisasi ${angka(w.batch.qty_realisasi)}`}
                  </div>
                </div>
                <div className="text-right">
                  {w.langkah_berikut.siapa && (
                    <div className="text-[11px] uppercase tracking-wide text-gray-400">
                      {w.langkah_berikut.siapa}
                    </div>
                  )}
                  {w.langkah_berikut.tautan ? (
                    <Link to={w.langkah_berikut.tautan}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-indigo-600 text-white text-xs rounded-lg hover:bg-indigo-700">
                      {w.langkah_berikut.judul} <ArrowRight className="w-3 h-3" />
                    </Link>
                  ) : (
                    <span className="text-xs text-gray-500 dark:text-gray-400">{w.langkah_berikut.judul}</span>
                  )}
                </div>
              </div>
              <div className="mt-2 text-xs text-gray-500 dark:text-gray-400">{w.langkah_berikut.keterangan}</div>

              {w.anak.length > 0 && (
                <div className="mt-2 border-t border-gray-100 pt-2 dark:border-gray-700">
                  <div className="text-[11px] uppercase tracking-wide text-gray-400 mb-1">SPK turunan</div>
                  <ul className="space-y-0.5 text-xs">
                    {w.anak.map((a) => (
                      <li key={a.work_order_id}>
                        <Link to={`/app/production/work-orders/${a.work_order_id}`}
                              className="text-primary-600 hover:underline dark:text-primary-400">
                          {a.wo_number}
                        </Link>
                        <span className="text-gray-500 dark:text-gray-400">
                          {' '}· {a.package_role_label || a.package_role} · {a.product_name} ·{' '}
                          {angka(a.quantity)} {a.uom} · {STATUS_SPK[a.status] || a.status}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {data.purchase_requisition.length > 0 && (
        <div>
          <div className="fn-label mb-1.5">PR KEKURANGAN BAHAN</div>
          <ul className="space-y-1 text-sm">
            {data.purchase_requisition.map((p) => (
              <li key={p.id} className="flex items-center gap-2 flex-wrap">
                <Link to={`/app/purchasing/requisitions/${p.id}`}
                      className="text-primary-600 hover:underline dark:text-primary-400">
                  {p.pr_number}
                </Link>
                <span className="text-gray-500 dark:text-gray-400">
                  {p.jumlah_item} item · {p.status}
                  {p.bisa_diedit ? ' · masih bisa diedit purchasing' : ''}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
};

export default JejakProduksiPanel;
