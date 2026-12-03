import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import axiosInstance from '../../utils/axiosConfig';
import RefreshCw from 'lucide-react/dist/esm/icons/refresh-cw'
import ArrowRight from 'lucide-react/dist/esm/icons/arrow-right'
import ChevronDown from 'lucide-react/dist/esm/icons/chevron-down'
import ChevronRight from 'lucide-react/dist/esm/icons/chevron-right'
import Info from 'lucide-react/dist/esm/icons/info'
import { Skeleton } from '../../components/ui/Skeleton';
import JejakProduksiPanel from '../../components/JejakProduksiPanel';

interface BarangRingkas {
  product_code: string | null;
  product_name: string | null;
  quantity: number;
  uom: string | null;
  isi_karton: number | null;
  karton_pesan: number | null;
  sisa_pack_pesan: number | null;
}

interface Baris {
  sales_order_id: number;
  order_number: string;
  customer_name: string | null;
  order_date: string | null;
  required_date: string | null;
  status: string;
  jumlah_barang: number;
  qty_pesan: number;
  qty_dibatch: number;
  qty_realisasi: number;
  karton_pesan: number;
  karton_jadi: number;
  isi_karton_belum_tahu: number;
  jumlah_spk: number;
  batch: { total: number; draft: number; jalan: number; ditutup: number };
  barang: BarangRingkas[];
  langkah_berikut: { judul: string; tautan: string | null; siapa: string | null };
}

const STATUS_SO: Record<string, { label: string; warna: string }> = {
  draft: { label: 'Draft', warna: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200' },
  pending: { label: 'Menunggu', warna: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200' },
  confirmed: { label: 'Dikonfirmasi', warna: 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300' },
  in_production: { label: 'Produksi', warna: 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300' },
  completed: { label: 'Selesai', warna: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300' },
  cancelled: { label: 'Dibatalkan', warna: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300' },
};

// Empat pintu yang dipakai PPIC tiap hari. Ditaruh menetap di atas supaya bisa
// dituju kapan saja, bukan hanya lewat "langkah berikutnya" (2026-12-02).
const PINTU = [
  { label: 'Rencana Produksi', href: '/app/production/planning' },
  { label: 'Rencana Batch', href: '/app/production/batch-planning' },
  { label: 'Input Hasil Batch', href: '/app/production/input' },
  { label: 'Tutup Batch', href: '/app/production/batch-close' },
];

const angka = (v: number | null | undefined) =>
  v == null ? '—' : v.toLocaleString('id-ID', { maximumFractionDigits: 2 });

/** Jejak Produksi: semua SO dari sisi produksi, TANPA nilai harga.
 *
 *  Harga tidak ikut dikirim backend (endpoint /api/production/jejak-so), bukan
 *  disembunyikan di layar - pola yang sama dengan cetak SO untuk produksi. */
const JejakProduksi: React.FC = () => {
  const [baris, setBaris] = useState<Baris[]>([]);
  const [memuat, setMemuat] = useState(true);
  const [galat, setGalat] = useState<string | null>(null);
  const [status, setStatus] = useState('');
  const [cari, setCari] = useState('');
  const [terbuka, setTerbuka] = useState<number | null>(null);

  const muat = useCallback(async () => {
    setMemuat(true);
    setGalat(null);
    try {
      const r = await axiosInstance.get('/api/production/jejak-so', {
        params: status ? { status } : {},
      });
      setBaris(r.data.orders || []);
    } catch (e: any) {
      setGalat(e?.response?.data?.error || 'Gagal memuat jejak produksi.');
    } finally {
      setMemuat(false);
    }
  }, [status]);

  useEffect(() => { muat(); }, [muat]);

  const tampil = useMemo(() => {
    const k = cari.trim().toLowerCase();
    if (!k) return baris;
    return baris.filter((b) =>
      (b.order_number || '').toLowerCase().includes(k)
      || (b.customer_name || '').toLowerCase().includes(k)
      || b.barang.some((x) => `${x.product_code} ${x.product_name}`.toLowerCase().includes(k)));
  }, [baris, cari]);

  const belumTahuIsi = baris.reduce((a, b) => a + b.isi_karton_belum_tahu, 0);

  return (
    <div className="p-4 md:p-6">
      <div className="flex flex-col md:flex-row md:items-start justify-between gap-3 mb-4">
        <div>
          <div className="fn-label mb-1.5">PRODUKSI · JEJAK</div>
          <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-gray-900 dark:text-white">
            Jejak Produksi
          </h1>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Semua pesanan penjualan dari sisi produksi — jadi berapa karton, sudah turun jadi
            apa, dan langkah berikutnya di layar mana. Tanpa nilai harga.
          </p>
        </div>
        <button onClick={muat}
                className="inline-flex items-center gap-2 px-3 py-2 border border-gray-300 dark:border-gray-600 text-sm rounded-lg text-gray-700 dark:text-gray-200">
          <RefreshCw className="w-4 h-4" /> Muat ulang
        </button>
      </div>

      <div className="mb-4 flex flex-wrap items-center gap-2">
        {PINTU.map((p) => (
          <Link key={p.href} to={p.href}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 border border-gray-300 dark:border-gray-600 text-xs rounded-lg text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-800">
            {p.label} <ArrowRight className="w-3 h-3" />
          </Link>
        ))}
      </div>

      <div className="mb-4 flex flex-wrap items-end gap-2">
        <label className="text-sm">
          <div className="text-xs text-gray-500 dark:text-gray-400 mb-1">Status SO</div>
          <select value={status} onChange={(e) => setStatus(e.target.value)}
                  className="px-2 py-1.5 border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-900 text-sm">
            <option value="">Semua</option>
            {Object.entries(STATUS_SO).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
        </label>
        <label className="text-sm flex-1 min-w-[200px]">
          <div className="text-xs text-gray-500 dark:text-gray-400 mb-1">Cari</div>
          <input value={cari} onChange={(e) => setCari(e.target.value)}
                 placeholder="nomor SO, pelanggan, atau barang"
                 className="w-full px-3 py-1.5 border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-900 text-sm" />
        </label>
      </div>

      {galat && <div className="mb-4 p-3 bg-red-50 dark:bg-red-900/20 text-red-700 dark:text-red-300 text-sm rounded-lg">{galat}</div>}

      {!memuat && belumTahuIsi > 0 && (
        <div className="mb-4 flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-100">
          <Info className="w-4 h-4 mt-0.5 shrink-0" />
          <div>
            {belumTahuIsi} baris barang belum diketahui isi per kartonnya, jadi jumlah kartonnya
            tidak bisa dihitung. Isi di BOM aktif atau data kemasan produknya.
          </div>
        </div>
      )}

      <div className="overflow-x-auto border border-gray-200 dark:border-gray-700 rounded-lg">
        <table className="min-w-full text-sm">
          <thead className="bg-gray-50 dark:bg-gray-800">
            <tr>
              <th className="px-3 py-2 w-8"></th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">SO</th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Pelanggan</th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Dibutuhkan</th>
              <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Dipesan</th>
              <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Karton</th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">SPK / Batch</th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Status</th>
              <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Langkah berikutnya</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {memuat && (
              <tr><td colSpan={9} className="px-4 py-4">
                <div className="space-y-2" role="status" aria-label="Memuat data">
                  {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-6 w-full" />)}
                </div>
              </td></tr>
            )}
            {!memuat && tampil.length === 0 && (
              <tr><td colSpan={9} className="px-3 py-6 text-center text-gray-400">
                {baris.length === 0 ? 'Belum ada pesanan penjualan.' : 'Tidak ada yang cocok.'}
              </td></tr>
            )}
            {tampil.map((b) => {
              const st = STATUS_SO[b.status] || { label: b.status, warna: 'bg-gray-100 text-gray-700' };
              const buka = terbuka === b.sales_order_id;
              return (
                <React.Fragment key={b.sales_order_id}>
                  <tr className="hover:bg-gray-50 dark:hover:bg-gray-800/40">
                    <td className="px-3 py-2 align-top">
                      <button onClick={() => setTerbuka(buka ? null : b.sales_order_id)}
                              className="text-gray-400 hover:text-gray-700 dark:hover:text-gray-200"
                              aria-label={buka ? 'Tutup rincian' : 'Buka rincian'}>
                        {buka ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
                      </button>
                    </td>
                    <td className="px-3 py-2 align-top">
                      <button onClick={() => setTerbuka(buka ? null : b.sales_order_id)}
                              className="font-medium text-primary-600 hover:underline dark:text-primary-400">
                        {b.order_number}
                      </button>
                      <div className="text-xs text-gray-400">{b.order_date}</div>
                    </td>
                    <td className="px-3 py-2 align-top">{b.customer_name || '—'}</td>
                    <td className="px-3 py-2 align-top text-gray-500 dark:text-gray-400">{b.required_date || '—'}</td>
                    <td className="px-3 py-2 align-top text-right tabular-nums">
                      {angka(b.qty_pesan)}
                      <div className="text-[11px] text-gray-400">{b.jumlah_barang} barang</div>
                    </td>
                    <td className="px-3 py-2 align-top text-right tabular-nums">
                      {b.karton_pesan ? angka(b.karton_pesan) : '—'}
                      {b.karton_jadi > 0 && (
                        <div className="text-[11px] text-emerald-600 dark:text-emerald-400">
                          jadi {angka(b.karton_jadi)}
                        </div>
                      )}
                      {b.isi_karton_belum_tahu > 0 && (
                        <div className="text-[11px] text-amber-600 dark:text-amber-400">
                          {b.isi_karton_belum_tahu} tanpa isi karton
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-2 align-top text-xs text-gray-500 dark:text-gray-400">
                      {b.jumlah_spk} SPK · {b.batch.total} batch
                      {b.batch.draft > 0 && <div>{b.batch.draft} draft</div>}
                      {b.batch.jalan > 0 && <div>{b.batch.jalan} jalan</div>}
                      {b.batch.ditutup > 0 && <div>{b.batch.ditutup} ditutup</div>}
                    </td>
                    <td className="px-3 py-2 align-top">
                      <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${st.warna}`}>{st.label}</span>
                    </td>
                    <td className="px-3 py-2 align-top text-right">
                      {b.langkah_berikut.siapa && (
                        <div className="text-[11px] uppercase tracking-wide text-gray-400">{b.langkah_berikut.siapa}</div>
                      )}
                      {b.langkah_berikut.tautan ? (
                        <Link to={b.langkah_berikut.tautan}
                              className="inline-flex items-center gap-1 px-2.5 py-1 bg-indigo-600 text-white text-xs rounded-lg hover:bg-indigo-700">
                          {b.langkah_berikut.judul} <ArrowRight className="w-3 h-3" />
                        </Link>
                      ) : (
                        <span className="text-xs text-gray-500 dark:text-gray-400">{b.langkah_berikut.judul}</span>
                      )}
                    </td>
                  </tr>
                  {buka && (
                    <tr>
                      <td colSpan={9} className="px-3 py-3 bg-gray-50 dark:bg-gray-900/40">
                        <JejakProduksiPanel salesOrderId={b.sales_order_id} jalur="produksi" />
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
};

export default JejakProduksi;
