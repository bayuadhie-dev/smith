import React, { useCallback, useEffect, useState } from 'react';
import axiosInstance from '../../utils/axiosConfig';
import RefreshCw from 'lucide-react/dist/esm/icons/refresh-cw'
import Save from 'lucide-react/dist/esm/icons/save'
import Info from 'lucide-react/dist/esm/icons/info'
import { Skeleton } from '../../components/ui/Skeleton';
import { NumberInput } from '../../components/ui/NumberInput';

interface EfisiensiResep {
  recipe_id: number;
  product_code: string | null;
  product_name: string | null;
  uom: string | null;
  rate_per_hour: number | null;
  batch_size: number | null;
  is_default: boolean;
  efisiensi: number | null;
  sebab: string | null;
}

interface EfisiensiNyata {
  ada_data: boolean;
  sebab: string | null;
  jumlah_shift: number;
  baris_satuan_lain?: number;
  jam_rencana?: number;
  jam_jalan?: number;
  jam_mati?: number;
  qty?: number;
  satuan?: string | null;
  ketersediaan?: number | null;
  performa?: number | null;
  mutu?: number | null;
  oee?: number | null;
  hasil_per_jam?: number | null;
}

interface BarisMesin {
  machine_id: number;
  code: string;
  name: string;
  machine_type: string | null;
  status: string | null;
  machine_number: string | null;
  kapasitas_per_jam: number | null;
  satuan: string | null;
  capacity_uom: string | null;
  target_efisiensi: number | null;
  jam_per_shift: number;
  jumlah_shift: number;
  hari_kerja: boolean;
  sumber_kalender: string;
  kapasitas_per_shift: number | null;
  kapasitas_per_hari: number | null;
  kapasitas_efektif_per_hari: number | null;
  resep: EfisiensiResep[];
  nyata: EfisiensiNyata;
}

type Draft = { capacity_per_hour: string; capacity_uom: string; target_efficiency: string };

const SATUAN_PILIHAN = ['PCK/jam', 'PCS/jam', 'KG/jam', 'METER/jam', 'ROLL/jam', 'CTN/jam'];

const angka = (v: number | null | undefined, desimal = 0) =>
  v == null ? '—' : v.toLocaleString('id-ID', { minimumFractionDigits: desimal, maximumFractionDigits: desimal });

const persen = (v: number | null | undefined) => (v == null ? '—' : `${angka(v, 2)}%`);

/** Warna hanya untuk angka yang benar-benar diukur. Tidak ada nilai bawaan:
 *  mesin tanpa catatan produksi tampil "belum ada data", bukan 0% atau 100%. */
const warnaPersen = (v: number | null | undefined, target: number | null) => {
  if (v == null) return 'text-gray-400';
  if (target != null) return v >= target ? 'text-emerald-600 dark:text-emerald-400' : 'text-amber-600 dark:text-amber-400';
  return 'text-gray-900 dark:text-white';
};

const MachineCapacity: React.FC = () => {
  const [baris, setBaris] = useState<BarisMesin[]>([]);
  const [memuat, setMemuat] = useState(true);
  const [draft, setDraft] = useState<Record<number, Draft>>({});
  const [menyimpan, setMenyimpan] = useState<number | null>(null);
  const [galat, setGalat] = useState<string | null>(null);
  const [kabar, setKabar] = useState<string | null>(null);
  const hariIni = new Date().toISOString().slice(0, 10);
  const [dari, setDari] = useState(() => {
    const d = new Date();
    d.setDate(d.getDate() - 30);
    return d.toISOString().slice(0, 10);
  });
  const [sampai, setSampai] = useState(hariIni);

  const muat = useCallback(async () => {
    setMemuat(true);
    setGalat(null);
    try {
      const r = await axiosInstance.get('/api/production/machines/kapasitas', {
        params: { dari, sampai },
      });
      setBaris(r.data.machines || []);
      setDraft({});
    } catch (e: any) {
      setGalat(e?.response?.data?.error || 'Gagal memuat kapasitas mesin.');
    } finally {
      setMemuat(false);
    }
  }, [dari, sampai]);

  useEffect(() => { muat(); }, [muat]);

  const nilai = (m: BarisMesin): Draft => draft[m.machine_id] || {
    capacity_per_hour: m.kapasitas_per_jam == null ? '' : String(m.kapasitas_per_jam),
    capacity_uom: m.capacity_uom || '',
    target_efficiency: m.target_efisiensi == null ? '' : String(m.target_efisiensi),
  };

  const ubah = (m: BarisMesin, patch: Partial<Draft>) =>
    setDraft((prev) => ({ ...prev, [m.machine_id]: { ...nilai(m), ...patch } }));

  const berubah = (m: BarisMesin) => {
    const d = draft[m.machine_id];
    if (!d) return false;
    const asli = {
      capacity_per_hour: m.kapasitas_per_jam == null ? '' : String(m.kapasitas_per_jam),
      capacity_uom: m.capacity_uom || '',
      target_efficiency: m.target_efisiensi == null ? '' : String(m.target_efisiensi),
    };
    return d.capacity_per_hour !== asli.capacity_per_hour
      || d.capacity_uom !== asli.capacity_uom
      || d.target_efficiency !== asli.target_efficiency;
  };

  const simpan = async (m: BarisMesin) => {
    const d = nilai(m);
    setMenyimpan(m.machine_id);
    setGalat(null);
    setKabar(null);
    try {
      const r = await axiosInstance.put(`/api/production/machines/${m.machine_id}/kapasitas`, {
        capacity_per_hour: d.capacity_per_hour === '' ? null : Number(d.capacity_per_hour),
        capacity_uom: d.capacity_uom,
        target_efficiency: d.target_efficiency === '' ? null : Number(d.target_efficiency),
      });
      setBaris((prev) => prev.map((x) => (x.machine_id === m.machine_id ? r.data.machine : x)));
      setDraft((prev) => {
        const n = { ...prev };
        delete n[m.machine_id];
        return n;
      });
      setKabar(r.data.message);
    } catch (e: any) {
      setGalat(e?.response?.data?.error || 'Gagal menyimpan kapasitas.');
    } finally {
      setMenyimpan(null);
    }
  };

  const terisi = baris.filter((m) => m.kapasitas_per_jam != null).length;

  return (
    <div className="p-4 md:p-6">
      <div className="flex flex-col md:flex-row md:items-start justify-between gap-3 mb-4">
        <div>
          <div className="fn-label mb-1.5">PRODUKSI · MESIN</div>
          <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-gray-900 dark:text-white">
            Kapasitas &amp; Efisiensi Mesin
          </h1>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Kapasitas terpasang per jam diisi di sini; per shift dan per hari ikut kalender mesin.
            Efisiensinya dihitung — tidak ada angka bawaan.
          </p>
        </div>
        <div className="flex items-end gap-2 flex-wrap">
          <label className="text-sm">
            <div className="text-gray-500 dark:text-gray-400 mb-1 text-xs">Catatan produksi dari</div>
            <input type="date" value={dari} max={sampai} onChange={(e) => setDari(e.target.value)}
                   className="px-2 py-1.5 border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-900 text-sm" />
          </label>
          <label className="text-sm">
            <div className="text-gray-500 dark:text-gray-400 mb-1 text-xs">sampai</div>
            <input type="date" value={sampai} min={dari} max={hariIni} onChange={(e) => setSampai(e.target.value)}
                   className="px-2 py-1.5 border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-900 text-sm" />
          </label>
          <button onClick={muat}
                  className="inline-flex items-center gap-2 px-3 py-2 border border-gray-300 dark:border-gray-600 text-sm rounded-lg text-gray-700 dark:text-gray-200">
            <RefreshCw className="w-4 h-4" /> Muat ulang
          </button>
        </div>
      </div>

      {galat && <div className="mb-4 p-3 bg-red-50 dark:bg-red-900/20 text-red-700 dark:text-red-300 text-sm rounded-lg">{galat}</div>}
      {kabar && <div className="mb-4 p-3 bg-emerald-50 dark:bg-emerald-900/20 text-emerald-700 dark:text-emerald-300 text-sm rounded-lg">{kabar}</div>}

      {!memuat && baris.length > 0 && terisi < baris.length && (
        <div className="mb-4 flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-100">
          <Info className="w-4 h-4 mt-0.5 shrink-0" />
          <div>
            {baris.length - terisi} dari {baris.length} mesin belum punya kapasitas terpasang.
            Tanpa itu efisiensinya tidak bisa dihitung — perbandingannya tidak ada.
          </div>
        </div>
      )}

      <div className="overflow-x-auto border border-gray-200 dark:border-gray-700 rounded-lg">
        <table className="min-w-full text-sm">
          <thead className="bg-gray-50 dark:bg-gray-800">
            <tr>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Mesin</th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Kapasitas / jam</th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Target</th>
              <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Per shift</th>
              <th className="px-3 py-2 text-right font-medium text-gray-500 dark:text-gray-400">Per hari</th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Efisiensi resep</th>
              <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">Efisiensi nyata</th>
              <th className="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {memuat && (
              <tr><td colSpan={8} className="px-4 py-4">
                <div className="space-y-2" role="status" aria-label="Memuat data">
                  {[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-6 w-full" />)}
                </div>
              </td></tr>
            )}
            {!memuat && baris.length === 0 && (
              <tr><td colSpan={8} className="px-3 py-6 text-center text-gray-400">Tidak ada mesin aktif</td></tr>
            )}
            {baris.map((m) => {
              const d = nilai(m);
              const n = m.nyata;
              return (
                <tr key={m.machine_id} className={m.kapasitas_per_jam == null ? 'bg-amber-50/40 dark:bg-amber-900/10' : ''}>
                  <td className="px-3 py-2 align-top">
                    <div className="font-medium">{m.code}</div>
                    <div className="text-xs text-gray-400">{m.name}</div>
                  </td>
                  <td className="px-3 py-2 align-top">
                    <div className="flex items-center gap-1.5">
                      <NumberInput
                        value={d.capacity_per_hour}
                        onChange={(e) => ubah(m, { capacity_per_hour: e.target.value })}
                        className="w-24 px-2 py-1 text-right border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-900"
                      />
                      <select
                        value={d.capacity_uom}
                        onChange={(e) => ubah(m, { capacity_uom: e.target.value })}
                        className="px-1.5 py-1 border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-900 text-xs"
                      >
                        <option value="">satuan…</option>
                        {SATUAN_PILIHAN.map((s) => <option key={s} value={s}>{s}</option>)}
                        {d.capacity_uom && !SATUAN_PILIHAN.includes(d.capacity_uom) && (
                          <option value={d.capacity_uom}>{d.capacity_uom}</option>
                        )}
                      </select>
                    </div>
                  </td>
                  <td className="px-3 py-2 align-top">
                    <div className="flex items-center gap-1">
                      <NumberInput
                        value={d.target_efficiency}
                        onChange={(e) => ubah(m, { target_efficiency: e.target.value })}
                        className="w-16 px-2 py-1 text-right border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-900"
                      />
                      <span className="text-gray-400 text-xs">%</span>
                    </div>
                  </td>
                  <td className="px-3 py-2 align-top text-right">
                    {angka(m.kapasitas_per_shift)}
                    <div className="text-[11px] text-gray-400">{angka(m.jam_per_shift)} jam</div>
                  </td>
                  <td className="px-3 py-2 align-top text-right">
                    {angka(m.kapasitas_per_hari)}
                    <div className="text-[11px] text-gray-400">
                      {m.hari_kerja ? `${m.jumlah_shift} shift` : 'libur'}
                    </div>
                    {m.kapasitas_efektif_per_hari != null && (
                      <div className="text-[11px] text-gray-400">
                        efektif {angka(m.kapasitas_efektif_per_hari)}
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-2 align-top">
                    {m.resep.length === 0 ? (
                      <span className="text-xs text-gray-400">belum ada resep</span>
                    ) : (
                      <ul className="space-y-0.5">
                        {m.resep.map((r) => (
                          <li key={r.recipe_id} className="text-xs">
                            <span className="text-gray-500 dark:text-gray-400">{r.product_code}</span>{' '}
                            {r.efisiensi != null ? (
                              <span className={warnaPersen(r.efisiensi, m.target_efisiensi)}>{persen(r.efisiensi)}</span>
                            ) : (
                              <span className="text-gray-400" title={r.sebab || ''}>—</span>
                            )}
                            <span className="text-gray-400"> ({angka(r.rate_per_hour)} {r.uom}/jam)</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </td>
                  <td className="px-3 py-2 align-top">
                    {!n.ada_data ? (
                      <span className="text-xs text-gray-400">{n.sebab}</span>
                    ) : (
                      <div className="text-xs space-y-0.5">
                        <div>
                          OEE <span className={warnaPersen(n.oee, m.target_efisiensi)}>{persen(n.oee)}</span>
                        </div>
                        <div className="text-gray-500 dark:text-gray-400">
                          ketersediaan {persen(n.ketersediaan)} · performa {persen(n.performa)} · mutu {persen(n.mutu)}
                        </div>
                        <div className="text-gray-400">
                          {n.jumlah_shift} shift, jalan {angka(n.jam_jalan, 2)} jam
                          {n.hasil_per_jam != null && `, hasil ${angka(n.hasil_per_jam)} ${n.satuan || ''}/jam`}
                        </div>
                        {n.sebab && <div className="text-amber-600 dark:text-amber-400">{n.sebab}</div>}
                        {!!n.baris_satuan_lain && (
                          <div className="text-gray-400">{n.baris_satuan_lain} baris bersatuan lain tidak ikut dijumlah</div>
                        )}
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-2 align-top text-right">
                    {berubah(m) && (
                      <button
                        onClick={() => simpan(m)}
                        disabled={menyimpan === m.machine_id}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-indigo-600 text-white text-xs rounded-lg hover:bg-indigo-700 disabled:opacity-50"
                      >
                        <Save className="w-3.5 h-3.5" />
                        {menyimpan === m.machine_id ? 'Menyimpan…' : 'Simpan'}
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="mt-4 rounded-lg border border-gray-200 p-3 text-xs text-gray-500 dark:border-gray-700 dark:text-gray-400 space-y-1">
        <div><b>Kapasitas per shift</b> = kapasitas per jam × jam shift (dari kalender mesin).</div>
        <div><b>Efisiensi resep</b> = kecepatan resep ÷ kapasitas terpasang. Ini efisiensi rencana, dipakai menjadwalkan batch.</div>
        <div><b>Efisiensi nyata</b> dari catatan produksi shift: ketersediaan = jam jalan ÷ jam rencana, performa = hasil ÷ (kapasitas × jam jalan), mutu = barang bagus ÷ hasil, OEE = ketiganya dikalikan.</div>
      </div>
    </div>
  );
};

export default MachineCapacity;
