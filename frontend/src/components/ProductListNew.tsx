import React, { useState, useEffect } from 'react';
import { useItemsChanged } from '../utils/itemsChanged';
import { useLanguage } from '../contexts/LanguageContext';
import { Link } from 'react-router-dom';
import { confirmDialog, showError, showSuccess } from './ui';
import axiosInstance from '../utils/axiosConfig';
import {
  ArrowDownTrayIcon,
  ArrowUpTrayIcon,
  ClockIcon as History,
  EyeIcon as Eye,
  FunnelIcon,
  ListBulletIcon as List,
  MagnifyingGlassIcon as Search,
  PencilIcon as Edit,
  PlusIcon as Plus,
  Square3Stack3DIcon as Grid,
  TrashIcon as Trash2
} from '@heroicons/react/24/outline';
import NumberInput from './ui/NumberInput'
import { useUrlFilter, useUrlPage } from '../hooks/useUrlState'
import { getApiURL } from '../utils/apiConfig'
interface ProductNew {
  id: number;
  kode_produk: string;
  nama_produk: string;
  gramasi?: string | number;  // Changed to string | number for MANUAL values
  cd?: string | number;
  md?: string | number;
  sheet_per_pack?: string | number;
  pack_per_karton?: string | number;
  berat_kering?: string | number;
  ratio?: string | number;
  ingredient?: string | number;
  ukuran_batch_vol?: string | number;
  ukuran_batch_ctn?: string | number;
  spunlace?: string;
  rayon?: string | number;
  polyester?: string | number;
  es?: string | number;
  slitting_cm?: string | number;
  lebar_mr_net_cm?: string | number;
  lebar_mr_gross_cm?: string | number;
  keterangan_slitting?: string;
  no_mesin_epd?: string;
  speed_epd_pack_menit?: string | number;
  meter_kain?: string | number;
  kg_kain?: string | number;
  kebutuhan_rayon_kg?: string | number;
  kebutuhan_polyester_kg?: string | number;
  kebutuhan_es_kg?: string | number;
  process_produksi?: string;
  kode_jumbo_roll?: string;
  nama_jumbo_roll?: string;
  kode_main_roll?: string;
  nama_main_roll?: string;
  kapasitas_mixing_kg?: string | number;
  actual_mixing_kg?: string | number;
  dosing_kg?: string | number;
  is_active: boolean;
  version: number;
  notes?: string;
  created_at: string;
  updated_at: string;
}

interface ProductListNewProps {
  onEdit: (product: ProductNew) => void;
  onView: (product: ProductNew) => void;
  onAdd: () => void;
  onViewVersions?: (product: ProductNew) => void;
}

const ProductListNew: React.FC<ProductListNewProps> = ({ onEdit, onView, onAdd, onViewVersions }) => {
  const { t } = useLanguage();

  const [products, setProducts] = useState<ProductNew[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchTerm, setSearchTerm] = useUrlFilter<string>('cari', '')
  const [currentPage, setCurrentPage] = useUrlPage()
  const [totalPages, setTotalPages] = useState(1);
  const [totalProducts, setTotalProducts] = useState(0);
  const [showFilters, setShowFilters] = useState(false);
  const [viewMode, setViewMode] = useState<'compact' | 'detailed'>('compact');
  const [filters, setFilters] = useState({
    spunlace: '',
    process: '',
    gsm_min: '',
    gsm_max: '',
    is_active: 'all'
  });

  const fetchProducts = async () => {
    try {
      setLoading(true);
      const params = new URLSearchParams({
        page: currentPage.toString(),
        per_page: '20',
        search: searchTerm,
        ...filters
      });

      const response = await fetch(getApiURL(`/api/products-excel?${params}`));
      const data = await response.json();

      if (response.ok) {
        setProducts(data.products);
        setTotalPages(data.pagination.pages);
        setTotalProducts(data.pagination.total);
      } else {
        console.error('Error fetching products:', data.error);
      }
    } catch (error) {
      console.error('Error:', error);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchProducts();
  }, [currentPage, searchTerm, filters]);

  // Items added while this screen is open show up right away.
  useItemsChanged(() => fetchProducts());

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    setCurrentPage(1);
    fetchProducts();
  };

  const handleFilterChange = (key: string, value: string) => {
    setFilters(prev => ({ ...prev, [key]: value }));
    setCurrentPage(1);
  };

  const handleDelete = async (product: ProductNew) => {
    if (!(await confirmDialog(`Apakah Anda yakin ingin menghapus produk ${product.nama_produk}?`))) {
      return;
    }

    try {
      const response = await fetch(getApiURL(`/api/products-excel/${product.kode_produk}`), {
        method: 'DELETE'
      });

      if (response.ok) {
        fetchProducts();
      } else {
        const error = await response.json();
        showError('Gagal menghapus produk: ' + error.error);
      }
    } catch (error) {
      console.error('Error:', error);
      showError('Terjadi kesalahan saat menghapus produk');
    }
  };

  const handleExport = async () => {
    try {
      const response = await fetch(getApiURL('/api/products-new/export'));
      if (response.ok) {
        const blob = await response.blob();
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `products_${new Date().toISOString().split('T')[0]}.xlsx`;
        document.body.appendChild(a);
        a.click();
        window.URL.revokeObjectURL(url);
        document.body.removeChild(a);
      }
    } catch (error) {
      console.error('Error exporting:', error);
    }
  };

  const formatNumber = (num: string | number | undefined) => {
    if (num === undefined || num === null || num === '') return '-';
    if (num === 'MANUAL') return 'MANUAL';
    // Try to parse as number
    const parsed = typeof num === 'string' ? parseFloat(num) : num;
    return isNaN(parsed) ? num : parsed.toLocaleString('id-ID');
  };

  const formatFloat = (num: string | number | undefined, decimals: number = 2) => {
    if (num === undefined || num === null || num === '') return '-';
    if (num === 'MANUAL') return 'MANUAL';
    // Try to parse as number
    const parsed = typeof num === 'string' ? parseFloat(num) : num;
    return isNaN(parsed) ? num : parsed.toLocaleString('id-ID', { minimumFractionDigits: decimals });
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap justify-between items-center gap-3">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Master Produk</h1>
          <p className="text-gray-600 dark:text-gray-300">Manajemen data produk - {totalProducts} produk</p>
        </div>
        <div className="flex space-x-3 flex-wrap">
          <button
            onClick={async () => {
              try {
                const dry = await axiosInstance.post('/api/products-new/auto-link-process', { dry_run: true });
                if (!dry.data.fg_matched) { showSuccess('Tidak ada FG baru yang bisa ditautkan otomatis.'); return; }
                const sample = dry.data.matches.slice(0, 5).map((m: any) => m.fg).join('\n');
                if (!(await confirmDialog(`${dry.data.fg_matched} FG akan ditautkan ke Ingredient/WIP/WASTE berdasarkan kemiripan nama.\nContoh:\n${sample}\nLanjutkan?`))) return;
                const done = await axiosInstance.post('/api/products-new/auto-link-process', { dry_run: false });
                showSuccess(`${done.data.fg_updated} FG ditautkan`);
              } catch (e: any) {
                showError(e?.response?.data?.error || 'Gagal menautkan otomatis');
              }
            }}
            className="px-4 py-2 bg-purple-600 text-white rounded-md hover:bg-purple-700 flex items-center space-x-2"
            title="Isi otomatis paket Ingredient, WIP, WASTE tiap FG dari kemiripan nama"
          >
            <span>Tautkan paket dari nama</span>
          </button>
          <button
            onClick={handleExport}
            className="px-4 py-2 bg-green-600 text-white rounded-md hover:bg-green-700 flex items-center space-x-2"
          >
            <ArrowDownTrayIcon className="w-4 h-4" />
            <span>{t('common.export')}</span>
          </button>
          <Link to="/app/imports?kind=item" className="px-4 py-2 bg-blue-600 text-white rounded-md hover:bg-blue-700 flex items-center space-x-2" title="Buka Pusat Impor & Ekspor Data">
            <ArrowUpTrayIcon className="w-4 h-4" />
            <span>{t('common.import')}</span>
          </Link>
          <button
            onClick={onAdd}
            className="px-4 py-2 bg-blue-600 text-white rounded-md hover:bg-blue-700 flex items-center space-x-2"
          >
            <Plus className="w-4 h-4" />
            <span>Tambah Produk</span>
          </button>
          <div className="flex bg-gray-100 dark:bg-gray-800 rounded-md p-1">
            <button
              onClick={() => setViewMode('compact')}
              className={`px-3 py-1 rounded text-sm flex items-center space-x-1 ${
                viewMode === 'compact' 
                  ? 'bg-white text-gray-900 shadow-sm dark:bg-gray-800 dark:text-white' 
                  : 'text-gray-600 hover:text-gray-900 dark:text-gray-300 dark:hover:text-white'
              }`}
              title="View Ringkas"
            >
              <List className="w-4 h-4" />
              <span>Ringkas</span>
            </button>
            <button
              onClick={() => setViewMode('detailed')}
              className={`px-3 py-1 rounded text-sm flex items-center space-x-1 ${
                viewMode === 'detailed' 
                  ? 'bg-white text-gray-900 shadow-sm dark:bg-gray-800 dark:text-white' 
                  : 'text-gray-600 hover:text-gray-900 dark:text-gray-300 dark:hover:text-white'
              }`}
              title="View Lengkap (Excel)"
            >
              <Grid className="w-4 h-4" />
              <span>Lengkap</span>
            </button>
          </div>
        </div>
      </div>

      {/* Search and Filters */}
      <div className="fn-card p-4">
        <form onSubmit={handleSearch} className="space-y-4">
          <div className="flex space-x-4">
            <div className="flex-1">
              <div className="relative">
                <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 text-gray-400 w-4 h-4" />
                <input
                  type="text"
                  placeholder="Cari kode produk, nama produk, spunlace, atau process..."
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  className="w-full pl-10 pr-4 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>
            </div>
            <button
              type="button"
              onClick={() => setShowFilters(!showFilters)}
              className="px-4 py-2 border border-gray-300 dark:border-gray-600 rounded-md hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900 flex items-center space-x-2"
            >
              <FunnelIcon className="w-4 h-4" />
              <span>{t('common.filter')}</span>
            </button>
          </div>

          {showFilters && (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-4 pt-4 border-t">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">Spunlace</label>
                <select
                  value={filters.spunlace}
                  onChange={(e) => handleFilterChange('spunlace', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  <option value="">Semua</option>
                  <option value="FN 40-25 D">FN 40-25 D</option>
                  <option value="FN 45-76 H">FN 45-76 H</option>
                  <option value="SFBR 50-60">SFBR 50-60</option>
                  <option value="FN 70-6H">FN 70-6H</option>
                </select>
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">Proses</label>
                <select
                  value={filters.process}
                  onChange={(e) => handleFilterChange('process', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  <option value="">Semua</option>
                  <option value="SPUNLACE-SLITTING-EPD-PACKING">SPUNLACE-SLITTING-EPD-PACKING</option>
                  <option value="SPUNLACE-SLITTING-CUTTING-PACKING">SPUNLACE-SLITTING-CUTTING-PACKING</option>
                  <option value="SPUNLACE-CUTTING-PACKING">SPUNLACE-CUTTING-PACKING</option>
                </select>
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">GSM Min</label>
                <NumberInput
                  value={filters.gsm_min}
                  onChange={(e) => handleFilterChange('gsm_min', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Min GSM"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">GSM Max</label>
                <NumberInput
                  value={filters.gsm_max}
                  onChange={(e) => handleFilterChange('gsm_max', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Max GSM"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">{t('common.status')}</label>
                <select
                  value={filters.is_active}
                  onChange={(e) => handleFilterChange('is_active', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  <option value="all">Semua</option>
                  <option value="true">Aktif</option>
                  <option value="false">Tidak Aktif</option>
                </select>
              </div>
            </div>
          )}
        </form>
      </div>

      {/* Products Table */}
      <div className="fn-card overflow-hidden">
        {loading ? (
          <div className="p-8 text-center">
            <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-blue-600 mx-auto"></div>
            <p className="mt-4 text-gray-600 dark:text-gray-300">Memuat data produk...</p>
          </div>
        ) : products.length === 0 ? (
          <div className="p-8 text-center">
            <p className="text-gray-600 dark:text-gray-300">Tidak ada data produk yang ditemukan</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
              <thead className="bg-gray-50 dark:bg-gray-900">
                {viewMode === 'compact' ? (
                  <tr>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Kode
                    </th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Nama Produk
                    </th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Spesifikasi
                    </th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Kemasan
                    </th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Bahan
                    </th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Proses
                    </th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Status
                    </th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Aksi
                    </th>
                  </tr>
                ) : (
                  <tr>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Nama Produk
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      GSM
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      CD (cm)
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      MD (cm)
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Sheet/Pack
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Pack/Karton
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Berat Kering (kg)
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Batch Vol
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Batch Ctn
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Lebar Net
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Lebar Gross
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Ket Slitting
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      No Mesin
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Meter Kain
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      KG Kain
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Rayon KG
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Polyester KG
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      ES KG
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Kode Jumbo
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Nama Jumbo
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Kode Main
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                      Nama Main
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">{t('common.status')}</th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    </th>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    </th>
                  </tr>
                )}
              </thead>
              <tbody className="divide-y divide-gray-200/70 dark:divide-gray-700/70">
                {products.map((product) => (
                  <tr key={product.id} className="hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900">
                    {viewMode === 'compact' ? (
                      <>
                        <td className="px-4 py-3 whitespace-nowrap text-sm font-medium text-gray-900 dark:text-white">
                          {product.kode_produk}
                        </td>
                        <td className="px-4 py-3 text-sm text-gray-900 dark:text-white">
                          <div className="font-medium">{product.nama_produk}</div>
                          <div className="text-xs text-gray-500 dark:text-gray-400 mt-1">{product.spunlace || '-'}</div>
                        </td>
                        <td className="px-4 py-3 text-sm text-gray-600 dark:text-gray-300">
                          <div className="text-xs space-y-0.5">
                            <div><span className="font-medium">GSM:</span> {formatNumber(product.gramasi)}</div>
                            <div><span className="font-medium">CD:</span> {formatFloat(product.cd, 1)} cm · <span className="font-medium">MD:</span> {formatFloat(product.md, 1)} cm</div>
                            <div><span className="font-medium">Berat:</span> {formatFloat(product.berat_kering)} kg</div>
                          </div>
                        </td>
                        <td className="px-4 py-3 text-sm text-gray-600 dark:text-gray-300">
                          <div className="text-xs space-y-0.5">
                            <div>{formatNumber(product.sheet_per_pack)} sheet/pack</div>
                            <div>{formatNumber(product.pack_per_karton)} pack/karton</div>
                            <div className="text-gray-500 dark:text-gray-400">Total: {formatNumber(Number(product.sheet_per_pack || 0) * Number(product.pack_per_karton || 0))}</div>
                          </div>
                        </td>
                        <td className="px-4 py-3 text-sm text-gray-600 dark:text-gray-300">
                          <div className="text-xs space-y-0.5">
                            <div><span className="font-medium">Rayon:</span> {formatNumber(product.rayon)}</div>
                            <div><span className="font-medium">Poly:</span> {formatNumber(product.polyester)}</div>
                            {product.es && product.es !== '0' && <div><span className="font-medium">ES:</span> {product.es}</div>}
                          </div>
                        </td>
                        <td className="px-4 py-3 text-sm text-gray-600 dark:text-gray-300">
                          <div className="text-xs space-y-0.5">
                            <div className="truncate max-w-[150px]" title={product.process_produksi}>
                              {product.process_produksi || '-'}
                            </div>
                            <div className="text-gray-500 dark:text-gray-400">Mesin: {product.no_mesin_epd || '-'}</div>
                          </div>
                        </td>
                        <td className="px-4 py-3 whitespace-nowrap">
                          <span className={`px-2 py-1 inline-flex text-xs leading-4 font-semibold rounded-full ${
                            product.is_active 
                              ? 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300' 
                              : 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-300'
                          }`}>
                            {product.is_active ? 'Aktif' : 'Nonaktif'}
                          </span>
                          <div className="text-xs text-gray-500 dark:text-gray-400 mt-1">v{product.version}</div>
                        </td>
                        <td className="px-4 py-3 whitespace-nowrap text-sm font-medium">
                          <div className="flex space-x-1 flex-wrap">
                            <button
                              onClick={() => onView(product)}
                              className="p-1 text-blue-600 hover:text-blue-900 hover:bg-blue-50 rounded dark:text-blue-400"
                              title="Lihat Detail"
                            >
                              <Eye className="w-4 h-4" />
                            </button>
                            <button
                              onClick={() => onEdit(product)}
                              className="p-1 text-indigo-600 hover:text-indigo-900 hover:bg-indigo-50 rounded dark:text-indigo-400"
                              title={t('common.edit')}
                            >
                              <Edit className="w-4 h-4" />
                            </button>
                            {onViewVersions && (
                              <button
                                onClick={() => onViewVersions(product)}
                                className="p-1 text-purple-600 hover:text-purple-900 hover:bg-purple-50 rounded dark:text-purple-400"
                                title="Lihat Versi"
                              >
                                <History className="w-4 h-4" />
                              </button>
                            )}
                            <button
                              onClick={() => handleDelete(product)}
                              className="p-1 text-red-600 hover:text-red-900 hover:bg-red-50 rounded dark:text-red-400"
                              title="Hapus"
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          </div>
                        </td>
                      </>
                    ) : (
                      <>
                        <td className="px-4 py-2 whitespace-nowrap text-sm font-medium text-gray-900 dark:text-white">
                          {product.kode_produk}
                        </td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">
                          <div className="max-w-xs truncate" title={product.nama_produk}>
                            {product.nama_produk}
                          </div>
                        </td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatNumber(product.gramasi)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatFloat(product.cd, 1)} cm</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatFloat(product.md, 1)} cm</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatNumber(product.sheet_per_pack)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatNumber(product.pack_per_karton)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatFloat(product.berat_kering)} kg</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatFloat(product.ratio)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatFloat(product.ingredient)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatFloat(product.ukuran_batch_vol)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatFloat(product.ukuran_batch_ctn)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{product.spunlace || '-'}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatNumber(product.rayon)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatNumber(product.polyester)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{product.es || '-'}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatNumber(product.slitting_cm)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatNumber(product.lebar_mr_net_cm)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatNumber(product.lebar_mr_gross_cm)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{product.keterangan_slitting || '-'}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{product.no_mesin_epd || '-'}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatNumber(product.speed_epd_pack_menit)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatFloat(product.meter_kain)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatFloat(product.kg_kain)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatFloat(product.kebutuhan_rayon_kg)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatFloat(product.kebutuhan_polyester_kg)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatFloat(product.kebutuhan_es_kg)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{product.process_produksi || '-'}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{product.kode_jumbo_roll || '-'}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{product.nama_jumbo_roll || '-'}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{product.kode_main_roll || '-'}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{product.nama_main_roll || '-'}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatFloat(product.kapasitas_mixing_kg)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatFloat(product.actual_mixing_kg)}</td>
                        <td className="px-4 py-2 text-sm text-gray-900 dark:text-white">{formatFloat(product.dosing_kg)}</td>
                        <td className="px-4 py-2 whitespace-nowrap">
                          <span className={`px-2 inline-flex text-xs leading-5 font-semibold rounded-full ${
                            product.is_active 
                              ? 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300' 
                              : 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-300'
                          }`}>
                            {product.is_active ? 'Aktif' : 'Tidak Aktif'}
                          </span>
                        </td>
                        <td className="px-4 py-2 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                          v{product.version}
                        </td>
                        <td className="px-4 py-2 whitespace-nowrap text-sm font-medium">
                          <div className="flex space-x-1 flex-wrap">
                            <button
                              onClick={() => onView(product)}
                              className="text-blue-600 hover:text-blue-900 dark:text-blue-400"
                              title="Lihat Detail"
                            >
                              <Eye className="w-3 h-3" />
                            </button>
                            <button
                              onClick={() => onEdit(product)}
                              className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                              title={t('common.edit')}
                            >
                              <Edit className="w-3 h-3" />
                            </button>
                            {onViewVersions && (
                              <button
                                onClick={() => onViewVersions(product)}
                                className="text-purple-600 hover:text-purple-900 dark:text-purple-400"
                                title="Lihat Versi"
                              >
                                <History className="w-3 h-3" />
                              </button>
                            )}
                            <button
                              onClick={() => handleDelete(product)}
                              className="text-red-600 hover:text-red-900 dark:text-red-400"
                              title="Hapus"
                            >
                              <Trash2 className="w-3 h-3" />
                            </button>
                          </div>
                        </td>
                      </>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        {!loading && products.length > 0 && (
          <div className="flex items-center justify-between border-t border-gray-200/70 px-4 py-3 dark:border-gray-700/70 sm:px-6">
            <div className="flex-1 flex justify-between sm:hidden">
              <button
                onClick={() => setCurrentPage(prev => Math.max(prev - 1, 1))}
                disabled={currentPage === 1}
                className="relative inline-flex items-center px-4 py-2 border border-gray-300 dark:border-gray-600 text-sm font-medium rounded-md text-gray-700 dark:text-gray-200 bg-white dark:bg-gray-800 hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900"
              >
              </button>
              <button
                onClick={() => setCurrentPage(prev => Math.min(prev + 1, totalPages))}
                disabled={currentPage === totalPages}
                className="ml-3 relative inline-flex items-center px-4 py-2 border border-gray-300 dark:border-gray-600 text-sm font-medium rounded-md text-gray-700 dark:text-gray-200 bg-white dark:bg-gray-800 hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900"
              >
              </button>
            </div>
            <div className="hidden sm:flex-1 sm:flex sm:items-center sm:justify-between">
              <div>
                <p className="text-sm text-gray-700 dark:text-gray-200">
                  Menampilkan <span className="font-medium">{(currentPage - 1) * 20 + 1}</span> hingga{' '}
                  <span className="font-medium">{Math.min(currentPage * 20, totalProducts)}</span> dari{' '}
                  <span className="font-medium">{totalProducts}</span> hasil
                </p>
              </div>
              <div>
                <nav className="relative z-0 inline-flex rounded-md shadow-sm -space-x-px" aria-label="Pagination">
                  <button
                    onClick={() => setCurrentPage(prev => Math.max(prev - 1, 1))}
                    disabled={currentPage === 1}
                    className="relative inline-flex items-center px-2 py-2 rounded-l-md border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 text-sm font-medium text-gray-500 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900"
                  >
                  </button>
                  {[...Array(Math.min(5, totalPages))].map((_, i) => {
                    const page = i + 1;
                    return (
                      <button
                        key={page}
                        onClick={() => setCurrentPage(page)}
                        className={`relative inline-flex items-center px-4 py-2 border text-sm font-medium ${
                          currentPage === page
                            ? 'z-10 bg-blue-50 border-blue-500 text-blue-600 dark:bg-blue-900/20 dark:text-blue-400'
                            : 'bg-white border-gray-300 text-gray-500 hover:bg-gray-50 dark:bg-gray-800 dark:hover:bg-gray-700 dark:text-gray-400 dark:border-gray-600'
                        }`}
                      >
                        {page}
                      </button>
                    );
                  })}
                  <button
                    onClick={() => setCurrentPage(prev => Math.min(prev + 1, totalPages))}
                    disabled={currentPage === totalPages}
                    className="relative inline-flex items-center px-2 py-2 rounded-r-md border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 text-sm font-medium text-gray-500 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900"
                  >
                  </button>
                </nav>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export default ProductListNew;
