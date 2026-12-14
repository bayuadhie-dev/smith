import React, { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { PageHeader } from '../../components/ui/PageKit'
import { useLanguage } from '../../contexts/LanguageContext';
import { showError } from '../../components/ui';
import { useUrlFilter, useUrlState, useUrlPage } from '../../hooks/useUrlState';
import { getApiURL } from '../../utils/apiConfig'
import {
  ArrowDownTrayIcon,
  ArrowUpTrayIcon,
  ArrowsUpDownIcon as ArrowUpDown,
  CalendarIcon as Calendar,
  CubeIcon,
  DocumentTextIcon,
  EyeIcon as Eye,
  FunnelIcon,
  MagnifyingGlassIcon as Search,
  MapPinIcon,
  PencilIcon as Edit,
  PlusIcon as Plus,
  TagIcon
} from '@heroicons/react/24/outline';
import { useBolehLihatHarga } from '../../hooks/useBolehLihatHarga';
interface InventoryMovement {
  id: number;
  movement_number: string;
  movement_type: string;
  product_code: string;
  product_name: string;
  material_id?: number | null;
  product_id?: number | null;
  quantity: number;
  unit_cost: number;
  total_value: number;
  location_code: string;
  location_id?: number | null;
  location_name: string;
  reference_type: string;
  reference_number: string;
  movement_date: string;
  created_by: string;
  notes: string;
  status: string;
  direction?: 'in' | 'out';
  /** Saldo gudang SESUDAH baris ini - disusun ulang saat dibaca, per gudang. */
  running_balance?: number | null;
  running_balance_location?: string | null;
}

const MovementList: React.FC = () => {
  // Nilai hanya untuk pemegang izin harga.lihat (Presdir 2026-12-14).
  const bolehHarga = useBolehLihatHarga();
  const { t } = useLanguage();

  const [movements, setMovements] = useState<InventoryMovement[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchTerm, setSearchTerm] = useUrlFilter<string>('cari', '')
  const [filterType, setFilterType] = useUrlFilter<string>('tipe', '')
  const [filterStatus, setFilterStatus] = useUrlFilter<string>('status', '')
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [sort, setSort] = useUrlState<string>('sort', '');
  const [currentPage, setCurrentPage] = useUrlPage()
  const [totalPages, setTotalPages] = useState(1);
  const itemsPerPage = 20;

  const movementTypes = [
    { value: 'stock_in', label: 'Stok masuk', color: 'text-green-600 dark:text-green-400', icon: ArrowDownTrayIcon },
    { value: 'stock_out', label: 'Stok keluar', color: 'text-red-600 dark:text-red-400', icon: ArrowUpTrayIcon },
    { value: 'receive', label: 'Penerimaan', color: 'text-green-600 dark:text-green-400', icon: ArrowDownTrayIcon },
    { value: 'goods_receipt', label: 'Penerimaan barang', color: 'text-green-600 dark:text-green-400', icon: ArrowDownTrayIcon },
    { value: 'issue', label: 'Pengeluaran', color: 'text-red-600 dark:text-red-400', icon: ArrowUpTrayIcon },
    { value: 'material_issue', label: 'Permintaan barang', color: 'text-red-600 dark:text-red-400', icon: ArrowUpTrayIcon },
    { value: 'transfer', label: 'Pemindahan', color: 'text-blue-600 dark:text-blue-400', icon: ArrowUpDown },
    { value: 'transfer_in', label: 'Terima pemindahan', color: 'text-blue-600 dark:text-blue-400', icon: ArrowUpDown },
    { value: 'transfer_out', label: 'Kirim pemindahan', color: 'text-blue-600 dark:text-blue-400', icon: ArrowUpDown },
    { value: 'adjust', label: 'Penyesuaian', color: 'text-purple-600 dark:text-purple-400', icon: DocumentTextIcon },
    { value: 'adjustment', label: 'Penyesuaian', color: 'text-purple-600 dark:text-purple-400', icon: DocumentTextIcon },
    { value: 'qc_disposition', label: 'Keputusan QC', color: 'text-amber-600 dark:text-amber-400', icon: DocumentTextIcon },
    { value: 'qc_disposition_out', label: 'Keputusan QC (keluar)', color: 'text-amber-600 dark:text-amber-400', icon: DocumentTextIcon },
    { value: 'production_receipt', label: 'Hasil produksi', color: 'text-emerald-600 dark:text-emerald-400', icon: CubeIcon },
    { value: 'production_output', label: 'Hasil produksi', color: 'text-emerald-600 dark:text-emerald-400', icon: CubeIcon },
    { value: 'production_consumption', label: 'Pemakaian produksi', color: 'text-red-600 dark:text-red-400', icon: CubeIcon },
  ];

  const LABEL_STATUS: Record<string, string> = {
    pending: 'Menunggu', confirmed: 'Dikonfirmasi', completed: 'Selesai', cancelled: 'Dibatalkan',
  };

  const statusOptions = [
    'pending',
    'confirmed',
    'completed',
    'cancelled'
  ];

  useEffect(() => {
    fetchMovements();
  }, [currentPage, searchTerm, filterType, filterStatus, dateFrom, dateTo, sort]);

  const fetchMovements = async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({
        page: currentPage.toString(),
        per_page: itemsPerPage.toString(),
        ...(sort && { sort }),
        ...(searchTerm && { search: searchTerm }),
        ...(filterType && { movement_type: filterType }),
        ...(filterStatus && { status: filterStatus }),
        ...(dateFrom && { date_from: dateFrom }),
        ...(dateTo && { date_to: dateTo })
      });

      const response = await fetch(getApiURL(`/api/warehouse/movements?${params}`), {
        headers: {
          'Authorization': `Bearer ${localStorage.getItem('token')}`
        }
      });

      if (response.ok) {
        const data = await response.json();
        setMovements(data.movements || []);
        setTotalPages(Math.ceil((data.total || 0) / itemsPerPage));
      }
    } catch (error) {
      console.error('Failed to fetch movements:', error);
      setMovements([]);
    } finally {
      setLoading(false);
    }
  };

  const getMovementTypeInfo = (type: string) => {
    return movementTypes.find(t => t.value === type) || { value: type, label: type, color: 'text-gray-600 dark:text-gray-300', icon: DocumentTextIcon };
  };

  const getStatusColor = (status: string) => {
    switch (status) {
      case 'completed': return 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300';
      case 'confirmed': return 'bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-300';
      case 'pending': return 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-300';
      case 'cancelled': return 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-300';
      default: return 'bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-100';
    }
  };

  const formatCurrency = (amount: number) => {
    return new Intl.NumberFormat('id-ID', {
      style: 'currency',
      currency: 'IDR',
      minimumFractionDigits: 0
    }).format(amount);
  };

  const exportMovements = async () => {
    try {
      const params = new URLSearchParams({
        export: 'true',
        ...(searchTerm && { search: searchTerm }),
        ...(filterType && { movement_type: filterType }),
        ...(filterStatus && { status: filterStatus }),
        ...(dateFrom && { date_from: dateFrom }),
        ...(dateTo && { date_to: dateTo })
      });

      const response = await fetch(getApiURL(`/api/warehouse/movements/export?${params}`), {
        headers: {
          'Authorization': `Bearer ${localStorage.getItem('token')}`
        }
      });

      if (response.ok) {
        const blob = await response.blob();
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `inventory_movements_${new Date().toISOString().split('T')[0]}.xlsx`;
        document.body.appendChild(a);
        a.click();
        window.URL.revokeObjectURL(url);
        document.body.removeChild(a);
      }
    } catch (error) {
      console.error('Failed to export movements:', error);
      showError('Gagal mengekspor data');
    }
  };

  const toggleSort = (key: string) => {
    const [k, d] = sort.split(':');
    setSort(k !== key ? `${key}:asc` : d !== 'desc' ? `${key}:desc` : '');
    setCurrentPage(1);
  };

  const sortTh = (col: string, children: React.ReactNode) => {
    const [k, d] = sort.split(':');
    const active = k === col;
    return (
      <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400" aria-sort={active ? (d === 'desc' ? 'descending' : 'ascending') : 'none'} scope="col">
        <button type="button" onClick={() => toggleSort(col)} className="inline-flex items-center gap-1 uppercase hover:text-gray-900 dark:hover:text-white" title="Klik untuk mengurutkan">
          <span>{children}</span>
          <span className={`text-[10px] ${active ? 'text-primary-600 dark:text-primary-300' : 'text-gray-300 dark:text-gray-600'}`} aria-hidden="true">{active ? (d === 'desc' ? '▼' : '▲') : '↕'}</span>
        </button>
      </th>
    );
  };

  const clearFilters = () => {
    setSearchTerm('');
    setFilterType('');
    setFilterStatus('');
    setDateFrom('');
    setDateTo('');
    setCurrentPage(1);
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-64">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600"></div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="GUDANG · MUTASI"
        title="Pemindahan Barang"
        subtitle="Riwayat semua pergerakan dan transaksi persediaan"
        actions={
          <>
            <button onClick={exportMovements} className="btn-secondary">
              <ArrowDownTrayIcon className="h-4 w-4" />
              Ekspor
            </button>
            <Link to="/app/warehouse/movements/new" className="btn-primary">
              <Plus className="h-4 w-4" />
              Pergerakan baru
            </Link>
          </>
        }
      />

      {/* Filters */}
      <div className="fn-card p-4">
        <div className="grid grid-cols-1 md:grid-cols-6 gap-4">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-gray-400" />
            <input
              type="text"
              placeholder="Cari nomor, produk, referensi, catatan"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="pl-10 pr-4 py-2 w-full border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            />
          </div>

          <select
            value={filterType}
            onChange={(e) => setFilterType(e.target.value)}
            className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
          >
            <option value="">Semua jenis</option>
            {movementTypes.map(type => (
              <option key={type.value} value={type.value}>
                {type.label}
              </option>
            ))}
          </select>

          <select
            value={filterStatus}
            onChange={(e) => setFilterStatus(e.target.value)}
            className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
          >
            <option value="">Semua status</option>
            {statusOptions.map(status => (
              <option key={status} value={status}>
                {LABEL_STATUS[status] || status}
              </option>
            ))}
          </select>

          <input
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            placeholder="From Date"
          />

          <input
            type="date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
            className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            placeholder="To Date"
          />

          <div className="flex items-center gap-2">
            <button
              onClick={clearFilters}
              className="px-3 py-2 text-gray-600 dark:text-gray-300 bg-gray-100 dark:bg-gray-800 rounded-lg hover:bg-gray-200 dark:bg-gray-700 focus:ring-2 focus:ring-gray-500 focus:ring-offset-2 dark:hover:bg-gray-600"
            >
            </button>
            <div className="flex items-center gap-1 text-sm text-gray-600 dark:text-gray-300">
              <FunnelIcon className="h-4 w-4" />
              {movements.length} baris
            </div>
          </div>
        </div>
      </div>

      {/* Movements Table */}
      {movements.length === 0 ? (
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm border border-gray-200 dark:border-gray-700 p-8">
          <div className="text-center">
            <ArrowUpDown className="mx-auto h-12 w-12 text-gray-400 mb-4" />
            <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-2">No movements found</h3>
            <p className="text-gray-600 dark:text-gray-300 mb-4">
              {searchTerm || filterType || filterStatus || dateFrom || dateTo
                ? 'Try adjusting your filters to see more movements.'
                : 'Get started by recording your first inventory movement.'
              }
            </p>
            {!searchTerm && !filterType && !filterStatus && !dateFrom && !dateTo && (
              <Link
                to="/app/warehouse/movements/new"
                className="inline-flex items-center px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700"
              >
                <Plus className="h-4 w-4 mr-2" />
                Record First Movement
              </Link>
            )}
          </div>
        </div>
      ) : (
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm border border-gray-200 dark:border-gray-700 overflow-hidden">
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
              <thead className="bg-gray-50 dark:bg-gray-900">
                <tr>
                  {sortTh('movement_number', 'No. Pergerakan')}
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">{t('production.product')}</th>
                  {sortTh('movement_type', 'Tipe')}
                  {sortTh('quantity', t('common.quantity'))}
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400"
                      title="Saldo gudang sesudah baris ini. Baris lama yang tidak punya gudang tidak bisa disaldokan.">
                    Saldo
                  </th>
                  {bolehHarga && <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Nilai</th>}
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Lokasi</th>
                  {sortTh('movement_date', t('common.date'))}
                  {sortTh('status', t('common.status'))}
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">{t('common.actions')}</th>
                </tr>
              </thead>
              <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
                {movements.map((movement) => {
                  const typeInfo = getMovementTypeInfo(movement.movement_type);
                  const TypeIcon = typeInfo.icon;
                  
                  return (
                    <tr key={movement.id} className="hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900">
                      <td className="px-6 py-4 whitespace-nowrap">
                        <div>
                          <div className="text-sm font-medium text-gray-900 dark:text-white">
                            {movement.movement_number}
                          </div>
                          <div className="text-sm text-gray-500 dark:text-gray-400">
                            {movement.reference_type}: {movement.reference_number}
                          </div>
                        </div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        <div className="flex items-center">
                          <CubeIcon className="h-4 w-4 text-gray-400 mr-2" />
                          <div>
                            <div className="text-sm font-medium text-gray-900 dark:text-white">
                              {movement.product_code}
                            </div>
                            <div className="text-sm text-gray-500 dark:text-gray-400">
                              {(movement.material_id || movement.product_id) ? <Link to={`/app/warehouse/item-stock/${movement.material_id ? 'material' : 'product'}/${movement.material_id || movement.product_id}`} className="hover:text-emerald-700 hover:underline" title="Lihat stok per gudang dan mutasi">{movement.product_name}</Link> : movement.product_name}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        <div className={`flex items-center ${typeInfo.color}`}>
                          <TypeIcon className="h-4 w-4 mr-2" />
                          <span className="text-sm font-medium">
                            {typeInfo.label}
                          </span>
                        </div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        {/* Bertanda: tanpa ini baris masuk dan keluar tampil
                            sebagai angka positif yang sama, dan penyesuaian
                            +239.970 terbaca seperti jumlah stoknya sendiri. */}
                        <div className={`text-sm font-medium tabular-nums ${
                          movement.direction === 'out'
                            ? 'text-rose-700 dark:text-rose-400'
                            : 'text-emerald-700 dark:text-emerald-400'}`}>
                          {movement.direction === 'out' ? '−' : '+'}
                          {movement.quantity.toLocaleString('id-ID')}
                        </div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        {movement.running_balance === null || movement.running_balance === undefined ? (
                          <span className="text-sm text-gray-400" title="Baris ini tidak terikat gudang mana pun, jadi tidak punya kartu stok untuk disaldokan">—</span>
                        ) : (
                          <div>
                            <div className={`text-sm font-medium tabular-nums ${
                              movement.running_balance < 0
                                ? 'text-rose-600 dark:text-rose-400'
                                : 'text-gray-900 dark:text-white'}`}>
                              {movement.running_balance.toLocaleString('id-ID')}
                            </div>
                            {movement.running_balance_location && (
                              <div className="text-[11px] text-gray-400">{movement.running_balance_location}</div>
                            )}
                          </div>
                        )}
                      </td>
                      {bolehHarga && (<td className="px-6 py-4 whitespace-nowrap">
                        <div className="text-sm font-medium text-gray-900 dark:text-white">
                          {formatCurrency(movement.total_value)}
                        </div>
                        <div className="text-sm text-gray-500 dark:text-gray-400">
                          @ {formatCurrency(movement.unit_cost)}
                        </div>
                      </td>)}
                      <td className="px-6 py-4 whitespace-nowrap">
                        <div className="flex items-center">
                          <MapPinIcon className="h-4 w-4 text-gray-400 mr-2" />
                          <div>
                            <div className="text-sm font-medium text-gray-900 dark:text-white">
                              {movement.location_id ? <Link to={`/app/warehouse/locations/${movement.location_id}`} className="text-emerald-700 hover:underline dark:text-emerald-300">{movement.location_code}</Link> : movement.location_code}
                            </div>
                            <div className="text-sm text-gray-500 dark:text-gray-400">
                              {movement.location_name}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        <div className="flex items-center">
                          <Calendar className="h-4 w-4 text-gray-400 mr-2" />
                          <div>
                            <div className="text-sm text-gray-900 dark:text-white">
                              {new Date(movement.movement_date).toLocaleDateString()}
                            </div>
                            <div className="text-sm text-gray-500 dark:text-gray-400">
                              {new Date(movement.movement_date).toLocaleTimeString()}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium ${getStatusColor(movement.status)}`}>
                          {LABEL_STATUS[movement.status] || movement.status}
                        </span>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-right text-sm font-medium">
                        <div className="flex items-center justify-end gap-2 flex-wrap">
                          <Link
                            to={`/app/warehouse/movements/${movement.id}`}
                            className="text-blue-600 hover:text-blue-900 dark:text-blue-400" title="Detail"
                          >
                            <Eye className="h-4 w-4" />
                          </Link>
                          <Link
                            to={`/app/warehouse/movements/${movement.id}/edit`}
                            className="text-gray-500 hover:text-gray-900 dark:text-white dark:hover:text-white" title="Edit"
                          >
                            <Edit className="h-4 w-4" />
                          </Link>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Pagination */}
          {totalPages > 1 && (
            <div className="bg-white dark:bg-gray-800 px-4 py-3 flex items-center justify-between border-t border-gray-200 dark:border-gray-700 sm:px-6">
              <div className="flex-1 flex justify-between sm:hidden">
                <button
                  onClick={() => setCurrentPage(Math.max(1, currentPage - 1))}
                  disabled={currentPage === 1}
                  className="relative inline-flex items-center px-4 py-2 border border-gray-300 dark:border-gray-600 text-sm font-medium rounded-md text-gray-700 dark:text-gray-200 bg-white dark:bg-gray-800 hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900 disabled:opacity-50 disabled:cursor-not-allowed"
                >
                </button>
                <button
                  onClick={() => setCurrentPage(Math.min(totalPages, currentPage + 1))}
                  disabled={currentPage === totalPages}
                  className="ml-3 relative inline-flex items-center px-4 py-2 border border-gray-300 dark:border-gray-600 text-sm font-medium rounded-md text-gray-700 dark:text-gray-200 bg-white dark:bg-gray-800 hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900 disabled:opacity-50 disabled:cursor-not-allowed"
                >
                </button>
              </div>
              <div className="hidden sm:flex-1 sm:flex sm:items-center sm:justify-between">
                <div>
                  <p className="text-sm text-gray-700 dark:text-gray-200">
                    Showing page <span className="font-medium">{currentPage}</span> of{' '}
                    <span className="font-medium">{totalPages}</span>
                  </p>
                </div>
                <div>
                  <nav className="relative z-0 inline-flex rounded-md shadow-sm -space-x-px">
                    <button
                      onClick={() => setCurrentPage(Math.max(1, currentPage - 1))}
                      disabled={currentPage === 1}
                      className="relative inline-flex items-center px-2 py-2 rounded-l-md border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 text-sm font-medium text-gray-500 hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900 disabled:opacity-50 disabled:cursor-not-allowed dark:text-gray-400"
                    >
                    </button>
                    <button
                      onClick={() => setCurrentPage(Math.min(totalPages, currentPage + 1))}
                      disabled={currentPage === totalPages}
                      className="relative inline-flex items-center px-2 py-2 rounded-r-md border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 text-sm font-medium text-gray-500 hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900 disabled:opacity-50 disabled:cursor-not-allowed dark:text-gray-400"
                    >
                    </button>
                  </nav>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Summary Stats */}
      <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm border border-gray-200 dark:border-gray-700 p-6">
        <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-4">Movement Summary</h3>
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
          {movementTypes.map((type) => {
            const count = movements.filter(m => m.movement_type === type.value).length;
            const TypeIcon = type.icon;
            return (
              <div key={type.value} className="text-center">
                <div className={`flex items-center justify-center mb-2 ${type.color}`}>
                  <TagIcon className="h-6 w-6" />
                </div>
                <div className="text-2xl font-bold text-gray-900 dark:text-white">{count}</div>
                <div className="text-sm text-gray-600 dark:text-gray-300">{type.label}</div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};

export default MovementList;
