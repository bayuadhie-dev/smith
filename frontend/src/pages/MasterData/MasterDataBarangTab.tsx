import React, { useMemo, useRef, useState } from 'react';
import toast from 'react-hot-toast';
import { Link } from 'react-router-dom';
import { PencilIcon, ArrowUpTrayIcon, ArrowDownTrayIcon } from '@heroicons/react/24/outline';
import SearchableSelect from '../../components/SearchableSelect';
import AccountSlotSelector from '../../components/Finance/AccountSlotSelector';
import { usePermissions } from '../../contexts/PermissionContext';
import { useBolehLihatHarga } from '../../hooks/useBolehLihatHarga';
import { formatRupiah } from '../../utils/currencyUtils';
import axiosInstance from '../../utils/axiosConfig';
import { confirmDialog } from '../../components/ui/ConfirmDialog';
import { useUrlMulti, useUrlState } from '../../hooks/useUrlState';
import {
  useGetProductsQuery,
  useLazyGetProductQuery,
  useUpdateProductMutation,
  useGetMaterialsListQuery,
  useLazyGetMaterialDetailQuery,
  useUpdateMaterialDetailMutation,
  useLazyGetProductUsageQuery,
  useLazyGetMaterialUsageQuery,
  useGetChartOfAccountsQuery,
  useGetUomUnitsQuery,
  useCreateUomUnitMutation,
  useGetUomConversionsQuery,
  useCreateUomConversionMutation,
  useUpdateUomConversionMutation,
  useDeleteUomConversionMutation,
  useGetSuppliersQuery,
  useGetApprovedVendorsQuery,
  useCreateApprovedVendorMutation,
  useUpdateApprovedVendorMutation,
  useDeleteApprovedVendorMutation,
} from '../../services/api';
import { TrashIcon } from '@heroicons/react/24/outline';
import NumberInput from '../../components/ui/NumberInput'
import { TableSkeleton } from '../../components/ui/Skeleton'

type Source = 'product' | 'material';

interface Row {
  source: Source;
  id: number;
  code: string;
  name: string;
  material_type: string;
  category?: string | null;
  primary_uom: string;
  kelompok: string | null;
  ppn_code: string | null;
  erp_approval: boolean;
  wajib_batch_qc?: boolean;
  is_active: boolean;
  barcode?: string | null;
  brand?: string | null;
  supplier?: string | null;
  harga?: number | null;
}

const AKUN_FIELDS: { key: string; label: string }[] = [
  { key: 'akun_persediaan_id', label: 'Persediaan' },
  { key: 'akun_hpp_id', label: 'Beban Pokok Penjualan (HPP)' },
  { key: 'akun_barang_terkirim_id', label: 'Barang Terkirim' },
  { key: 'akun_pembelian_belum_tertagih_id', label: 'Pembelian Belum Tertagih' },
  { key: 'akun_penjualan_id', label: 'Penjualan' },
  { key: 'akun_diskon_penjualan_id', label: 'Diskon Penjualan' },
  { key: 'akun_retur_penjualan_id', label: 'Retur Penjualan' },
  { key: 'akun_retur_pembelian_id', label: 'Retur Pembelian' },
  { key: 'akun_beban_id', label: 'Beban' },
];

const SUMBER_LABEL: Record<string, string> = {
  product: 'Produk',
  material: 'Material',
};

// Nilai mentah dari kolom material_type di basis data.
const JENIS_LABEL: Record<string, string> = {
  raw_materials: 'Bahan baku',
  packaging: 'Bahan kemas',
  wip: 'Barang setengah jadi',
  chemicals: 'Bahan kimia',
  finished_goods: 'Barang jadi',
  non_inventory: 'Non-persediaan',
  spare_parts: 'Suku cadang',
};


export default function MasterDataBarangTab() {
  // Pencarian, saringan jenis, dan halaman disimpan di URL supaya kembali ke
  // tempat yang sama kalau halaman ter-refresh atau tautannya dibagikan.
  const setUrl = useUrlMulti();
  const [mengunduh, setMengunduh] = useState(false);
  const [search] = useUrlState<string>('cari', '');
  const [typeFilter] = useUrlState<'all' | Source | 'non_inventory'>(
    'tipe', 'all', ['all', 'product', 'material', 'non_inventory'] as const);
  const [pageRaw] = useUrlState<string>('hal', '1');
  const [pageSizeRaw] = useUrlState<string>('per', '50');
  const page = Math.max(1, Number(pageRaw) || 1);
  const pageSize = Number(pageSizeRaw) || 50;
  const setSearch = (v: string) => setUrl({ cari: v, hal: null }, { replace: true });
  const setTypeFilter = (v: string) => setUrl({ tipe: v === 'all' ? null : v, hal: null });
  const setPage = (v: number) => setUrl({ hal: v <= 1 ? null : String(v) });
  const setPageSize = (v: number) => setUrl({ per: v === 50 ? null : String(v), hal: null });
  const [niOpen, setNiOpen] = useState(false);
  const [niSaving, setNiSaving] = useState(false);
  const { isSuperAdmin, permissions } = usePermissions();
  const bolehHarga = useBolehLihatHarga();
  const akunTerkunci = !isSuperAdmin && !permissions.includes('finance.view');
  const [ni, setNi] = useState({ code: '', name: '', primary_uom: 'UNIT', akun_beban_id: null as number | null, ppn_code: '', description: '' });
  const saveNonInventory = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ni.code.trim() || !ni.name.trim()) { toast.error('Kode dan nama wajib diisi'); return; }
    setNiSaving(true);
    try {
      await axiosInstance.post('/api/materials/', { ...ni, code: ni.code.trim(), name: ni.name.trim(), material_type: 'non_inventory', category: 'Non Persediaan', ppn_code: ni.ppn_code || undefined });
      toast.success('Barang non persediaan dibuat');
      setNiOpen(false);
      setNi({ code: '', name: '', primary_uom: 'UNIT', akun_beban_id: null, ppn_code: '', description: '' });
      refetchMaterials();
    } catch (err: any) {
      toast.error(err?.response?.data?.error || 'Gagal menyimpan');
    } finally {
      setNiSaving(false);
    }
  };

  const { data: productsData, isLoading: loadingProducts, refetch: refetchProducts } =
    useGetProductsQuery({ all: true });
  const { data: materialsData, isLoading: loadingMaterials, refetch: refetchMaterials } =
    useGetMaterialsListQuery({ per_page: 2000 });
  const { data: accountsData } = useGetChartOfAccountsQuery(undefined);

  const [triggerGetProduct] = useLazyGetProductQuery();
  const [triggerGetMaterial] = useLazyGetMaterialDetailQuery();
  const [updateProduct] = useUpdateProductMutation();
  const [updateMaterialDetail] = useUpdateMaterialDetailMutation();
  const [triggerGetProductUsage] = useLazyGetProductUsageQuery();
  const [triggerGetMaterialUsage] = useLazyGetMaterialUsageQuery();

  const [showModal, setShowModal] = useState(false);
  const [editingRow, setEditingRow] = useState<Row | null>(null);
  const [form, setForm] = useState<Record<string, any>>({});
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [modalTab, setModalTab] = useState<'detail' | 'usage'>('detail');
  const [usage, setUsage] = useState<{ table: string; column: string; count: number; sample_ids: number[] }[] | null>(null);
  const [loadingUsage, setLoadingUsage] = useState(false);


  const accountOptions = useMemo(
    () => (accountsData?.accounts || []).map((a: any) => ({ id: a.id, code: a.code, name: a.name })),
    [accountsData]
  );

  const rows: Row[] = useMemo(() => {
    const products: Row[] = (productsData?.products || []).map((p: any) => ({
      source: 'product',
      id: p.id,
      code: p.code,
      name: p.name,
      material_type: p.material_type,
      category: p.category,
      primary_uom: p.primary_uom,
      kelompok: p.kelompok,
      ppn_code: p.ppn_code,
      erp_approval: p.erp_approval,
      wajib_batch_qc: p.wajib_batch_qc,
      is_active: p.is_active,
      barcode: p.barcode,
      brand: p.brand,
      harga: p.cost,
    }));
    const materials: Row[] = (materialsData?.materials || []).map((m: any) => ({
      source: 'material',
      id: m.id,
      code: m.code,
      name: m.name,
      material_type: m.material_type,
      category: m.category,
      primary_uom: m.unit_of_measure,
      kelompok: m.kelompok,
      ppn_code: m.ppn_code,
      erp_approval: m.erp_approval,
      wajib_batch_qc: m.wajib_batch_qc,
      is_active: m.is_active,
      barcode: m.barcode,
      brand: m.brand,
      supplier: m.supplier,
      harga: m.cost_per_unit,
    }));
    return [...products, ...materials];
  }, [productsData, materialsData]);

  const filtered = useMemo(() => {
    let r = rows;
    if (typeFilter === 'non_inventory') r = r.filter((x) => x.material_type === 'non_inventory');
    else if (typeFilter === 'all') r = r.filter((x) => x.material_type !== 'non_inventory');
    else r = r.filter((x) => x.source === typeFilter && x.material_type !== 'non_inventory');
    if (search) {
      const s = search.toLowerCase();
      r = r.filter((x) => x.code.toLowerCase().includes(s) || x.name.toLowerCase().includes(s) || (x.barcode || '').toLowerCase().includes(s) || (x.brand || '').toLowerCase().includes(s));
    }
    return r;
  }, [rows, typeFilter, search]);

  const openEdit = async (row: Row) => {
    setEditingRow(row);
    setShowModal(true);
    setModalTab('detail');
    setUsage(null);
    setLoadingDetail(true);
    try {
      if (row.source === 'product') {
        const detail = await triggerGetProduct(row.id).unwrap();
        setForm(detail);
      } else {
        const res: any = await triggerGetMaterial(row.id).unwrap();
        setForm(res.material || res);
      }
    } catch (e) {
      toast.error('Gagal memuat detail item');
      setShowModal(false);
    } finally {
      setLoadingDetail(false);
    }
  };

  const openUsageTab = async (row: Row) => {
    setModalTab('usage');
    if (usage !== null) return;
    setLoadingUsage(true);
    try {
      const res: any = row.source === 'product'
        ? await triggerGetProductUsage(row.id).unwrap()
        : await triggerGetMaterialUsage(row.id).unwrap();
      setUsage(res.usage || []);
    } catch (e) {
      toast.error('Gagal memuat data penggunaan');
      setUsage([]);
    } finally {
      setLoadingUsage(false);
    }
  };

  const handleSave = async () => {
    if (!editingRow) return;
    const name = (form.name || '').trim();
    if (!name) { toast.error('Nama barang wajib diisi'); return; }
    try {
      if (name !== editingRow.name) {
        // Documents read the name from this master, so a rename also changes the ones already made.
        const res: any = editingRow.source === 'product'
          ? await triggerGetProductUsage(editingRow.id).unwrap()
          : await triggerGetMaterialUsage(editingRow.id).unwrap();
        const count = (res.usage || []).reduce((n: number, u: any) => n + u.count, 0);
        if (count > 0 && !(await confirmDialog(
          `${editingRow.code} sudah dipakai di ${count} data. Nama di dokumen lama ikut berubah dari "${editingRow.name}" menjadi "${name}". Kalau ini barang yang berbeda, sebaiknya pakai kode baru.`,
          { title: 'Ganti nama barang', confirmText: 'Ganti nama' }))) return;
      }
      const payload: Record<string, any> = {
        name,
        description: (form.description || '').trim() || null,
        kelompok: form.kelompok || null,
        ppn_code: form.ppn_code || null,
        erp_approval: form.erp_approval,
        lead_time_days: form.lead_time_days,
        min_order_qty: form.min_order_qty ?? null,
        reorder_point: form.reorder_point ?? null,
        barcode: form.barcode ?? null,
        brand: form.brand ?? null,
        require_batch: !!form.require_batch,
        wajib_batch_qc: form.wajib_batch_qc !== false,
        require_expiry: !!form.require_expiry,
        item_length_m: form.item_length_m ?? null,
        item_width_m: form.item_width_m ?? null,
        item_height_m: form.item_height_m ?? null,
        item_weight_kg: form.item_weight_kg ?? null,
      };
      for (const { key } of AKUN_FIELDS) {
        payload[key] = form[key] || null;
      }
      if (editingRow.source === 'product') {
        payload.self_life_days = form.self_life_days;
        payload.retest_period_days = form.retest_period_days;
        if (bolehHarga) payload.cost = form.cost || 0;
        await updateProduct({ id: editingRow.id, ...payload }).unwrap();
      } else {
        payload.expiry_days = form.expiry_days;
        payload.supplier_id = form.supplier_id ?? null;
        if (bolehHarga) payload.cost_per_unit = form.cost_per_unit || 0;
        payload.safety_stock_qty = form.safety_stock_qty ?? null;
        payload.safety_stock_days = form.safety_stock_days ?? null;
        payload.lot_sizing_procedure = form.lot_sizing_procedure || 'EX';
        payload.fixed_lot_size = form.lot_sizing_procedure === 'FX' ? (form.fixed_lot_size ?? null) : null;
        await updateMaterialDetail({ id: editingRow.id, ...payload }).unwrap();
      }
      toast.success('Item berhasil diupdate');
      setShowModal(false);
      refetchProducts();
      refetchMaterials();
    } catch (e: any) {
      toast.error(e?.data?.error || 'Gagal menyimpan item');
    }
  };

  const isLoading = loadingProducts || loadingMaterials;
  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const isWip = editingRow?.source === 'product' && form.material_type === 'wip';

  /** Unduhan Excel master barang. Berkasnya dibentuk di server (judul bahasa
   *  Indonesia, stok ikut dihitung, kolom tersaring) - di sini cuma menerima
   *  dan menyimpannya. */
  const unduhExcel = async () => {
    setMengunduh(true);
    try {
      const res = await axiosInstance.get('/api/master-data/barang-excel', { responseType: 'blob' });
      const url = URL.createObjectURL(res.data as Blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `master-barang-${new Date().toISOString().slice(0, 10)}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch {
      toast.error('Gagal mengunduh berkas Excel');
    } finally {
      setMengunduh(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center gap-4 flex-wrap">
        <input
          type="text"
          placeholder="Cari kode, nama, barcode, atau merek..."
          className="input-field flex-1 min-w-[240px]"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <Link to="/app/imports?kind=item" className="btn-secondary inline-flex items-center gap-2 whitespace-nowrap" title="Buka Pusat Impor & Ekspor Data">
          <ArrowUpTrayIcon className="h-5 w-5" />
          Import Excel
        </Link>
        {/* Beda dengan ekspor di Pusat Impor: yang itu berbentuk template
            Accurate untuk diunggah balik, yang ini untuk dibaca - judul bahasa
            Indonesia, stok saat ini ikut, kolom tersaring dan terbekukan. */}
        <button type="button" onClick={unduhExcel} disabled={mengunduh}
          className="btn-secondary inline-flex items-center gap-2 whitespace-nowrap disabled:opacity-50"
          title="Unduh daftar barang dalam Excel yang siap dibaca">
          <ArrowDownTrayIcon className="h-5 w-5" />
          {mengunduh ? 'Menyiapkan...' : 'Unduh Excel'}
        </button>
        <select className="input-field w-auto" value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)}>
          <option value="all">Semua Tipe</option>
          <option value="product">Product</option>
          <option value="material">Material</option>
          <option value="non_inventory">Non Persediaan (jasa/biaya)</option>
        </select>
        <Link to="/app/products/new" className="btn-primary whitespace-nowrap">+ Produk (barang jadi/WIP)</Link>
        <Link to="/app/warehouse/materials/new" className="btn-primary whitespace-nowrap">+ Material (bahan baku/pembantu)</Link>
        <button type="button" className="btn-secondary whitespace-nowrap" onClick={() => setNiOpen(true)}>+ Non Persediaan (jasa/biaya)</button>
      </div>

      {isLoading ? (
        <TableSkeleton rows={8} cols={7} />
      ) : (
        <div className="card">
          <div className="table-container">
            <table className="table">
              <thead>
                <tr>
                  <th>Kode</th>
                  <th>Nama</th>
                  <th>Tipe</th>
                  <th>Kategori</th>
                  <th>UOM</th>
                  <th>Kelompok</th>
                  <th>Supplier Utama</th>
                  {bolehHarga && <th className="text-right">Harga</th>}
                  <th>PPN</th>
                  <th>ERP Approval</th>
                  <th>Status</th>
                  <th>Aksi</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                {filtered.slice((safePage - 1) * pageSize, safePage * pageSize).map((row) => (
                  <tr key={`${row.source}-${row.id}`}>
                    <td className="font-medium">{row.code}</td>
                    <td>{row.name}</td>
                    <td>
                      <span className={`badge ${row.source === 'product' ? 'badge-info' : 'badge-warning'}`}>
                        {SUMBER_LABEL[row.source] || row.source}
                      </span>
                    </td>
                    <td>{JENIS_LABEL[row.material_type] || row.material_type || '-'}</td>
                    <td>{row.primary_uom}</td>
                    <td>{row.kelompok || '-'}</td>
                    <td>{row.supplier || '-'}</td>
                    {bolehHarga && (
                      <td className="whitespace-nowrap text-right tabular-nums">
                        {row.harga ? `${formatRupiah(row.harga)} / ${row.primary_uom}` : '-'}
                      </td>
                    )}
                    <td>{row.ppn_code || '-'}</td>
                    <td>
                      <span className={`badge ${row.erp_approval ? 'badge-warning' : 'badge-success'}`}>
                        {row.erp_approval ? 'Perlu QC Release' : 'Auto Release'}
                      </span>
                      {row.wajib_batch_qc === false && <div className="mt-1 text-xs text-gray-500 dark:text-gray-400">Tanpa nomor batch QC</div>}
                    </td>
                    <td>
                      <span className={`badge ${row.is_active ? 'badge-success' : 'badge-danger'}`}>
                        {row.is_active ? 'Aktif' : 'Nonaktif'}
                      </span>
                    </td>
                    <td>
                      <button onClick={() => openEdit(row)} className="text-primary-600 hover:text-primary-800 dark:text-primary-400">
                        <PencilIcon className="h-5 w-5" />
                      </button>
                    </td>
                  </tr>
                ))}
                {filtered.length === 0 && (
                  <tr>
                    <td colSpan={bolehHarga ? 12 : 11} className="text-center py-8 text-gray-500 dark:text-gray-400">Tidak ada item ditemukan</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-sm text-gray-600 dark:text-gray-300">
            <span>
              {filtered.length === 0 ? '0 item' : `${(safePage - 1) * pageSize + 1}-${Math.min(safePage * pageSize, filtered.length)} dari ${filtered.length} item`}
            </span>
            <div className="flex items-center gap-2 flex-wrap">
              <select className="input-field w-auto" value={pageSize} onChange={(e) => setPageSize(Number(e.target.value))}>
                {[25, 50, 100, 200].map((n) => <option key={n} value={n}>{n} / halaman</option>)}
              </select>
              <button type="button" className="btn-secondary disabled:opacity-40" disabled={safePage <= 1} onClick={() => setPage(safePage - 1)}>Sebelumnya</button>
              <span>Halaman {safePage} dari {totalPages}</span>
              <button type="button" className="btn-secondary disabled:opacity-40" disabled={safePage >= totalPages} onClick={() => setPage(safePage + 1)}>Berikutnya</button>
            </div>
          </div>
        </div>
      )}

      {showModal && editingRow && (
        <div className="fixed inset-0 bg-black/40 flex items-start justify-center z-50 p-4 overflow-y-auto">
          <div className="card w-full max-w-2xl p-6 space-y-4 my-8 mt-16 max-h-[90vh] overflow-y-auto">
            <h2 className="text-lg font-bold">
              Edit {editingRow.source === 'product' ? 'Product' : 'Material'}: {editingRow.code} - {editingRow.name}
            </h2>

            <div className="flex gap-4 border-b border-gray-200 dark:border-gray-700 flex-wrap">
              <button
                onClick={() => setModalTab('detail')}
                className={`pb-2 px-1 border-b-2 text-sm font-medium ${
                  modalTab === 'detail' ? 'border-primary-600 text-primary-600 dark:text-primary-400' : 'border-transparent text-gray-500 dark:text-gray-400'
                }`}
              >
                Detail
              </button>
              <button
                onClick={() => openUsageTab(editingRow)}
                className={`pb-2 px-1 border-b-2 text-sm font-medium ${
                  modalTab === 'usage' ? 'border-primary-600 text-primary-600 dark:text-primary-400' : 'border-transparent text-gray-500 dark:text-gray-400'
                }`}
              >
                Usage
              </button>
            </div>

            {modalTab === 'usage' ? (
              <div className="min-h-[200px]">
                {loadingUsage ? (
                  <div className="py-8 text-center">Memuat data penggunaan...</div>
                ) : usage && usage.length > 0 ? (
                  <div className="space-y-2">
                    {usage.map((u) => (
                      <div key={`${u.table}-${u.column}`} className="flex justify-between items-center border-b border-gray-100 dark:border-gray-800 py-2">
                        <div>
                          <span className="font-medium">{u.table}</span>
                          <span className="text-sm text-gray-500 dark:text-gray-400"> .{u.column}</span>
                        </div>
                        <div className="text-sm text-gray-500 dark:text-gray-400">
                          {u.count} baris — id: {u.sample_ids.join(', ')}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="py-8 text-center text-gray-500 dark:text-gray-400">
                    Item ini belum dipakai di tabel manapun (BOM, Sales Order, Purchase Order, Inventory, dll).
                  </div>
                )}
                <div className="flex justify-end pt-4">
                  <button className="btn-secondary" onClick={() => setShowModal(false)}>Tutup</button>
                </div>
              </div>
            ) : loadingDetail ? (
              <div className="py-8 text-center">Memuat detail...</div>
            ) : (
              <>
                <div className="grid grid-cols-1 gap-4">
                  <div>
                    <label htmlFor="barang-nama" className="block text-sm mb-1">Nama barang *</label>
                    <input
                      id="barang-nama"
                      maxLength={255}
                      className="input-field"
                      value={form.name || ''}
                      onChange={(e) => setForm({ ...form, name: e.target.value })}
                    />
                  </div>
                  <div>
                    <label htmlFor="barang-deskripsi" className="block text-sm mb-1">Deskripsi</label>
                    <textarea
                      id="barang-deskripsi"
                      className="input-field"
                      rows={2}
                      value={form.description || ''}
                      onChange={(e) => setForm({ ...form, description: e.target.value })}
                    />
                  </div>
                </div>
                {editingRow.source === 'product' && bolehHarga && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div>
                      <label htmlFor="barang-harga-pokok" className="block text-sm mb-1">Harga pokok per {form.primary_uom} (Rp)</label>
                      <NumberInput
                        id="barang-harga-pokok"
                        className="input-field"
                        min="0"
                        value={form.cost || ''}
                        onChange={(e) => setForm({ ...form, cost: e.target.value === '' ? 0 : Number(e.target.value) })}
                        placeholder="Belum diisi"
                      />
                      <p className="text-xs text-gray-500 mt-1 dark:text-gray-400">Per satuan stok, belum termasuk PPN. Dipakai untuk nilai persediaan dan baris BOM baru.</p>
                    </div>
                    {form.material_type === 'finished_goods' && (
                      <div>
                        <span className="block text-sm mb-1">Harga jual per {form.primary_uom}</span>
                        <p className="py-2 text-sm tabular-nums">{form.price ? formatRupiah(form.price) : 'Belum diisi'}</p>
                        <p className="text-xs text-gray-500 dark:text-gray-400">Hanya ditampilkan, tidak diubah dari sini.</p>
                      </div>
                    )}
                  </div>
                )}
                {editingRow.source === 'material' && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <SupplierUtamaSelect
                      value={form.supplier_id ?? null}
                      currentName={form.supplier}
                      onChange={(id) => setForm({ ...form, supplier_id: id })}
                    />
                    {bolehHarga && (
                      <div>
                        <label className="block text-sm mb-1">Harga per {form.primary_uom} (Rp)</label>
                        <NumberInput
                          className="input-field"
                          min="0"
                          value={form.cost_per_unit || ''}
                          onChange={(e) => setForm({ ...form, cost_per_unit: e.target.value === '' ? 0 : Number(e.target.value) })}
                          placeholder="Belum diisi"
                        />
                        <p className="text-xs text-gray-500 mt-1 dark:text-gray-400">Harga per satuan stok, belum termasuk PPN.</p>
                      </div>
                    )}
                  </div>
                )}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm mb-1">Kelompok</label>
                    <input
                      className="input-field"
                      value={form.kelompok || ''}
                      onChange={(e) => setForm({ ...form, kelompok: e.target.value })}
                    />
                  </div>
                  <div>
                    <label className="block text-sm mb-1">PPN</label>
                    <select
                      className="input-field"
                      value={form.ppn_code || ''}
                      onChange={(e) => setForm({ ...form, ppn_code: e.target.value || null })}
                    >
                      <option value="">Tidak ada</option>
                      <option value="Y">Y - 11%</option>
                      <option value="A">A - 1.1%</option>
                      <option value="B">B - 1.2%</option>
                      <option value="L">L - 12%</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-sm mb-1">Lead Time (hari)</label>
                    <NumberInput
                      className="input-field"
                      value={form.lead_time_days ?? ''}
                      onChange={(e) => setForm({ ...form, lead_time_days: Number(e.target.value) })}
                    />
                  </div>

                  {editingRow.source === 'product' && !isWip && (
                    <div>
                      <label className="block text-sm mb-1">Self Life (hari)</label>
                      <NumberInput
                        className="input-field"
                        value={form.self_life_days ?? ''}
                        onChange={(e) => setForm({ ...form, self_life_days: Number(e.target.value) })}
                      />
                    </div>
                  )}
                  {editingRow.source === 'product' && isWip && (
                    <div>
                      <label className="block text-sm mb-1">Retest Period (hari)</label>
                      <NumberInput
                        className="input-field"
                        value={form.retest_period_days ?? ''}
                        onChange={(e) => setForm({ ...form, retest_period_days: Number(e.target.value) })}
                      />
                    </div>
                  )}
                  {editingRow.source === 'material' && (
                    <div>
                      <label className="block text-sm mb-1">Self Life / Expiry (hari)</label>
                      <NumberInput
                        className="input-field"
                        value={form.expiry_days ?? ''}
                        onChange={(e) => setForm({ ...form, expiry_days: Number(e.target.value) })}
                      />
                    </div>
                  )}

                  <div className="col-span-2 flex items-center gap-2">
                    <input
                      type="checkbox"
                      id="erp_approval"
                      checked={!!form.erp_approval}
                      onChange={(e) => setForm({ ...form, erp_approval: e.target.checked })}
                    />
                    <label htmlFor="erp_approval" className="text-sm">
                      Perlu QC Release (batch masuk berstatus quarantine sampai di-release QC)
                    </label>
                  </div>
                  <div className="col-span-2">
                    <label className="flex items-start gap-2 text-sm">
                      <input type="checkbox" className="mt-0.5" checked={form.wajib_batch_qc !== false} onChange={(e) => setForm({ ...form, wajib_batch_qc: e.target.checked })} />
                      <span>Wajib nomor batch internal dari QC
                        <span className="block text-xs text-gray-500 dark:text-gray-400">Barang yang diterima terkunci sampai QC mengisi nomornya di Batch Barang Masuk. Cabut untuk barang pembantu seperti isolasi atau lakban; berlaku untuk penerimaan berikutnya.</span></span>
                    </label>
                  </div>
                </div>

                <div className="border-t pt-4 dark:border-gray-700">
                  <h3 className="font-semibold mb-3">Parameter MRP</h3>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div>
                      <label className="block text-sm mb-1">Minimum Order Qty (MOQ)</label>
                      <NumberInput
                        className="input-field"
                        value={form.min_order_qty ?? ''}
                        onChange={(e) => setForm({ ...form, min_order_qty: e.target.value === '' ? null : Number(e.target.value) })}
                        placeholder="Kosongkan jika lot-for-lot"
                      />
                      <p className="text-xs text-gray-500 mt-1 dark:text-gray-400">MRP membulatkan shortage ke angka ini bila lebih kecil.</p>
                    </div>
                    {editingRow.source === 'material' && (
                      <div>
                        <label className="block text-sm mb-1">Prosedur Lot Sizing</label>
                        <select
                          className="input-field"
                          value={form.lot_sizing_procedure ?? 'EX'}
                          onChange={(e) => setForm({ ...form, lot_sizing_procedure: e.target.value })}
                        >
                          <option value="EX">EX - Lot-for-lot (default, pakai MOQ di atas)</option>
                          <option value="FX">FX - Ukuran Lot Tetap</option>
                          <option value="WB">WB - Gabung Mingguan</option>
                          <option value="MB">MB - Gabung Bulanan</option>
                        </select>
                        <p className="text-xs text-gray-500 mt-1 dark:text-gray-400">
                          WB/MB menggabungkan beberapa planned order MRP dalam satu minggu/bulan kalender jadi satu pesanan.
                        </p>
                      </div>
                    )}
                    {editingRow.source === 'material' && form.lot_sizing_procedure === 'FX' && (
                      <div>
                        <label className="block text-sm mb-1">Ukuran Lot Tetap</label>
                        <NumberInput
                          className="input-field"
                          value={form.fixed_lot_size ?? ''}
                          onChange={(e) => setForm({ ...form, fixed_lot_size: e.target.value === '' ? null : Number(e.target.value) })}
                          placeholder="Wajib diisi untuk FX"
                        />
                        <p className="text-xs text-gray-500 mt-1 dark:text-gray-400">Shortage dibulatkan ke atas ke kelipatan angka ini (MOQ diabaikan).</p>
                      </div>
                    )}
                    <div>
                      <label className="block text-sm mb-1">Reorder Point</label>
                      <NumberInput
                        className="input-field"
                        value={form.reorder_point ?? ''}
                        onChange={(e) => setForm({ ...form, reorder_point: e.target.value === '' ? null : Number(e.target.value) })}
                      />
                    </div>
                    {editingRow.source === 'material' && (
                      <div>
                        <label className="block text-sm mb-1">Safety Stock Qty</label>
                        <NumberInput
                          className="input-field"
                          value={form.safety_stock_qty ?? ''}
                          onChange={(e) => setForm({ ...form, safety_stock_qty: e.target.value === '' ? null : Number(e.target.value) })}
                          placeholder="Kosongkan jika tidak dipakai"
                        />
                        <p className="text-xs text-gray-500 mt-1 dark:text-gray-400">MRP menahan buffer ini, tidak netting sampai ke nol.</p>
                      </div>
                    )}
                    {editingRow.source === 'material' && (
                      <div>
                        <label className="block text-sm mb-1">Safety Stock Horizon (hari)</label>
                        <NumberInput
                          className="input-field"
                          value={form.safety_stock_days ?? ''}
                          onChange={(e) => setForm({ ...form, safety_stock_days: e.target.value === '' ? null : Number(e.target.value) })}
                        />
                      </div>
                    )}
                  </div>
                </div>

                <div className="border-t pt-4 dark:border-gray-700">
                  <h3 className="font-semibold mb-3">Identitas &amp; Ukuran</h3>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div><label className="block text-sm mb-1">Barcode / UPC</label><input className="input-field" value={form.barcode || ''} onChange={(e) => setForm({ ...form, barcode: e.target.value })} /></div>
                    <div><label className="block text-sm mb-1">Merek</label><input className="input-field" value={form.brand || ''} onChange={(e) => setForm({ ...form, brand: e.target.value })} /></div>
                    {([['item_length_m', 'Panjang (m)'], ['item_width_m', 'Lebar (m)'], ['item_height_m', 'Tinggi (m)'], ['item_weight_kg', 'Berat (kg)']] as const).map(([k, label]) => (
                      <div key={k}><label className="block text-sm mb-1">{label}</label><NumberInput className="input-field" value={form[k] ?? ''} onChange={(e: any) => setForm({ ...form, [k]: e.target.value === '' ? null : Number(e.target.value) })} /></div>
                    ))}
                    <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!form.require_batch} onChange={(e) => setForm({ ...form, require_batch: e.target.checked })} /> Wajib nomor batch</label>
                    <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!form.require_expiry} onChange={(e) => setForm({ ...form, require_expiry: e.target.checked })} /> Pakai tanggal kedaluwarsa</label>
                  </div>
                </div>

                <div className="border-t pt-4 dark:border-gray-700">
                  <h3 className="font-semibold mb-3">Akun Perkiraan (Chart of Accounts)</h3>
                  {akunTerkunci && <p className="mb-3 text-sm text-gray-500 dark:text-gray-400">Hanya bisa dilihat. Akun barang diubah oleh pengguna yang punya izin keuangan.</p>}
                  <div className="grid grid-cols-2 gap-4">
                    {AKUN_FIELDS.map(({ key, label }) => (
                      <AccountSlotSelector
                        key={key}
                        slot={key}
                        label={label}
                        value={form[key] || null}
                        onChange={(v) => setForm({ ...form, [key]: v })}
                      />
                    ))}
                  </div>
                </div>

                <div className="border-t pt-4 dark:border-gray-700">
                  <h3 className="font-semibold mb-3">Satuan Bertingkat (UOM)</h3>
                  <ItemUomConversions
                    materialId={editingRow.source === 'material' ? editingRow.id : undefined}
                    productId={editingRow.source === 'product' ? editingRow.id : undefined}
                    baseUom={form.primary_uom}
                  />
                </div>

                {editingRow.source === 'material' && (
                  <div className="border-t pt-4 dark:border-gray-700">
                    <h3 className="font-semibold mb-3">Source List (Supplier Disetujui)</h3>
                    <ApprovedVendorsManager materialId={editingRow.id} />
                  </div>
                )}

                <div className="flex justify-end gap-2 pt-2 flex-wrap">
                  <button className="btn-secondary" onClick={() => setShowModal(false)}>Batal</button>
                  <button className="btn-primary" onClick={handleSave}>Simpan</button>
                </div>
              </>
            )}
          </div>
        </div>
      )}


      {niOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <form onSubmit={saveNonInventory} className="w-full max-w-lg space-y-4 rounded-lg bg-white p-6 dark:bg-gray-800 max-h-[90vh] overflow-y-auto">
            <h3 className="text-lg font-semibold">Barang Non Persediaan</h3>
            <p className="text-sm text-gray-500 dark:text-gray-400">Jasa atau biaya yang dibeli (ongkos kirim, jasa makloon, sewa, dan sebagainya). Tidak punya stok dan tidak melalui penerimaan barang; langsung dibebankan ke akun beban saat faktur pembelian.</p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div><label className="mb-1 block text-sm font-medium">Kode *</label><input className="input-field" value={ni.code} onChange={(e) => setNi({ ...ni, code: e.target.value })} /></div>
              <div><label className="mb-1 block text-sm font-medium">Satuan</label><input className="input-field" value={ni.primary_uom} onChange={(e) => setNi({ ...ni, primary_uom: e.target.value })} placeholder="TRIP, JAM, KG..." /></div>
            </div>
            <div><label className="mb-1 block text-sm font-medium">Nama *</label><input className="input-field" value={ni.name} onChange={(e) => setNi({ ...ni, name: e.target.value })} placeholder="mis. Jasa Ekspedisi, Jasa Makloon" /></div>
            <AccountSlotSelector slot="akun_beban_id" label="Akun Beban" value={ni.akun_beban_id} onChange={(id) => setNi({ ...ni, akun_beban_id: id })} helpText="Kosong = akun beban default di pengaturan akun." />
            <div>
              <label className="mb-1 block text-sm font-medium">Kode PPN</label>
              <select className="input-field" value={ni.ppn_code} onChange={(e) => setNi({ ...ni, ppn_code: e.target.value })}>
                <option value="">Tanpa PPN</option><option value="Y">Y - 11%</option><option value="A">A - 1,1%</option><option value="B">B - 1,2%</option><option value="L">L - 12%</option>
              </select>
            </div>
            <div className="flex justify-end gap-2 flex-wrap">
              <button type="button" className="btn-secondary" onClick={() => setNiOpen(false)}>Batal</button>
              <button type="submit" className="btn-primary disabled:opacity-50" disabled={niSaving}>{niSaving ? 'Menyimpan...' : 'Simpan'}</button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

// Kelola konversi satuan bertingkat per item (mis. 1 ROLL = 15000 PCS untuk sticker,
// 1 KRG = 25 KG untuk resin) - dipakai halaman Tutup SPK untuk prefill bahan aktual
// dari Material Issue. Reuse tabel models/uom.py::UoMConversion yang sudah ada.
function ItemUomConversions({ materialId, productId, baseUom }: { materialId?: number; productId?: number; baseUom?: string }) {
  const scopeParams = materialId ? { material_id: materialId } : productId ? { product_id: productId } : undefined;
  const { data: unitsData } = useGetUomUnitsQuery(undefined);
  const { data: conversionsData, refetch } = useGetUomConversionsQuery(scopeParams, { skip: !scopeParams });
  const [createConversion, { isLoading: creating }] = useCreateUomConversionMutation();
  const [updateConversion] = useUpdateUomConversionMutation();
  const [createUnit] = useCreateUomUnitMutation();
  const [deleteConversion] = useDeleteUomConversionMutation();

  // Free from/to unit pair - NOT locked to the item's primary_uom, so a real
  // multi-level chain can be built (e.g. 1 Pack = 6 Pcs, then separately
  // 1 Dus = 4 Pack), matching how tiered UOM actually works elsewhere
  // (Pcs -> Pack -> Dus), not "every unit must convert straight to one base".
  const [fromUnitCode, setFromUnitCode] = useState('');
  const [factor, setFactor] = useState('');
  const [toUnitCode, setToUnitCode] = useState(baseUom || '');

  const units: any[] = unitsData?.units || [];
  const allConversions: any[] = conversionsData?.conversions || [];
  // Only show conversions scoped to THIS item, not the global fallback rows also returned by the API
  const conversions = allConversions.filter((c) => (materialId ? c.material_id === materialId : c.product_id === productId));

  const getOrCreateUnit = async (code: string) => {
    const upper = code.trim().toUpperCase();
    const found = units.find((u) => u.code.toUpperCase() === upper);
    if (found) return found;
    const res: any = await createUnit({ code: upper, name: upper, category: 'unit' }).unwrap();
    return res.unit || res;
  };

  const handleAdd = async () => {
    if (!fromUnitCode.trim() || !toUnitCode.trim() || !factor) {
      toast.error('Satuan asal, satuan tujuan, dan rasio wajib diisi');
      return;
    }
    if (fromUnitCode.trim().toUpperCase() === toUnitCode.trim().toUpperCase()) {
      toast.error('Satuan asal dan tujuan tidak boleh sama');
      return;
    }
    try {
      const fromUnit = await getOrCreateUnit(fromUnitCode);
      const toUnit = await getOrCreateUnit(toUnitCode);

      // If this item already has a conversion for this exact pair, UPDATE
      // its factor instead of creating a new one - the backend rejects a
      // second create of the same from/to/scope as a duplicate.
      const existing = conversions.find((c) => c.from_uom_id === fromUnit.id && c.to_uom_id === toUnit.id);
      if (existing) {
        await updateConversion({ id: existing.id, conversion_factor: Number(factor) }).unwrap();
        toast.success('Konversi satuan diperbarui');
      } else {
        await createConversion({
          from_uom_id: fromUnit.id,
          to_uom_id: toUnit.id,
          conversion_factor: Number(factor),
          material_id: materialId,
          product_id: productId,
        }).unwrap();
        toast.success('Konversi satuan tersimpan');
      }
      setFromUnitCode('');
      setFactor('');
      setToUnitCode(baseUom || '');
      refetch();
    } catch (e: any) {
      toast.error(e?.data?.message || e?.data?.error || 'Gagal menyimpan konversi satuan');
    }
  };

  const handleDelete = async (id: number) => {
    try {
      await deleteConversion(id).unwrap();
      toast.success('Konversi dihapus');
      refetch();
    } catch (e: any) {
      toast.error(e?.data?.error || 'Gagal menghapus konversi');
    }
  };

  return (
    <div>
      {baseUom && (
        <p className="text-xs text-gray-500 dark:text-gray-400 mb-2">
          Satuan dasar item ini: <strong>{baseUom}</strong> - boleh bikin tingkatan berantai, misal 1 Pack = 6 {baseUom}, lalu 1 Dus = 4 Pack.
        </p>
      )}
      {conversions.length > 0 && (
        <div className="space-y-1 mb-3">
          {/* Show every pair for this item, not just ones ending in primary_uom - a chain like
              Dus->Pack and Pack->Pcs both need to be visible, not just the direct-to-base ones. */}
          {conversions.map((c) => (
            <div key={c.id} className="flex items-center justify-between text-sm border border-gray-200 dark:border-gray-700 rounded px-3 py-1.5">
              <span>1 {c.from_uom_code} = {c.conversion_factor.toLocaleString()} {c.to_uom_code}</span>
              <button onClick={() => handleDelete(c.id)} className="text-red-500 hover:text-red-700">
                <TrashIcon className="h-4 w-4" />
              </button>
            </div>
          ))}
        </div>
      )}
      <div className="flex items-center gap-2 text-sm flex-wrap">
        <span>1</span>
        <input
          type="text"
          placeholder="DUS"
          className="input-field w-24"
          value={fromUnitCode}
          onChange={(e) => setFromUnitCode(e.target.value)}
        />
        <span>=</span>
        <NumberInput
          step="any"
          placeholder="4"
          className="input-field w-24"
          value={factor}
          onChange={(e) => setFactor(e.target.value)}
        />
        <input
          type="text"
          placeholder={baseUom || 'PACK'}
          className="input-field w-24"
          value={toUnitCode}
          onChange={(e) => setToUnitCode(e.target.value)}
        />
        <button className="btn-secondary" disabled={creating} onClick={handleAdd}>
          Tambah
        </button>
      </div>
    </div>
  );
}

// Supplier langganan. Tidak membatasi PO; pembatasan ada di Source List di bawah.
function SupplierUtamaSelect({ value, currentName, onChange }: { value: number | null; currentName?: string | null; onChange: (id: number | null) => void }) {
  const { data, isError } = useGetSuppliersQuery({ per_page: 1000 });
  const options = ((data?.suppliers || data?.data || []) as any[]).map((s) => ({ id: s.id, code: s.code, name: s.company_name || s.name }));
  // Peran tanpa izin supplier tidak menerima daftarnya; nama yang sudah tersimpan tetap harus terlihat.
  if (value && !options.some((o) => o.id === value)) options.unshift({ id: value, code: '', name: currentName || `Supplier #${value}` });
  return (
    <div>
      <label className="block text-sm mb-1">Supplier Utama</label>
      <SearchableSelect options={options} value={value} onChange={(v) => onChange(v ? Number(v) : null)} placeholder="Belum diisi" disabled={isError} />
      {isError && <p className="text-xs text-gray-500 mt-1 dark:text-gray-400">Hanya bisa dilihat. Supplier diisi oleh Purchasing.</p>}
    </div>
  );
}

// Source List (SAP MM concept) - supplier mana saja yang boleh dipakai untuk material ini.
// Opt-in: material tanpa baris di sini tetap tidak dibatasi (routes/purchasing.py::create_purchase_order
// baru menolak PO kalau material SUDAH punya minimal 1 baris approved_vendors di sini).
function ApprovedVendorsManager({ materialId }: { materialId: number }) {
  const { data: vendorsData, refetch } = useGetApprovedVendorsQuery({ material_id: materialId });
  const { data: suppliersData } = useGetSuppliersQuery({ per_page: 1000 });
  const [createVendor, { isLoading: creating }] = useCreateApprovedVendorMutation();
  const [updateVendor] = useUpdateApprovedVendorMutation();
  const [deleteVendor] = useDeleteApprovedVendorMutation();

  const [supplierId, setSupplierId] = useState<number | null>(null);
  const [isPreferred, setIsPreferred] = useState(false);

  const approved: any[] = vendorsData?.approved_vendors || vendorsData?.data || [];
  const suppliers: any[] = suppliersData?.suppliers || suppliersData?.data || [];
  const supplierOptions = suppliers.map((s) => ({ id: s.id, name: `${s.code} - ${s.name}` }));
  const alreadyApprovedIds = new Set(approved.map((a) => a.supplier_id));

  const handleAdd = async () => {
    if (!supplierId) {
      toast.error('Pilih supplier dulu');
      return;
    }
    if (alreadyApprovedIds.has(supplierId)) {
      toast.error('Supplier ini sudah ada di source list');
      return;
    }
    try {
      await createVendor({ material_id: materialId, supplier_id: supplierId, is_preferred: isPreferred }).unwrap();
      toast.success('Supplier ditambahkan ke source list');
      setSupplierId(null);
      setIsPreferred(false);
      refetch();
    } catch (e: any) {
      toast.error(e?.data?.error || e?.data?.message || 'Gagal menambah supplier');
    }
  };

  const handleTogglePreferred = async (row: any) => {
    try {
      await updateVendor({ id: row.id, is_preferred: !row.is_preferred }).unwrap();
      refetch();
    } catch (e: any) {
      toast.error(e?.data?.error || 'Gagal memperbarui');
    }
  };

  const handleDelete = async (id: number) => {
    try {
      await deleteVendor(id).unwrap();
      toast.success('Supplier dihapus dari source list');
      refetch();
    } catch (e: any) {
      toast.error(e?.data?.error || 'Gagal menghapus');
    }
  };

  return (
    <div>
      {approved.length === 0 ? (
        <p className="text-xs text-gray-500 dark:text-gray-400 mb-2">
          Belum dibatasi - material ini bisa dibeli dari supplier manapun. Tambahkan supplier di bawah untuk mulai membatasi (opt-in).
        </p>
      ) : (
        <p className="text-xs text-amber-600 dark:text-amber-400 mb-2">
          Dibatasi - PO untuk material ini hanya bisa dibuat ke {approved.length} supplier di bawah.
        </p>
      )}
      {approved.length > 0 && (
        <div className="space-y-1 mb-3">
          {approved.map((a) => (
            <div key={a.id} className="flex items-center justify-between text-sm border border-gray-200 dark:border-gray-700 rounded px-3 py-1.5">
              <span>
                {a.supplier_name || a.supplier?.name || `Supplier #${a.supplier_id}`}
                {a.is_preferred && <span className="ml-2 text-xs text-primary-600 font-medium dark:text-primary-400">Preferred</span>}
              </span>
              <div className="flex items-center gap-3 flex-wrap">
                <button
                  className="text-xs text-gray-500 hover:text-primary-600 dark:text-gray-400"
                  onClick={() => handleTogglePreferred(a)}
                >
                  {a.is_preferred ? 'Batal preferred' : 'Jadikan preferred'}
                </button>
                <button onClick={() => handleDelete(a.id)} className="text-red-500 hover:text-red-700">
                  <TrashIcon className="h-4 w-4" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="flex items-center gap-2 text-sm flex-wrap">
        <div className="w-64">
          <SearchableSelect
            options={supplierOptions}
            value={supplierId}
            onChange={(v) => setSupplierId(v === null ? null : Number(v))}
            placeholder="Pilih supplier..."
          />
        </div>
        <label className="flex items-center gap-1 text-xs">
          <input type="checkbox" checked={isPreferred} onChange={(e) => setIsPreferred(e.target.checked)} />
          Preferred
        </label>
        <button className="btn-secondary" disabled={creating} onClick={handleAdd}>
          Tambah
        </button>
      </div>
    </div>
  );
}
