import React, { useState, useEffect, useMemo } from 'react';
import axiosInstance from '../../utils/axiosConfig';
import { toast } from 'react-hot-toast';
import {
  ArrowsRightLeftIcon,
  MagnifyingGlassIcon,
  ArrowUpIcon,
  ArrowDownIcon,
  FunnelIcon,
  ArrowDownTrayIcon,
  TableCellsIcon,
  XMarkIcon,
  CubeIcon,
  BanknotesIcon,
  DocumentTextIcon,
  ChevronDownIcon,
} from '@heroicons/react/24/outline';
import { useUrlFilter, useUrlPage } from '../../hooks/useUrlState'
import { useBolehLihatHarga } from '../../hooks/useBolehLihatHarga'

const REFERENCE_TYPE_LABELS: Record<string, string> = {
  purchase_order: 'Purchase Order',
  grn_inspection: 'GRN Inspection',
  work_order: 'Work Order',
  material_issue: 'Material Issue',
  material_usage: 'Pemakaian Barang',
  material_usage_cancel: 'Pembatalan Pemakaian Barang',
  sales_order: 'Sales Order',
  transfer_order: 'Transfer Gudang',
  purchase_return: 'Retur Pembelian',
  stock_opname: 'Stock Opname',
  qc_inspection: 'QC Inspection',
  fg_conversion: 'FG Conversion',
  work_order_revert: 'Pembatalan SPK',
  wo_cancellation_reversal: 'Pembatalan SPK',
  batch_confirmation_cancel: 'Pembatalan Konfirmasi Batch',
  production_buffer: 'Buffer Produksi',
  shift_production: 'Produksi Shift',
  inventory_adjustment: 'Penyesuaian Stok',
  manual_input: 'Input Manual',
  quick_add: 'Tambah Cepat',
  manual_entry: 'Entry Manual',
  production_approval: 'Approval Produksi',
};

const ACCOUNT_SOURCE_LABEL: Record<string, string> = {
  item_override: 'Item',
  category_default: 'Kategori',
  global_default: 'Global',
  unresolved: 'Belum resolve',
};

const typeLabels: Record<string, string> = {
  production_output: 'Output Produksi',
  production_receipt: 'Penerimaan Produksi',
  material_issue: 'Pengeluaran Material',
  material_usage: 'Pemakaian Barang',
  material_usage_reversal: 'Pembatalan Pemakaian',
  goods_receipt: 'Penerimaan Barang',
  sales_delivery: 'Pengiriman',
  stock_in: 'Stok Masuk',
  stock_out: 'Stok Keluar',
  // Pemindahan Barang menulis dua baris: 'transfer_out' lalu 'transfer_in'.
  // Dulu hanya 'transfer' gaya lama yang ada di sini, jadi penyaring "Transfer"
  // tidak pernah cocok dengan satu pun pemindahan yang sebenarnya.
  transfer_out: 'Pemindahan Keluar',
  transfer_in: 'Pemindahan Masuk',
  transfer_return: 'Pemindahan Dikembalikan',
  transfer: 'Transfer (lama)',
  adjustment: 'Penyesuaian',
  fg_conversion: 'Konversi FG',
  wip_in: 'WIP Masuk',
  wip_out: 'WIP Keluar',
  scrap: 'Scrap',
  qc_disposition: 'Disposisi QC',
};

// SAP-style 3-digit movement type codes (SAP-equivalence plan item #1,
// 2026-10-05) - mirrors utils.inventory_helpers.derive_movement_type_code()
// on the backend. Distinct from `typeLabels` above, which filters the raw
// free-text transaction_type column, not this persisted code.
const MOVEMENT_TYPE_LABELS: Record<string, string> = {
  '101': '101 - Penerimaan Barang dari Vendor',
  '131': '131 - Penerimaan Barang Jadi Produksi',
  '261': '261 - Pengeluaran Bahan Baku ke SPK',
  '262': '262 - Pembatalan Pengeluaran Bahan Baku',
  '311': '311 - Transfer Antar Gudang/Lokasi',
  '551': '551 - Barang Rusak / Reject / QC Disposition',
  '552': '552 - Reject dari Produksi',
  '601': '601 - Pengiriman ke Pelanggan',
  '701': '701 - Penyesuaian Opname (Lebih)',
  '702': '702 - Penyesuaian Opname (Kurang)',
  '999': '999 - Lainnya',
};

interface Transaction {
  id: number;
  transaction_number: string;
  transaction_type: string;
  transaction_date: string;
  item_type: string;
  item_code: string;
  item_name: string;
  quantity: number;
  uom: string;
  direction: string;
  from_location: string | null;
  to_location: string | null;
  batch_number: string | null;
  reference_type: string | null;
  reference_id: number | null;
  reference_number: string | null;
  wo_number: string | null;
  machine_name: string | null;
  shift: string | null;
  unit_cost: number | null;
  total_cost: number | null;
  status: string;
  created_by: string | null;
  created_at: string;
  movement_type_code: string;
  movement_type_label: string;
  resolved_account: { code: string | null; name: string | null; source: string };
  accounting_entry_number: string | null;
  accounting_entry_status: string | null;
  running_balance: number | null;
  running_balance_location: string | null;   // gudang pemilik saldo di atas
  pasangan: string | null;                   // kunci dua kaki satu pemindahan
  jejak_terpakai: number | null;             // keluar lagi dari gudang tujuan sesudah baris ini
  jejak_sisa: number | null;                 // sisa batch ini di gudang tujuan
}

interface Account {
  id: number;
  code: string;
  name: string;
}

interface WarehouseLocationOpt {
  id: number;
  location_code: string;
  zone_id?: number;
  zone_name?: string;
}

const formatRupiah = (n: number | null | undefined) => {
  if (n === null || n === undefined) return '-';
  return `Rp ${n.toLocaleString('id-ID', { maximumFractionDigits: 0 })}`;
};

const toISODate = (d: Date) => d.toISOString().slice(0, 10);

// ---- Field Catalog: every column this ALV grid can show, checkbox-toggle
// + reorder in the toolbar's "Tampilan Kolom" panel, persisted per user via
// GET/PUT /api/wms/table-preferences/wms_transactions. `sortKey` maps a
// column to the backend's sort_by values (see routes/wms_advanced.py's
// sortable_columns) - omitted for columns the backend can't sort by
// (computed fields like resolved_account, or joined display text).
interface ColumnDef {
  key: string;
  label: string;
  sortKey?: string;
  align?: 'left' | 'right' | 'center';
  hint?: string;      // keterangan kolom, muncul saat kursor berhenti di judulnya
}

const COLUMN_CATALOG: ColumnDef[] = [
  // Isinya TXN-xxxx, nomor baris mutasi buatan sistem - bukan dokumen yang
  // dipegang orang gudang. Dokumen yang sebenarnya ada di kolom 'reference'.
  { key: 'transaction_number', label: 'No. Mutasi', sortKey: 'transaction_number' },
  // Nama gerakannya dipindah ke tooltip: dicetak penuh di tiap baris, kolom ini
  // sendirian memakan sepertiga lebar tabel (keluhan 2026-12-02).
  { key: 'movement_type_code', label: 'Gerakan', sortKey: 'transaction_type',
    hint: 'Jenis perpindahan barang. Angka kecil di sampingnya kode gerakan ala SAP.' },
  { key: 'direction', label: 'Arah', align: 'center' },
  { key: 'item', label: 'Barang' },
  // Arah ikut di sini sebagai panah, jadi kolom Arah tidak perlu ditampilkan lagi.
  { key: 'quantity', label: 'Qty', sortKey: 'quantity', align: 'right' },
  // Reconstructed read-time (not a stored snapshot - see get_running_balances()
  // in routes/wms_advanced.py), cumulative per item PER GUDANG, ordered
  // chronologically - sama seperti kartu stok tulis tangan. Not sortable
  // server-side (window-function result, not a plain column) - sorting the
  // visible page by this column wouldn't reflect the true running order anyway.
  { key: 'running_balance', label: 'Saldo Gudang', align: 'right',
    hint: 'Saldo barang ini di gudang yang tertulis di bawah angkanya: gudang asal untuk baris keluar, gudang tujuan untuk baris masuk. Sama seperti kartu stok gudang.' },
  { key: 'total_cost', label: 'Nilai', sortKey: 'total_cost', align: 'right' },
  { key: 'resolved_account', label: 'Akun' },
  { key: 'accounting_entry_number', label: 'Jurnal' },
  { key: 'batch_number', label: 'Batch', sortKey: 'batch_number' },
  // Pemindahan ke gudang lain hampir tidak pernah habis persis. Sisanya harus
  // kelihatan dari daftar - kalau harus diklik satu per satu, yang masih
  // bersisa tidak akan pernah ketahuan (Finance, 2026-12-02).
  { key: 'jejak', label: 'Terpakai / Sisa', align: 'right',
    hint: 'Sesudah mutasi ini: berapa yang keluar lagi dari gudang tujuan, dan berapa sisa batch ini di sana. Klik barisnya untuk jejak lengkapnya.' },
  { key: 'location', label: 'Gudang Asal/Tujuan' },
  { key: 'unit_cost', label: 'Unit Cost', align: 'right' },
  { key: 'reference', label: 'Dokumen', hint: 'Dokumen yang menyebabkan mutasi ini: penerimaan, surat jalan, SPK, pemindahan.' },
  { key: 'machine_shift', label: 'Mesin / Shift' },
  { key: 'transaction_date', label: 'Tanggal', sortKey: 'transaction_date' },
  { key: 'created_by', label: 'Dibuat Oleh' },
];

// Delapan kolom, bukan dua belas. Arah sudah jadi panah di kolom Qty, dan
// gudangnya sudah tercetak di bawah Saldo Gudang - dua kolom itu dulu cuma
// mengulang yang sudah ada sambil melebarkan tabel.
/** Satu daftar, dua pembaca.
 *
 *  Gudang membaca barang dan jumlahnya; Akuntansi membaca nilai, akun, dan
 *  nomor jurnalnya. Satu susunan bawaan untuk keduanya selalu salah di salah
 *  satu sisi - kemarin tabelnya dipersempit untuk gudang dan kolom andalan
 *  Finance ikut hilang. Jadi disediakan dua susunan siap pakai. */
const PRESET: { nama: string; keterangan: string; kolom: string[] }[] = [
  {
    nama: 'Gudang',
    keterangan: 'Barang, jumlah, dan saldo per gudang',
    kolom: ['transaction_date', 'reference', 'movement_type_code', 'item', 'quantity',
            'running_balance', 'batch_number', 'jejak'],
  },
  {
    nama: 'Akuntansi',
    keterangan: 'Nilai, akun COA, dan nomor jurnalnya',
    kolom: ['transaction_date', 'reference', 'movement_type_code', 'item', 'quantity',
            'total_cost', 'resolved_account', 'accounting_entry_number'],
  },
];

const DEFAULT_COLUMNS = PRESET[0].kolom;

// Kolom rupiah - disembunyikan untuk akun tanpa izin harga.lihat (Presdir
// 2026-12-14). Server sudah membuang isinya; ini supaya kolomnya tidak tampil
// kosong satu kolom penuh.
const KOLOM_HARGA = new Set(['total_cost', 'unit_cost', 'resolved_account', 'accounting_entry_number']);

const VIEW_KEY = 'wms_transactions';

const TransactionsPage: React.FC = () => {
  const bolehHarga = useBolehLihatHarga();
  const [data, setData] = useState<Transaction[]>([]);
  const [loading, setLoading] = useState(false);
  // MB51-style selection screen: no data is queried until the user runs a
  // search - the page opens to an empty state, not a blind full-table dump.
  const [hasSearched, setHasSearched] = useState(false);

  // ---- Selection screen (MB51-style search criteria) ----
  const [itemSearch, setItemSearch] = useState('');
  const [typeFilters, setTypeFilters] = useState<string[]>([]);
  const [typeDropdownOpen, setTypeDropdownOpen] = useState(false);
  const [movementTypeFilters, setMovementTypeFilters] = useState<string[]>([]);
  const [movementTypeDropdownOpen, setMovementTypeDropdownOpen] = useState(false);
  const [accountFilter, setAccountFilter] = useUrlFilter<string>('akun', '')
  const [locationFilter, setLocationFilter] = useUrlFilter<string>('lokasi', '')
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [batchFilter, setBatchFilter] = useUrlFilter<string>('batch', '')

  const [accounts, setAccounts] = useState<Account[]>([]);
  const [locations, setLocations] = useState<WarehouseLocationOpt[]>([]);

  // ---- Toolbar ----
  const [resultSearch, setResultSearch] = useState('');
  const [visibleColumns, setVisibleColumns] = useState<string[]>(DEFAULT_COLUMNS);
  const [catalogOpen, setCatalogOpen] = useState(false);
  const [catalogSaving, setCatalogSaving] = useState(false);

  // ALV-style sortable columns (click a header)
  const [sortBy, setSortBy] = useUrlFilter<string>('urut', 'transaction_date')
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');

  const [page, setPage] = useUrlPage()
  const [totalPages, setTotalPages] = useState(1);
  const [total, setTotal] = useState(0);
  const [summary, setSummary] = useState<{
    total_in: number; total_out: number; net: number;
    total_amount_in: number; total_amount_out: number; net_amount: number;
    grand_total_qty: number; grand_total_amount: number;
    // Jumlah dipisah per satuan; rupiah hanya dari baris yang membawa nilai.
    qty_per_satuan?: { uom: string; masuk: number; keluar: number; net: number }[];
    baris_total?: number; baris_bernilai?: number;
  } | null>(null);

  // ---- Slide-over drawer ----
  const [drawerTxnId, setDrawerTxnId] = useState<number | null>(null);
  const [drawerData, setDrawerData] = useState<any>(null);
  const [drawerLoading, setDrawerLoading] = useState(false);
  const [drawerTab, setDrawerTab] = useState<'fisik' | 'jejak' | 'jurnal' | 'flow'>('fisik');

  // Lokasi dikelompokkan per gudangnya, dengan satu baris "Seluruh <gudang>"
  // di tiap kelompok. Dulu pilihannya hanya kode lokasi telanjang, jadi yang
  // membacanya harus hafal lokasi mana milik gudang mana.
  const gudangBertingkat = useMemo(() => {
    const peta = new Map<string, { key: string; nama: string; zone_id?: number; lokasi: WarehouseLocationOpt[] }>();
    for (const l of locations) {
      const key = l.zone_id ? `z${l.zone_id}` : (l.zone_name || 'lain');
      if (!peta.has(key)) peta.set(key, { key, nama: l.zone_name || 'Tanpa gudang', zone_id: l.zone_id, lokasi: [] });
      peta.get(key)!.lokasi.push(l);
    }
    return [...peta.values()].sort((a, b) => a.nama.localeCompare(b.nama));
  }, [locations]);

  const buildParams = () => {
    const params: any = {};
    if (itemSearch) params.search = itemSearch;
    if (typeFilters.length > 0) params.type = typeFilters.join(',');
    if (movementTypeFilters.length > 0) params.movement_type = movementTypeFilters.join(',');
    if (accountFilter) params.account_code = accountFilter;
    // Satu pilihan, dua tingkat: "z:<id>" berarti seluruh gudang, angka biasa
    // berarti satu lokasi rak. Mutasi per GUDANG yang diminta pemilik
    // (2026-12-10) tidak bisa dijawab oleh saringan per lokasi - satu gudang
    // punya beberapa lokasi, jadi harus dicari beberapa kali.
    if (locationFilter.startsWith('z:')) params.zone_id = locationFilter.slice(2);
    else if (locationFilter) params.location_id = locationFilter;
    if (batchFilter) params.batch_number = batchFilter;
    if (startDate) params.start_date = startDate;
    if (endDate) params.end_date = endDate;
    return params;
  };

  useEffect(() => {
    axiosInstance.get('/api/finance/accounts').then((res) => {
      const list = (res.data?.accounts || []).filter((a: any) => !a.is_header);
      setAccounts(list.map((a: any) => ({ id: a.id, code: a.code, name: a.name })));
    }).catch(() => {});
    axiosInstance.get('/api/warehouse/locations', { params: { per_page: 200 } }).then((res) => {
      setLocations(res.data?.locations || []);
    }).catch(() => {});
    // Field Catalog: restore this user's saved column selection/order, if any.
    axiosInstance.get(`/api/wms/table-preferences/${VIEW_KEY}`)
      .then((res) => {
        const saved = res.data?.visible_columns;
        if (Array.isArray(saved) && saved.length > 0) setVisibleColumns(saved);
      })
      .catch(() => { /* 404 = never saved one, keep DEFAULT_COLUMNS */ });
  }, []);

  // MB51-style selection screen: nothing loads until the user runs a
  // search (page 1 shows an empty state, not a blind full-table dump).
  // Once they have, page/sort changes re-query automatically as before.
  useEffect(() => {
    if (!hasSearched) return;
    fetchData();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page, sortBy, sortDir]);

  const fetchData = async () => {
    try {
      setLoading(true);
      const params = { ...buildParams(), page, per_page: 50, sort_by: sortBy, sort_dir: sortDir };
      const res = await axiosInstance.get('/api/wms/transactions', { params });
      setData(res.data.transactions);
      setTotalPages(res.data.pagination.pages);
      setTotal(res.data.pagination.total);
    } catch (err: any) {
      toast.error('Gagal memuat transaksi');
    } finally {
      setLoading(false);
    }
  };

  const fetchSummary = async () => {
    try {
      const res = await axiosInstance.get('/api/wms/transactions/summary', { params: buildParams() });
      setSummary(res.data);
    } catch (err: any) {
      // non-critical, ignore
    }
  };

  const runSearch = () => {
    setHasSearched(true);
    setPage(1);
    fetchData();
    fetchSummary();
  };

  const applyDateShortcut = (shortcut: 'today' | '7days' | 'month') => {
    const now = new Date();
    if (shortcut === 'today') {
      setStartDate(toISODate(now));
      setEndDate(toISODate(now));
    } else if (shortcut === '7days') {
      const from = new Date(now);
      from.setDate(from.getDate() - 7);
      setStartDate(toISODate(from));
      setEndDate(toISODate(now));
    } else {
      const from = new Date(now.getFullYear(), now.getMonth(), 1);
      setStartDate(toISODate(from));
      setEndDate(toISODate(now));
    }
  };

  const resetFilters = () => {
    setItemSearch('');
    setTypeFilters([]);
    setMovementTypeFilters([]);
    setAccountFilter('');
    setLocationFilter('');
    setStartDate('');
    setEndDate('');
    setBatchFilter('');
    setPage(1);
    setTimeout(() => { fetchData(); fetchSummary(); }, 0);
  };

  const toggleTypeFilter = (t: string) => {
    setTypeFilters((prev) => prev.includes(t) ? prev.filter((x) => x !== t) : [...prev, t]);
  };

  const toggleMovementTypeFilter = (t: string) => {
    setMovementTypeFilters((prev) => prev.includes(t) ? prev.filter((x) => x !== t) : [...prev, t]);
  };

  // ALV-style header click-to-sort: same column toggles asc/desc, a
  // different column starts at desc.
  const handleSort = (col: ColumnDef) => {
    if (!col.sortKey) return;
    if (sortBy === col.sortKey) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortBy(col.sortKey);
      setSortDir('desc');
    }
    setPage(1);
  };

  // Field Catalog: toggle a column's visibility, keeping catalog order.
  const toggleColumn = (key: string) => {
    setVisibleColumns((prev) => {
      if (prev.includes(key)) return prev.filter((k) => k !== key);
      // Re-insert respecting the catalog's canonical order.
      const order = COLUMN_CATALOG.map((c) => c.key);
      return [...prev, key].sort((a, b) => order.indexOf(a) - order.indexOf(b));
    });
  };

  const moveColumn = (key: string, dir: -1 | 1) => {
    setVisibleColumns((prev) => {
      const idx = prev.indexOf(key);
      const next = idx + dir;
      if (idx === -1 || next < 0 || next >= prev.length) return prev;
      const copy = [...prev];
      [copy[idx], copy[next]] = [copy[next], copy[idx]];
      return copy;
    });
  };

  const saveColumnCatalog = async () => {
    setCatalogSaving(true);
    try {
      await axiosInstance.put(`/api/wms/table-preferences/${VIEW_KEY}`, { visible_columns: visibleColumns });
      toast.success('Tampilan kolom disimpan');
      setCatalogOpen(false);
    } catch (err) {
      toast.error('Gagal menyimpan tampilan kolom');
    } finally {
      setCatalogSaving(false);
    }
  };

  const resetColumnCatalog = () => setVisibleColumns(DEFAULT_COLUMNS);
  const kolomTampil = bolehHarga ? visibleColumns : visibleColumns.filter((k) => !KOLOM_HARGA.has(k));
  const katalogTampil = bolehHarga ? COLUMN_CATALOG : COLUMN_CATALOG.filter((c) => !KOLOM_HARGA.has(c.key));

  // Client-side "cari di hasil" - filters the currently loaded page without a new request
  const visibleRows = useMemo(() => {
    if (!resultSearch.trim()) return data;
    const q = resultSearch.trim().toLowerCase();
    return data.filter((t) =>
      t.transaction_number.toLowerCase().includes(q) ||
      (t.item_name || '').toLowerCase().includes(q) ||
      (t.item_code || '').toLowerCase().includes(q) ||
      (t.reference_number || '').toLowerCase().includes(q) ||
      (t.batch_number || '').toLowerCase().includes(q)
    );
  }, [data, resultSearch]);

  const buildExportRows = () => visibleRows.map((txn) => ({
    'No. Dokumen': txn.transaction_number,
    'Tgl Posting': txn.transaction_date ? new Date(txn.transaction_date).toLocaleString('id-ID') : '',
    'Kode Gerakan': txn.movement_type_code,
    'Nama Gerakan': txn.movement_type_label,
    'Arah': txn.direction === 'in' ? 'Masuk' : 'Keluar',
    'Kode Barang': txn.item_code,
    'Nama Barang': txn.item_name,
    'Qty': txn.quantity,
    'UOM': txn.uom || '',
    ...(bolehHarga ? { 'Nilai (Rp)': txn.total_cost || 0 } : {}),
    'Dari Lokasi': txn.from_location || '',
    'Ke Lokasi': txn.to_location || '',
    'Akun COA': txn.resolved_account?.code ? `${txn.resolved_account.code} - ${txn.resolved_account.name}` : '',
    'Sumber Akun': txn.resolved_account?.source ? (ACCOUNT_SOURCE_LABEL[txn.resolved_account.source] || txn.resolved_account.source) : '',
    'No. Jurnal': txn.accounting_entry_number || '',
    'Tipe Dokumen Sumber': txn.reference_type ? (REFERENCE_TYPE_LABELS[txn.reference_type] || txn.reference_type) : '',
    'No. Dokumen Sumber': txn.reference_number || '',
    'No. Batch': txn.batch_number || '',
    'Dibuat Oleh': txn.created_by || '',
  }));

  const handleExportExcel = async () => {
    // xlsx 3,2 MB di mode dev - diambil hanya saat tombol ekspor ditekan.
    const XLSX = await import('xlsx')
    if (visibleRows.length === 0) {
      toast.error('Tidak ada data untuk diekspor pada halaman ini');
      return;
    }
    const wb = XLSX.utils.book_new();
    const ws = XLSX.utils.json_to_sheet(buildExportRows());
    XLSX.utils.book_append_sheet(wb, ws, 'Transaksi Stok');
    XLSX.writeFile(wb, `transaksi-stok-${toISODate(new Date())}.xlsx`);
  };

  const handleExportCSV = () => {
    if (visibleRows.length === 0) {
      toast.error('Tidak ada data untuk diekspor pada halaman ini');
      return;
    }
    const rows = buildExportRows();
    const headers = Object.keys(rows[0]);
    const csv = [
      headers.join(','),
      ...rows.map((r: any) => headers.map((h) => {
        const v = r[h];
        return typeof v === 'string' && v.includes(',') ? `"${v}"` : v;
      }).join(',')),
    ].join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `transaksi-stok-${toISODate(new Date())}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const openDrawer = async (id: number) => {
    setDrawerTxnId(id);
    setDrawerTab('fisik');
    setDrawerLoading(true);
    try {
      const res = await axiosInstance.get(`/api/wms/transactions/${id}`);
      setDrawerData(res.data.transaction);
    } catch (err) {
      toast.error('Gagal memuat detail transaksi');
    } finally {
      setDrawerLoading(false);
    }
  };

  const closeDrawer = () => {
    setDrawerTxnId(null);
    setDrawerData(null);
  };

  // Generic per-column cell renderer, driven by the Field Catalog - one
  // switch instead of a hand-written <td> per (layout mode x column)
  // combination like the old Mode Standar/Audit Lengkap toggle had.
  const renderCell = (txn: Transaction, key: string) => {
    switch (key) {
      case 'transaction_number':
        return <span className="text-gray-700 dark:text-gray-200">{txn.transaction_number}</span>;
      case 'movement_type_code':
        return (
          <>
            {/* Namanya yang dibaca orang; kodenya tetap ada tapi tidak lagi
                menyetir lebar kolom. */}
            <span className="font-sans text-gray-700 dark:text-gray-200">{txn.movement_type_label}</span>
            <span className="ml-1 text-[10px] text-gray-400" title="Kode gerakan">{txn.movement_type_code}</span>
            {txn.pasangan && (
              <span
                className="ml-1 inline-flex items-center rounded bg-sky-50 px-1 text-[10px] font-medium text-sky-700 dark:bg-sky-900/30 dark:text-sky-300"
                title="Pemindahan antar gudang: dua baris berpasangan, keluar dari gudang asal dan masuk ke gudang tujuan. Baris pasangannya bertanda sama."
              >⇄ {nomorPasangan(txn.pasangan)}</span>
            )}
          </>
        );
      case 'direction':
        return txn.direction === 'in' ? (
          <ArrowDownIcon className="h-4 w-4 text-green-600 inline dark:text-green-400" />
        ) : (
          <ArrowUpIcon className="h-4 w-4 text-red-600 inline dark:text-red-400" />
        );
      case 'item':
        return (
          <div className="font-sans max-w-[16rem]">
            <div className="truncate font-medium text-gray-900 dark:text-white" title={txn.item_name}>{txn.item_name}</div>
            <div className="text-[11px] text-gray-400">{txn.item_code}</div>
          </div>
        );
      case 'quantity':
        return (
          <span className="inline-flex items-center justify-end gap-1 whitespace-nowrap" title={txn.direction === 'in' ? 'Masuk' : 'Keluar'}>
            {txn.direction === 'in'
              ? <ArrowDownIcon className="h-3.5 w-3.5 shrink-0 text-green-600 dark:text-green-400" aria-label="Masuk" />
              : <ArrowUpIcon className="h-3.5 w-3.5 shrink-0 text-red-600 dark:text-red-400" aria-label="Keluar" />}
            {(txn.direction === 'in' ? txn.quantity : -txn.quantity).toLocaleString('id-ID')}
            <span className="text-gray-400 text-[11px]">{txn.uom}</span>
          </span>
        );
      case 'running_balance':
        // Saldo ini milik SATU gudang (asal untuk baris keluar, tujuan untuk
        // baris masuk). Nama gudangnya ikut dicetak di bawah angkanya: kolom
        // Lokasi bisa saja sedang disembunyikan, dan tanpa itu angkanya tidak
        // terbaca milik gudang yang mana.
        return txn.running_balance !== null && txn.running_balance !== undefined ? (
          <div>
            <span className={txn.running_balance < 0 ? 'text-red-600 font-medium dark:text-red-400' : 'text-gray-700 dark:text-gray-200'}>
              {txn.running_balance.toLocaleString('id-ID')}
            </span>
            {txn.running_balance_location && (
              <span className="block text-[11px] text-gray-400">{txn.running_balance_location}</span>
            )}
          </div>
        ) : <span className="text-gray-300">-</span>;
      case 'jejak':
        if (txn.jejak_sisa === null || txn.jejak_sisa === undefined) {
          return <span className="text-gray-300">-</span>;
        }
        return (
          <div className="whitespace-nowrap">
            <span className="text-gray-500 dark:text-gray-400">
              {Number(txn.jejak_terpakai || 0).toLocaleString('id-ID')}
            </span>
            <span className="mx-1 text-gray-300">/</span>
            <span className={Number(txn.jejak_sisa) > 0
              ? 'font-medium text-amber-700 dark:text-amber-300'
              : 'text-gray-400'}>
              {Number(txn.jejak_sisa).toLocaleString('id-ID')}
            </span>
            <span className="ml-1 text-[11px] text-gray-400">{txn.uom}</span>
          </div>
        );
      case 'total_cost':
        return txn.total_cost ? formatRupiah(txn.total_cost) : <span className="text-gray-300">-</span>;
      case 'resolved_account':
        return txn.resolved_account?.code ? (
          <div className="font-sans">
            <div className="text-gray-900 text-xs dark:text-white">{txn.resolved_account.code}</div>
            <span className={`inline-block px-1.5 py-0.5 rounded text-[10px] font-medium ${
              txn.resolved_account.source === 'item_override' ? 'bg-blue-50 text-blue-600 dark:bg-blue-900/20 dark:text-blue-400' :
              txn.resolved_account.source === 'category_default' ? 'bg-purple-50 text-purple-600 dark:bg-purple-900/20 dark:text-purple-400' :
              'bg-gray-100 text-gray-500 dark:bg-gray-700 dark:text-gray-400'
            } dark:bg-gray-700 dark:text-gray-400 dark:bg-blue-900/20 dark:bg-purple-900/20 dark:text-blue-400 dark:text-purple-400`}>
              {ACCOUNT_SOURCE_LABEL[txn.resolved_account.source] || txn.resolved_account.source}
            </span>
          </div>
        ) : (
          <span className="inline-block px-1.5 py-0.5 rounded text-[10px] font-medium bg-amber-50 text-amber-600 font-sans dark:bg-amber-900/20 dark:text-amber-400">Belum diselesaikan</span>
        );
      case 'accounting_entry_number':
        return txn.accounting_entry_number ? <span className="text-green-700 dark:text-green-300">{txn.accounting_entry_number}</span> : <span className="text-gray-300">-</span>;
      case 'batch_number':
        return <span className="text-gray-600 dark:text-gray-300">{txn.batch_number || '-'}</span>;
      case 'location':
        return <span className="font-sans text-xs text-gray-600 dark:text-gray-300">{txn.from_location || '-'} {txn.to_location ? `→ ${txn.to_location}` : ''}</span>;
      case 'unit_cost':
        return txn.unit_cost ? formatRupiah(txn.unit_cost) : '-';
      case 'reference':
        return (
          <div className="font-sans text-xs">
            {txn.reference_type && <div className="text-gray-700 dark:text-gray-200">{REFERENCE_TYPE_LABELS[txn.reference_type] || txn.reference_type}</div>}
            {txn.reference_number && <div className="text-gray-400">{txn.reference_number}</div>}
          </div>
        );
      case 'machine_shift':
        return <span className="font-sans text-xs text-gray-600 dark:text-gray-300">{[txn.machine_name, txn.shift].filter(Boolean).join(' / ') || '-'}</span>;
      case 'transaction_date':
        return (
          <span className="font-sans text-xs text-gray-500 dark:text-gray-400">
            {txn.transaction_date ? new Date(txn.transaction_date).toLocaleString('id-ID', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '-'}
          </span>
        );
      case 'created_by':
        return <span className="font-sans text-xs text-gray-500 dark:text-gray-400">{txn.created_by || '-'}</span>;
      default:
        return null;
    }
  };

  // Subtotal footer row: sums a numeric column across the CURRENTLY LOADED
  // page (backend's grand_total_* covers the whole filtered set - shown
  // separately in the summary cards above the table).
  /** Nomor urut pasangan di halaman ini. Dua kaki satu pemindahan membawa
   *  kunci yang sama dari server, lalu diberi angka kecil yang sama di layar -
   *  itu yang membuat keduanya terbaca sepasang tanpa harus membandingkan
   *  nomor dokumen yang kebetulan berbeda. */
  const petaPasangan = useMemo(() => {
    const peta = new Map<string, number>();
    visibleRows.forEach((t) => {
      if (t.pasangan && !peta.has(t.pasangan)) peta.set(t.pasangan, peta.size + 1);
    });
    return peta;
  }, [visibleRows]);
  const nomorPasangan = (kunci: string) => petaPasangan.get(kunci) ?? '';

  /** Jumlah per satuan untuk kartu ringkasan. Kilogram, pcs, dan liter tidak
   *  bisa dijadikan satu angka - ditampilkan berjejer, yang terbesar di depan. */
  const perSatuan = (bagian: 'masuk' | 'keluar' | 'net') => {
    const daftar = summary?.qty_per_satuan || [];
    if (!daftar.length) return '0';
    return (
      <span className="flex flex-col gap-0.5 leading-tight">
        {daftar.slice(0, 3).map((d) => (
          <span key={d.uom} className="whitespace-nowrap">
            {bagian === 'net' && d.net >= 0 ? '+' : ''}{d[bagian].toLocaleString('id-ID')}
            <span className="ml-1 text-sm font-normal text-gray-400">{d.uom}</span>
          </span>
        ))}
      </span>
    );
  };

  const pageSubtotalNilai = () =>
    visibleRows.reduce((sum, t) => sum + (Number(t.total_cost) || 0), 0);

  /** Subtotal kuantitas HARUS per satuan dan bertanda.
   *
   *  Sebelumnya semua baris dijumlah apa adanya: kilogram, pcs, dan liter jadi
   *  satu angka, dan yang masuk ditambahkan ke yang keluar. Angkanya tidak
   *  berarti apa-apa tapi tampil seperti angka resmi (keluhan 2026-12-02). */
  const pageSubtotalQty = () => {
    const per = new Map<string, number>();
    visibleRows.forEach((t) => {
      const uom = t.uom || '-';
      const nilai = t.direction === 'in' ? Number(t.quantity) : -Number(t.quantity);
      per.set(uom, (per.get(uom) || 0) + (nilai || 0));
    });
    return [...per.entries()];
  };

  return (
    <div className="p-6 space-y-6">
      <div>
        <div className="fn-label mb-1.5">WMS · MUTASI</div>
        <h1 className="text-[28px] font-semibold text-gray-900 flex items-center gap-2 dark:text-white tracking-tight leading-tight">
          <ArrowsRightLeftIcon className="h-7 w-7 text-green-600 dark:text-green-400" />
          Transaksi Stok
        </h1>
        <p className="text-gray-500 mt-1 dark:text-gray-400">Log pergerakan fisik material, nilai valuasi finansial, dan buku besar akuntansi (COA) — terintegrasi dengan Produksi, PO, SO, dan Transfer</p>
      </div>

      {/* Kartu Ringkasan Finansial & Fisik */}
      {summary && (<>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-4 dark:bg-gray-800 dark:border-gray-700">
            <div className="flex items-center gap-2 text-green-600 dark:text-green-400">
              <ArrowDownIcon className="h-5 w-5" />
              <span className="text-sm font-medium">Total Masuk</span>
            </div>
            <div className="mt-1 text-2xl font-bold text-gray-900 dark:text-white">{perSatuan('masuk')}</div>
            {bolehHarga && (<div className="text-sm text-green-700 mt-0.5 dark:text-green-300">{formatRupiah(summary.total_amount_in)}</div>)}
          </div>
          <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-4 dark:bg-gray-800 dark:border-gray-700">
            <div className="flex items-center gap-2 text-red-600 dark:text-red-400">
              <ArrowUpIcon className="h-5 w-5" />
              <span className="text-sm font-medium">Total Keluar</span>
            </div>
            <div className="mt-1 text-2xl font-bold text-gray-900 dark:text-white">{perSatuan('keluar')}</div>
            {bolehHarga && (<div className="text-sm text-red-700 mt-0.5 dark:text-red-300">{formatRupiah(summary.total_amount_out)}</div>)}
          </div>
          <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-4 dark:bg-gray-800 dark:border-gray-700">
            <div className="flex items-center gap-2 text-blue-600 dark:text-blue-400">
              <FunnelIcon className="h-5 w-5" />
              <span className="text-sm font-medium">Mutasi Bersih (Net)</span>
            </div>
            <div className="mt-1 text-2xl font-bold text-gray-900 dark:text-white">{perSatuan('net')}</div>
            {bolehHarga && (<div className={`text-sm mt-0.5 ${summary.net_amount >= 0 ? 'text-blue-700 dark:text-blue-300' : 'text-red-700 dark:text-red-300'} dark:text-blue-300 dark:text-red-300`}>
              {summary.net_amount >= 0 ? '+' : ''}{formatRupiah(summary.net_amount)}
            </div>)}
          </div>
        </div>
        {/* Nilai sengaja kosong pada mutasi yang tidak membawa harga dari
            dokumennya - keputusan Finance 2026-12-02. Tanpa kalimat ini, kolom
            Nilai yang banyak kosong terbaca seperti data hilang. */}
        {bolehHarga && summary.baris_bernilai !== undefined && summary.baris_bernilai < summary.baris_total && (
          <p className="text-xs text-gray-500 dark:text-gray-400">
            Angka rupiah di atas berasal dari {summary.baris_bernilai.toLocaleString('id-ID')} dari{' '}
            {summary.baris_total.toLocaleString('id-ID')} baris. Pemindahan antar gudang dan pemakaian
            produksi memang tidak membawa nilai transaksi, jadi kolom Nilai-nya kosong.
          </p>
        )}
      </>)}

      {/* Panel Kriteria Seleksi (Selection Screen) */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-4 space-y-3 dark:bg-gray-800 dark:border-gray-700">
        <div className="text-xs font-semibold text-gray-400 uppercase tracking-wide">Kriteria Seleksi</div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
          {/* Rentang tanggal + shortcut */}
          <div className="lg:col-span-2">
            <label className="block text-xs text-gray-500 mb-1 dark:text-gray-400">Rentang Tanggal</label>
            <div className="flex items-center gap-2 flex-wrap">
              <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)}
                className="border border-gray-300 rounded-lg px-2 py-1.5 text-sm dark:border-gray-600" />
              <span className="text-gray-400 text-sm">s/d</span>
              <input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)}
                className="border border-gray-300 rounded-lg px-2 py-1.5 text-sm dark:border-gray-600" />
              <button onClick={() => applyDateShortcut('today')} className="px-2 py-1 text-xs bg-gray-100 hover:bg-gray-200 rounded-md text-gray-600 dark:bg-gray-700 dark:text-gray-300 dark:hover:bg-gray-600">Hari Ini</button>
              <button onClick={() => applyDateShortcut('7days')} className="px-2 py-1 text-xs bg-gray-100 hover:bg-gray-200 rounded-md text-gray-600 dark:bg-gray-700 dark:text-gray-300 dark:hover:bg-gray-600">7 Hari</button>
              <button onClick={() => applyDateShortcut('month')} className="px-2 py-1 text-xs bg-gray-100 hover:bg-gray-200 rounded-md text-gray-600 dark:bg-gray-700 dark:text-gray-300 dark:hover:bg-gray-600">Bulan Ini</button>
            </div>
          </div>

          {/* Movement type multi-select */}
          <div className="relative">
            <label className="block text-xs text-gray-500 mb-1 dark:text-gray-400">Kode Gerakan / Tipe</label>
            <button
              onClick={() => setTypeDropdownOpen((v) => !v)}
              className="w-full flex items-center justify-between border border-gray-300 rounded-lg px-3 py-1.5 text-sm bg-white dark:bg-gray-800 dark:border-gray-600"
            >
              <span className="truncate text-left">
                {typeFilters.length === 0 ? 'Semua Tipe' : `${typeFilters.length} tipe dipilih`}
              </span>
              <ChevronDownIcon className="h-4 w-4 text-gray-400 shrink-0" />
            </button>
            {typeDropdownOpen && (
              <div className="absolute z-10 mt-1 w-full bg-white border border-gray-200 rounded-lg shadow-lg max-h-64 overflow-y-auto p-2 dark:bg-gray-800 dark:border-gray-700">
                {Object.entries(typeLabels).map(([k, v]) => (
                  <label key={k} className="flex items-center gap-2 px-2 py-1.5 text-sm hover:bg-gray-50 rounded cursor-pointer dark:hover:bg-gray-700">
                    <input type="checkbox" checked={typeFilters.includes(k)} onChange={() => toggleTypeFilter(k)} />
                    {v}
                  </label>
                ))}
                <button onClick={() => setTypeDropdownOpen(false)} className="w-full mt-1 text-xs text-blue-600 py-1 dark:text-blue-400">Tutup</button>
              </div>
            )}
          </div>

          {/* SAP movement type multi-select (MB51-style, persisted column) */}
          <div className="relative">
            <label className="block text-xs text-gray-500 mb-1 dark:text-gray-400">Kode Gerakan Stok</label>
            <button
              onClick={() => setMovementTypeDropdownOpen((v) => !v)}
              className="w-full flex items-center justify-between border border-gray-300 rounded-lg px-3 py-1.5 text-sm bg-white dark:bg-gray-800 dark:border-gray-600"
            >
              <span className="truncate text-left">
                {movementTypeFilters.length === 0 ? 'Semua Kode' : `${movementTypeFilters.length} kode dipilih`}
              </span>
              <ChevronDownIcon className="h-4 w-4 text-gray-400 shrink-0" />
            </button>
            {movementTypeDropdownOpen && (
              <div className="absolute z-10 mt-1 w-full bg-white border border-gray-200 rounded-lg shadow-lg max-h-64 overflow-y-auto p-2 dark:bg-gray-800 dark:border-gray-700">
                {Object.entries(MOVEMENT_TYPE_LABELS).map(([k, v]) => (
                  <label key={k} className="flex items-center gap-2 px-2 py-1.5 text-sm hover:bg-gray-50 rounded cursor-pointer dark:hover:bg-gray-700">
                    <input type="checkbox" checked={movementTypeFilters.includes(k)} onChange={() => toggleMovementTypeFilter(k)} />
                    {v}
                  </label>
                ))}
                <button onClick={() => setMovementTypeDropdownOpen(false)} className="w-full mt-1 text-xs text-blue-600 py-1 dark:text-blue-400">Tutup</button>
              </div>
            )}
          </div>

          {/* Akun COA */}
          <div>
            <label className="block text-xs text-gray-500 mb-1 dark:text-gray-400">Akun COA</label>
            <select value={accountFilter} onChange={(e) => setAccountFilter(e.target.value)}
              className="w-full border border-gray-300 rounded-lg px-3 py-1.5 text-sm dark:border-gray-600">
              <option value="">Semua Akun</option>
              {accounts.map((a) => (
                <option key={a.id} value={a.code}>{a.code} - {a.name}</option>
              ))}
            </select>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
          <div>
            <label className="block text-xs text-gray-500 mb-1 dark:text-gray-400">Barang / Item</label>
            <input type="text" placeholder="Cari nama/kode barang..." value={itemSearch}
              onChange={(e) => setItemSearch(e.target.value)}
              className="w-full border border-gray-300 rounded-lg px-3 py-1.5 text-sm dark:border-gray-600" />
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1 dark:text-gray-400">Gudang / Lokasi</label>
            <select value={locationFilter} onChange={(e) => setLocationFilter(e.target.value)}
              className="w-full border border-gray-300 rounded-lg px-3 py-1.5 text-sm dark:border-gray-600">
              <option value="">Semua Gudang / Lokasi</option>
              {gudangBertingkat.map((g) => (
                <optgroup key={g.key} label={g.nama}>
                  {g.zone_id ? <option value={`z:${g.zone_id}`}>Seluruh {g.nama}</option> : null}
                  {g.lokasi.map((l) => (
                    <option key={l.id} value={l.id}>{l.location_code}</option>
                  ))}
                </optgroup>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1 dark:text-gray-400">No. Batch</label>
            <input type="text" value={batchFilter} onChange={(e) => setBatchFilter(e.target.value)}
              className="w-full border border-gray-300 rounded-lg px-3 py-1.5 text-sm dark:border-gray-600" />
          </div>
          <div className="flex items-end gap-2 flex-wrap">
            <button onClick={runSearch} className="flex-1 px-4 py-1.5 bg-green-600 hover:bg-green-700 text-white rounded-lg text-sm font-medium">
              Jalankan Pencarian
            </button>
            <button onClick={resetFilters} className="px-3 py-1.5 text-sm bg-gray-100 hover:bg-gray-200 text-gray-600 rounded-lg dark:bg-gray-700 dark:text-gray-300 dark:hover:bg-gray-600">
              Reset
            </button>
          </div>
        </div>
      </div>

      {/* Toolbar tabel */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-3 flex flex-wrap items-center gap-3 dark:bg-gray-800 dark:border-gray-700">
        <div className="relative flex-1 min-w-[200px]">
          <MagnifyingGlassIcon className="h-4 w-4 absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
          <input
            type="text"
            placeholder="Cari di hasil..."
            value={resultSearch}
            onChange={(e) => setResultSearch(e.target.value)}
            className="w-full pl-9 pr-3 py-1.5 border border-gray-300 rounded-lg text-sm dark:border-gray-600"
          />
        </div>
        <div className="relative">
          <button
            onClick={() => setCatalogOpen((v) => !v)}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-white border border-gray-300 rounded-lg text-xs font-medium text-gray-700 hover:bg-gray-50 dark:bg-gray-800 dark:hover:bg-gray-700 dark:text-gray-200 dark:border-gray-600"
          >
            <TableCellsIcon className="h-3.5 w-3.5" /> Tampilan Kolom ({kolomTampil.length}/{katalogTampil.length})
          </button>
          {catalogOpen && (
            <div className="absolute z-20 mt-1 right-0 w-72 bg-white border border-gray-200 rounded-lg shadow-lg p-3 dark:bg-gray-800 dark:border-gray-700">
              <div className="text-xs font-semibold text-gray-400 uppercase tracking-wide mb-2">Field Catalog</div>
              <div className="max-h-72 overflow-y-auto space-y-0.5">
                {kolomTampil.map((key) => {
                  const col = COLUMN_CATALOG.find((c) => c.key === key);
                  if (!col) return null;
                  return (
                    <div key={key} className="flex items-center gap-2 px-1.5 py-1 rounded hover:bg-gray-50 dark:hover:bg-gray-700">
                      <input type="checkbox" checked={true} onChange={() => toggleColumn(key)} className="cursor-pointer" />
                      <span className="flex-1 text-sm text-gray-700 dark:text-gray-200">{col.label}</span>
                      <button onClick={() => moveColumn(key, -1)} className="text-gray-400 hover:text-gray-700 px-1 dark:hover:text-white">↑</button>
                      <button onClick={() => moveColumn(key, 1)} className="text-gray-400 hover:text-gray-700 px-1 dark:hover:text-white">↓</button>
                    </div>
                  );
                })}
                {katalogTampil.filter((c) => !visibleColumns.includes(c.key)).map((col) => (
                  <div key={col.key} className="flex items-center gap-2 px-1.5 py-1 rounded hover:bg-gray-50 opacity-60 dark:hover:bg-gray-700">
                    <input type="checkbox" checked={false} onChange={() => toggleColumn(col.key)} className="cursor-pointer" />
                    <span className="flex-1 text-sm text-gray-500 dark:text-gray-400">{col.label}</span>
                  </div>
                ))}
              </div>
              <div className="flex items-center gap-2 mt-3 pt-2 border-t border-gray-100 dark:border-gray-800 flex-wrap">
                <span className="text-xs text-gray-400">Susunan siap pakai:</span>
                {PRESET.filter((p) => bolehHarga || !p.kolom.some((k) => KOLOM_HARGA.has(k))).map((p) => (
                  <button
                    key={p.nama}
                    onClick={() => setVisibleColumns(p.kolom)}
                    title={p.keterangan}
                    className="rounded border border-gray-200 px-2 py-0.5 text-xs text-gray-600 hover:border-primary-500 hover:text-primary-700 dark:border-gray-600 dark:text-gray-300"
                  >{p.nama}</button>
                ))}
                <button
                  onClick={saveColumnCatalog}
                  disabled={catalogSaving}
                  className="ml-auto px-3 py-1 text-xs bg-green-600 hover:bg-green-700 text-white rounded-md disabled:opacity-50"
                >
                  {catalogSaving ? 'Menyimpan...' : 'Simpan'}
                </button>
              </div>
            </div>
          )}
        </div>
        <button onClick={handleExportExcel} className="flex items-center gap-1.5 px-3 py-1.5 bg-white border border-gray-300 rounded-lg text-xs font-medium text-gray-700 hover:bg-gray-50 dark:bg-gray-800 dark:hover:bg-gray-700 dark:text-gray-200 dark:border-gray-600">
          <ArrowDownTrayIcon className="h-3.5 w-3.5" /> Export Excel
        </button>
        <button onClick={handleExportCSV} className="flex items-center gap-1.5 px-3 py-1.5 bg-white border border-gray-300 rounded-lg text-xs font-medium text-gray-700 hover:bg-gray-50 dark:bg-gray-800 dark:hover:bg-gray-700 dark:text-gray-200 dark:border-gray-600">
          <ArrowDownTrayIcon className="h-3.5 w-3.5" /> Export CSV
        </button>
        <span className="text-xs text-gray-400 ml-auto">{total.toLocaleString('id-ID')} dokumen</span>
      </div>

      {/* Tabel Data Audit (Dense Enterprise View) */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-200 overflow-hidden dark:bg-gray-800 dark:border-gray-700">
        {!hasSearched ? (
          <div className="flex flex-col items-center justify-center py-16 text-center px-6">
            <MagnifyingGlassIcon className="h-10 w-10 text-gray-300 mb-3" />
            <p className="text-sm font-medium text-gray-500 dark:text-gray-400">Atur kriteria seleksi di atas, lalu klik "Jalankan Pencarian"</p>
            <p className="text-xs text-gray-400 mt-1">Data tidak dimuat otomatis - pilih rentang tanggal/filter dulu supaya hasilnya relevan.</p>
          </div>
        ) : loading ? (
          <div className="flex items-center justify-center py-12">
            <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600"></div>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-gray-200 text-sm dark:divide-gray-700">
              <thead className="bg-gray-50 dark:bg-gray-900">
                <tr>
                  {kolomTampil.map((key) => {
                    const col = COLUMN_CATALOG.find((c) => c.key === key);
                    if (!col) return null;
                    const alignClass = col.align === 'right' ? 'text-right' : col.align === 'center' ? 'text-center' : 'text-left';
                    return (
                      <th
                        key={key}
                        onClick={() => handleSort(col)}
                        title={col.hint}
                        className={`px-2 py-2.5 ${alignClass} text-[11px] font-semibold text-gray-500 uppercase ${col.sortKey ? 'cursor-pointer hover:text-gray-800 select-none dark:hover:text-white' : ''} dark:text-gray-400`}
                      >
                        <span className="inline-flex items-center gap-1">
                          {col.label}
                          {col.sortKey && sortBy === col.sortKey && (
                            <span className="text-gray-400">{sortDir === 'asc' ? '▲' : '▼'}</span>
                          )}
                        </span>
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 font-mono text-[13px] dark:divide-gray-800">
                {visibleRows.map((txn) => (
                  <tr key={txn.id} className="hover:bg-gray-50 cursor-pointer dark:hover:bg-gray-700" onClick={() => openDrawer(txn.id)}>
                    {kolomTampil.map((key) => {
                      const col = COLUMN_CATALOG.find((c) => c.key === key);
                      const alignClass = col?.align === 'right' ? 'text-right' : col?.align === 'center' ? 'text-center' : 'text-left';
                      return (
                        <td key={key} className={`px-2 py-2 whitespace-nowrap ${alignClass}`}>
                          {renderCell(txn, key)}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
              {visibleRows.length > 0 && (
                <tfoot className="bg-gray-50 border-t-2 border-gray-200 font-sans text-xs font-semibold text-gray-600 dark:bg-gray-900 dark:text-gray-300 dark:border-gray-700">
                  <tr>
                    {kolomTampil.map((key, idx) => {
                      const col = COLUMN_CATALOG.find((c) => c.key === key);
                      const alignClass = col?.align === 'right' ? 'text-right' : 'text-left';
                      let content: React.ReactNode = null;
                      if (idx === 0) content = 'Subtotal (halaman ini)';
                      else if (key === 'quantity') content = (
                        <span className="inline-flex flex-col items-end gap-0.5" title="Selisih bersih per satuan: masuk dikurangi keluar">
                          {pageSubtotalQty().map(([uom, n]) => (
                            <span key={uom} className="whitespace-nowrap">
                              {n.toLocaleString('id-ID')} <span className="font-normal text-gray-400">{uom}</span>
                            </span>
                          ))}
                        </span>
                      );
                      else if (key === 'total_cost') content = formatRupiah(pageSubtotalNilai());
                      return <td key={key} className={`px-2 py-2 ${alignClass}`}>{content}</td>;
                    })}
                  </tr>
                </tfoot>
              )}
            </table>
            {visibleRows.length === 0 && (
              <div className="text-center py-12 text-gray-400 text-sm">Tidak ada data yang cocok</div>
            )}
          </div>
        )}

        {totalPages > 1 && (
          <div className="flex items-center justify-between px-4 py-3 border-t border-gray-200 dark:border-gray-700">
            <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page === 1} className="px-3 py-1 text-sm border rounded-lg disabled:opacity-50">Sebelumnya</button>
            <span className="text-sm text-gray-600 dark:text-gray-300">Halaman {page} dari {totalPages}</span>
            <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page === totalPages} className="px-3 py-1 text-sm border rounded-lg disabled:opacity-50">Selanjutnya</button>
          </div>
        )}
      </div>

      {/* Slide-over Drawer */}
      {drawerTxnId !== null && (
        <div className="fixed inset-0 z-50 overflow-hidden">
          <div className="absolute inset-0 bg-black/30" onClick={closeDrawer} />
          <div className="absolute right-0 top-0 h-full w-full max-w-xl bg-white shadow-2xl flex flex-col dark:bg-gray-800 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between px-5 py-4 border-b border-gray-200 dark:border-gray-700">
              <div>
                <h2 className="text-lg font-semibold text-gray-900 dark:text-white">Detail Transaksi</h2>
                <p className="text-xs text-gray-400 font-mono">{drawerData?.transaction_number || '...'}</p>
              </div>
              <button onClick={closeDrawer} className="p-1.5 hover:bg-gray-100 rounded-lg dark:hover:bg-gray-700">
                <XMarkIcon className="h-5 w-5 text-gray-500 dark:text-gray-400" />
              </button>
            </div>

            <div className="flex border-b border-gray-200 dark:border-gray-700">
              {[
                { key: 'fisik', label: 'Fisik Material', icon: CubeIcon },
                { key: 'jurnal', label: 'Jurnal Akuntansi', icon: BanknotesIcon },
                // Document Flow menjawab "dokumen apa yang menyebabkan mutasi ini".
                // Jejak Barang menjawab kebalikannya - sesudah ini barangnya ke mana -
                // yang justru ditanyakan gudang dan Finance (2026-12-02).
                { key: 'jejak', label: 'Jejak Barang', icon: ArrowsRightLeftIcon },
                { key: 'flow', label: 'Document Flow', icon: DocumentTextIcon },
              ].map((tab) => (
                <button
                  key={tab.key}
                  onClick={() => setDrawerTab(tab.key as any)}
                  className={`flex-1 flex items-center justify-center gap-1.5 py-3 text-sm font-medium border-b-2 ${
                    drawerTab === tab.key ? 'border-green-600 text-green-700 dark:text-green-300' : 'border-transparent text-gray-500 hover:text-gray-700 dark:text-gray-400 dark:hover:text-white'
                  } dark:text-gray-400 dark:text-green-300`}
                >
                  <tab.icon className="h-4 w-4" /> {tab.label}
                </button>
              ))}
            </div>

            <div className="flex-1 overflow-y-auto p-5">
              {drawerLoading || !drawerData ? (
                <div className="flex items-center justify-center py-16">
                  <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-green-600"></div>
                </div>
              ) : (
                <>
                  {drawerTab === 'fisik' && (
                    <div className="space-y-1">
                      <DrawerRow label="Kode Gerakan" value={`${drawerData.movement_type_code} - ${drawerData.movement_type_label}`} />
                      <DrawerRow label="Tipe" value={typeLabels[drawerData.transaction_type] || drawerData.transaction_type} />
                      <DrawerRow label="Arah" value={drawerData.direction === 'in' ? 'Masuk (IN)' : 'Keluar (OUT)'} />
                      <DrawerRow label="Barang" value={`${drawerData.item_code} - ${drawerData.item_name}`} />
                      <DrawerRow label="Kuantitas" value={`${Number(drawerData.quantity).toLocaleString('id-ID')} ${drawerData.uom || ''}`} />
                      <DrawerRow
                        label={`Saldo di ${drawerData.running_balance_location || 'gudang baris ini'}`}
                        value={drawerData.running_balance !== null && drawerData.running_balance !== undefined ? Number(drawerData.running_balance).toLocaleString('id-ID') : '-'}
                        catatan={['transfer', 'transfer_in', 'transfer_out'].includes(drawerData.transaction_type)
                          ? 'Pemindahan antar gudang: gudang asal berkurang, gudang tujuan bertambah - masing-masing di kartunya sendiri.'
                          : undefined}
                      />
                      <DrawerRow label="Dari Lokasi" value={drawerData.from_location} />
                      <DrawerRow label="Ke Lokasi" value={drawerData.to_location} />
                      <DrawerRow label="No. Batch" value={drawerData.batch_number} />
                      <DrawerRow label="No. Lot" value={drawerData.lot_number} />
                      <DrawerRow label="Status" value={drawerData.status} />
                      <DrawerRow label="Tanggal" value={drawerData.transaction_date ? new Date(drawerData.transaction_date).toLocaleString('id-ID') : '-'} />
                      <DrawerRow label="Dibuat Oleh" value={drawerData.created_by} />
                      {drawerData.notes && <DrawerRow label="Catatan" value={drawerData.notes} />}
                    </div>
                  )}

                  {drawerTab === 'jejak' && (
                    <div className="space-y-3">
                      {!drawerData.jejak ? (
                        <p className="text-sm text-gray-400">Jejak barang tidak tersedia untuk baris ini.</p>
                      ) : (
                        <>
                          <DrawerRow label="Batch" value={drawerData.jejak.batch} />
                          <DrawerRow label="Mendarat di" value={drawerData.jejak.gudang} />
                          <DrawerRow label="Jumlah mutasi ini" value={`${Number(drawerData.jejak.jumlah_masuk).toLocaleString('id-ID')} ${drawerData.uom || ''}`} />
                          {drawerData.jejak.terpakai !== undefined && (
                            <DrawerRow label="Keluar lagi sesudah ini" value={`${Number(drawerData.jejak.terpakai).toLocaleString('id-ID')} ${drawerData.uom || ''}`} />
                          )}
                          {drawerData.jejak.sisa !== null && drawerData.jejak.sisa !== undefined && (
                            <DrawerRow
                              label="Sisa batch ini di gudang itu"
                              value={`${Number(drawerData.jejak.sisa).toLocaleString('id-ID')} ${drawerData.uom || ''}`}
                              catatan={Number(drawerData.jejak.sisa) > 0 ? 'Belum habis - masih bisa dipakai atau dipindah lagi.' : undefined}
                            />
                          )}
                          {drawerData.jejak.catatan && (
                            <p className="rounded bg-gray-50 p-2 text-xs text-gray-500 dark:bg-gray-900 dark:text-gray-400">{drawerData.jejak.catatan}</p>
                          )}
                          {drawerData.jejak.sesudahnya?.length > 0 && (
                            <div className="pt-2">
                              <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-gray-400">
                                Dipakai / dipindah sesudah ini ({drawerData.jejak.sesudahnya.length})
                              </div>
                              <ul className="divide-y divide-gray-100 dark:divide-gray-800">
                                {drawerData.jejak.sesudahnya.map((j: any) => (
                                  <li key={j.id} className="flex items-start justify-between gap-3 py-2 text-sm">
                                    <div className="min-w-0">
                                      <div className="font-medium text-gray-900 dark:text-white">
                                        {j.arah === 'keluar' ? '−' : '+'}{Number(j.jumlah).toLocaleString('id-ID')} {j.uom || ''}
                                        <span className="ml-2 font-normal text-gray-500 dark:text-gray-400">
                                          {REFERENCE_TYPE_LABELS[j.jenis_dokumen] || j.jenis_dokumen || j.jenis}
                                        </span>
                                      </div>
                                      <div className="truncate text-xs text-gray-400">
                                        {j.dokumen || j.nomor}{j.catatan ? ` · ${j.catatan}` : ''}
                                      </div>
                                    </div>
                                    <span className="shrink-0 text-xs text-gray-400">
                                      {j.tanggal ? new Date(j.tanggal).toLocaleDateString('id-ID', { day: '2-digit', month: 'short' }) : '-'}
                                    </span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  )}

                  {drawerTab === 'jurnal' && (
                    <div className="space-y-4">
                      <div className="bg-gray-50 rounded-lg p-3 space-y-1 dark:bg-gray-900">
                        <DrawerRow label="Unit Cost" value={formatRupiah(drawerData.unit_cost)} />
                        <DrawerRow label="Total Nilai" value={formatRupiah(drawerData.total_cost)} />
                      </div>
                      {drawerData.accounting_entry_number ? (
                        <div>
                          <div className="flex items-center gap-2 mb-2">
                            <span className="px-2 py-0.5 rounded text-xs font-medium bg-green-50 text-green-700 dark:bg-green-900/20 dark:text-green-300">Jurnal Aktual</span>
                            <span className="font-mono text-sm text-gray-700 dark:text-gray-200">{drawerData.accounting_entry_number}</span>
                          </div>
                          <p className="text-xs text-gray-400">
                            Nomor jurnal ini sudah benar-benar diposting saat transaksi ini terjadi — lihat rincian
                            baris debit/kredit di modul Accounting &gt; Journal Entry.
                          </p>
                        </div>
                      ) : (
                        <div>
                          <div className="mb-2">
                            <span className="text-xs text-gray-400 uppercase tracking-wide">Akun COA (hasil resolve)</span>
                            {drawerData.resolved_account?.code ? (
                              <div className="flex items-center gap-2 mt-1">
                                <span className="text-sm text-gray-900 dark:text-white">{drawerData.resolved_account.code} - {drawerData.resolved_account.name}</span>
                                <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-gray-100 text-gray-500 dark:bg-gray-700 dark:text-gray-400">
                                  {ACCOUNT_SOURCE_LABEL[drawerData.resolved_account.source] || drawerData.resolved_account.source}
                                </span>
                              </div>
                            ) : (
                              <div className="text-amber-600 text-sm mt-1 dark:text-amber-400">Belum diselesaikan</div>
                            )}
                          </div>
                          <p className="text-xs text-gray-400">
                            Belum ada nomor jurnal aktual untuk transaksi ini — akun di atas hasil resolve otomatis
                            (item → kategori → global), bukan link ke jurnal yang sudah diposting. Lihat Settings &gt;
                            Preferensi Akun &gt; Default Akhir (Global) untuk konfigurasinya.
                          </p>
                        </div>
                      )}
                    </div>
                  )}

                  {drawerTab === 'flow' && (
                    <div className="space-y-3">
                      {drawerData.document_flow ? (
                        <>
                          <DrawerRow label="Tipe Dokumen Sumber" value={drawerData.document_flow.reference_type ? (REFERENCE_TYPE_LABELS[drawerData.document_flow.reference_type] || drawerData.document_flow.reference_type) : null} />
                          <DrawerRow label="No. Dokumen" value={drawerData.document_flow.reference_number} />
                          {drawerData.document_flow.resolved ? (
                            <DrawerRow label="Status Dokumen" value={`${drawerData.document_flow.label}${drawerData.document_flow.status ? ` (${drawerData.document_flow.status})` : ''}`} />
                          ) : (
                            <p className="text-xs text-gray-400 mt-2">
                              Dokumen sumber tercatat tapi belum bisa ditautkan otomatis ke halaman detailnya dari sini.
                            </p>
                          )}
                          <div className="pt-3 border-t border-gray-100 dark:border-gray-800">
                            <div className="flex items-center gap-2 text-sm">
                              <span className="px-2 py-1 rounded bg-gray-100 text-gray-700 font-mono text-xs dark:bg-gray-700 dark:text-gray-200">
                                {drawerData.document_flow.reference_number || drawerData.document_flow.reference_type || 'Dokumen Sumber'}
                              </span>
                              <span className="text-gray-300">→</span>
                              <span className="px-2 py-1 rounded bg-green-50 text-green-700 font-mono text-xs dark:bg-green-900/20 dark:text-green-300">
                                {drawerData.transaction_number}
                              </span>
                              {drawerData.accounting_entry_number && (
                                <>
                                  <span className="text-gray-300">→</span>
                                  <span className="px-2 py-1 rounded bg-blue-50 text-blue-700 font-mono text-xs dark:bg-blue-900/20 dark:text-blue-300">
                                    {drawerData.accounting_entry_number}
                                  </span>
                                </>
                              )}
                            </div>
                          </div>
                        </>
                      ) : (
                        <p className="text-sm text-gray-400">Tidak ada alur dokumen untuk transaksi ini.</p>
                      )}
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

const DrawerRow: React.FC<{ label: string; value: any; catatan?: string }> = ({ label, value, catatan }) => (
  <div className="py-2 border-b border-gray-100 last:border-0 text-sm dark:border-gray-800">
    <div className="flex justify-between">
      <span className="text-gray-500 dark:text-gray-400">{label}</span>
      <span className="font-medium text-gray-900 text-right dark:text-white">{value || '-'}</span>
    </div>
    {catatan && <p className="mt-1 text-[11px] text-gray-400 dark:text-gray-500">{catatan}</p>}
  </div>
);

export default TransactionsPage;
