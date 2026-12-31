import React, { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowLeftIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  ClipboardDocumentListIcon,
  MagnifyingGlassIcon,
  PencilIcon,
  PlusIcon,
  TrashIcon
} from '@heroicons/react/24/outline';
import axiosInstance from '../../utils/axiosConfig';
import { reloadList, useItemsChanged } from '../../utils/itemsChanged';
import { PageHeader } from '../../components/ui/PageKit';
import { formatRupiah } from '../../utils/currencyUtils';
import { useLanguage } from '../../contexts/LanguageContext';
import { confirmDialog, showError, showSuccess } from '../../components/ui';
import SearchableSelect from '../../components/SearchableSelect';
import NumberInput from '../../components/ui/NumberInput'
import { TableSkeleton } from '../../components/ui/Skeleton'
import { useUrlFilter } from '../../hooks/useUrlState'
import { getApiURL } from '../../utils/apiConfig'
import RincianBom from './RincianBom'
import { batchLabel, batchPacks, isCarton, premixLabel } from './bomGrid'

interface BOMItem {
  id: number;
  line_number: number;
  material_id: number;
  material_name: string;
  material_code: string;
  product_name?: string | null;
  product_code?: string | null;
  quantity: number;
  uom: string;
  unit_cost: number;
  total_cost: number;
  scrap_percent: number;
  is_critical: boolean;
  notes?: string;
}

interface BOM {
  id: number;
  bom_number: string;
  product_id: number;
  product_name: string;
  product_code: string;
  version: string;
  is_active: boolean;
  effective_date: string;
  expiry_date?: string;
  batch_size: number;
  batch_uom: string;
  pack_per_carton?: number;
  premix_batch_size?: number | null;
  premix_batch_uom?: string | null;
  is_alternate?: boolean;
  alternate_name?: string | null;
  notes?: string | null;
  total_cost: number;
  total_materials: number;
  created_by: string;
  approved_by?: string;
  created_at: string;
  updated_at: string;
  items?: BOMItem[];
}

interface Product {
  id: number;
  name: string;
  code: string;
  category: string;
}

interface Material {
  id: number;
  name: string;
  code: string;
  unit: string;
  unit_cost: number;
  stock_quantity: number;
}

const BOMManagement: React.FC = () => {
  const { t } = useLanguage();

  const [boms, setBoms] = useState<BOM[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [materials, setMaterials] = useState<Material[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchTerm, setSearchTerm] = useUrlFilter<string>('cari', '')
  const [selectedBOM, setSelectedBOM] = useState<BOM | null>(null);
  const [showBOMModal, setShowBOMModal] = useState(false);
  const [showItemModal, setShowItemModal] = useState(false);
  const [expandedBOMs, setExpandedBOMs] = useState<Set<number>>(new Set());
  const [rincian, setRincian] = useState<Set<number>>(new Set());
  const [loadingItems, setLoadingItems] = useState<Set<number>>(new Set());
  
  // Form states
  const [bomForm, setBomForm] = useState({
    product_id: 0,
    version: '1.0',
    is_active: true
  });

  const [itemForm, setItemForm] = useState({
    material_id: 0,
    quantity: 0,
    scrap_percent: 0,
    notes: ''
  });

  const [editingItem, setEditingItem] = useState<BOMItem | null>(null);

  useEffect(() => {
    loadData();
  }, []);
  // Only the item lists: reloading everything would close the rows the user has open.
  useItemsChanged(() => {
    reloadList('/api/products?per_page=1000', (d) => setProducts(d.products || []));
    reloadList('/api/materials?per_page=1000', (d) => setMaterials(d.materials || []));
  });

  const loadData = async () => {
    try {
      setLoading(true);
      
      const [bomsRes, productsRes, materialsRes] = await Promise.all([
        axiosInstance.get('/api/boms?per_page=500'),
        axiosInstance.get('/api/products?per_page=1000'),
        axiosInstance.get('/api/materials?per_page=1000')
      ]);

      // Don't fetch items here - will be lazy loaded when BOM is expanded
      setBoms(bomsRes.data?.boms || []);
      setProducts(productsRes.data?.products || []);
      setMaterials(materialsRes.data?.materials || []);
    } catch (error) {
      console.error('Failed to load data:', error);
      // 2026-10-07: this used to fall back to 4 fake products (id 1-4,
      // "Nonwoven Fabric A"/"Medical Mask Material"/etc - one of them
      // literally named "FunnelIcon Media", a leftover from a broken
      // find/replace) on ANY API error. Those fake ids populate the BOM
      // product-selection dropdown directly - a user could pick one and
      // save a BOM referencing a completely different REAL product that
      // happens to share id 1-4. Honest empty data on failure instead.
      setBoms([]);
      setProducts([]);
      
      // Same risk as products above - fake material ids 1-4 could be
      // picked into a real BOM item, silently consuming the wrong real
      // material.
      setMaterials([]);
    } finally {
      setLoading(false);
    }
  };

  const filteredBOMs = boms.filter(bom =>
    bom.product_name.toLowerCase().includes(searchTerm.toLowerCase()) ||
    bom.product_code.toLowerCase().includes(searchTerm.toLowerCase()) ||
    (bom.alternate_name || '').toLowerCase().includes(searchTerm.toLowerCase()) ||
    bom.version.toLowerCase().includes(searchTerm.toLowerCase())
  );

  const toggleBOMExpand = async (bomId: number) => {
    if (expandedBOMs.has(bomId)) {
      // Collapse
      setExpandedBOMs(prev => {
        const next = new Set(prev);
        next.delete(bomId);
        return next;
      });
    } else {
      // Expand - load items if not loaded
      const bom = boms.find(b => b.id === bomId);
      if (bom && (!bom.items || bom.items.length === 0)) {
        // Load items
        setLoadingItems(prev => new Set(prev).add(bomId));
        try {
          const response = await axiosInstance.get(`/api/boms/${bomId}`);
          const bomWithItems = response.data?.bom;
          
          // Update BOM with items
          setBoms(prev => prev.map(b => 
            b.id === bomId ? { ...b, items: bomWithItems.items } : b
          ));
        } catch (error) {
          console.error(`Failed to load BOM ${bomId} items:`, error);
        } finally {
          setLoadingItems(prev => {
            const next = new Set(prev);
            next.delete(bomId);
            return next;
          });
        }
      }
      
      setExpandedBOMs(prev => new Set(prev).add(bomId));
    }
  };

  const openBOMModal = (bom?: BOM) => {
    if (bom) {
      setSelectedBOM(bom);
      setBomForm({
        product_id: bom.product_id,
        version: bom.version,
        is_active: bom.is_active
      });
    } else {
      setSelectedBOM(null);
      setBomForm({
        product_id: 0,
        version: '1.0',
        is_active: true
      });
    }
    setShowBOMModal(true);
  };

  const closeBOMModal = () => {
    setShowBOMModal(false);
    setSelectedBOM(null);
  };

  const saveBOM = async () => {
    try {
      const bomData = {
        ...bomForm,
        id: selectedBOM?.id
      };

      if (selectedBOM) {
        await axiosInstance.put(`/api/boms/${selectedBOM.id}`, bomData); // header only: the server keeps the lines
      } else {
        await axiosInstance.post('/api/boms', { items: [], ...bomData });
      }

      closeBOMModal();
      await loadData();
      showSuccess(`BOM ${selectedBOM ? 'updated' : 'created'} successfully!`);
    } catch (error) {
      console.error('Failed to save BOM:', error);
      showError('Failed to save BOM');
    }
  };

  const deleteBOM = async (bomId: number) => {
    if (!(await confirmDialog('Are you sure you want to delete this BOM? This action cannot be undone.'))) {
      return;
    }

    try {
      await axiosInstance.delete(`/api/boms/${bomId}`);
      await loadData();
      showSuccess('BOM deleted successfully!');
    } catch (error: any) {
      console.error('Failed to delete BOM:', error);
      showError(error.response?.data?.error || 'BOM gagal dihapus');
    }
  };

  const makeMain = async (bom: BOM) => {
    if (!(await confirmDialog(`"${bom.alternate_name}" menjadi BOM utama ${bom.product_name}. BOM utama yang sekarang menjadi alternatif. SPK yang sudah terbit tetap memakai BOM semula.`,
      { title: 'Jadikan BOM utama', confirmText: 'Jadikan utama', cancelText: 'Kembali', danger: false }))) return;
    try {
      await axiosInstance.post(`/api/boms/${bom.id}/make-main`);
      await loadData();
      showSuccess('BOM utama diganti');
    } catch (error: any) {
      showError(error.response?.data?.error || 'BOM utama gagal diganti');
    }
  };

  const openItemModal = (bom: BOM, item?: BOMItem) => {
    setSelectedBOM(bom);
    if (item) {
      setEditingItem(item);
      setItemForm({
        material_id: item.material_id,
        quantity: item.quantity,
        scrap_percent: item.scrap_percent,
        notes: item.notes || ''
      });
    } else {
      setEditingItem(null);
      setItemForm({
        material_id: 0,
        quantity: 0,
        scrap_percent: 0,
        notes: ''
      });
    }
    setShowItemModal(true);
  };

  const closeItemModal = () => {
    setShowItemModal(false);
    setEditingItem(null);
    setSelectedBOM(null);
  };

  const saveItem = async () => {
    try {
      const itemData = {
        ...itemForm,
        bom_id: selectedBOM?.id,
        id: editingItem?.id
      };

      if (editingItem) {
        await axiosInstance.put(`/api/products/bom/${selectedBOM?.id}/items/${editingItem.id}`, itemData);
      } else {
        await axiosInstance.post(`/api/products/bom/${selectedBOM?.id}/items`, itemData);
      }

      closeItemModal();
      await loadData();
      showSuccess(`BOM item ${editingItem ? 'updated' : 'added'} successfully!`);
    } catch (error) {
      console.error('Failed to save BOM item:', error);
      showError('Failed to save BOM item');
    }
  };

  const deleteItem = async (bomId: number, itemId: number) => {
    if (!(await confirmDialog('Are you sure you want to remove this item from the BOM?'))) {
      return;
    }

    try {
      const response = await fetch(getApiURL(`/api/boms/${bomId}/items/${itemId}`), {
        method: 'DELETE',
        headers: {
          'Authorization': `Bearer ${localStorage.getItem('token')}`
        }
      });

      if (response.ok) {
        // Reload the BOM items for this specific BOM
        await toggleBOMExpand(bomId);
        await toggleBOMExpand(bomId); // Toggle twice to refresh
        showSuccess('BOM item removed successfully!');
      } else {
        const errorData = await response.json();
        showError(`Failed to delete BOM item: ${errorData.error || 'Unknown error'}`);
      }
    } catch (error) {
      console.error('Failed to delete BOM item:', error);
      showError('Failed to delete BOM item');
    }
  };

  const formatRupiah = (amount: number) => {
    return new Intl.NumberFormat('id-ID', {
      style: 'currency',
      currency: 'IDR',
      minimumFractionDigits: 0
    }).format(amount);
  };

  const formatNumber = (num: number, decimals: number = 8) => {
    return new Intl.NumberFormat('id-ID', {
      minimumFractionDigits: 0,
      maximumFractionDigits: decimals
    }).format(num);
  };

  const calculateItemCost = () => {
    const material = materials.find(m => m.id === itemForm.material_id);
    if (material && itemForm.quantity > 0) {
      const baseCost = material.unit_cost * itemForm.quantity;
      const wasteCost = baseCost * (itemForm.scrap_percent / 100);
      return baseCost + wasteCost;
    }
    return 0;
  };

  if (loading) {
    return (
      <TableSkeleton rows={8} cols={6} />
    );
  }

  return (
    <div className="mx-auto max-w-6xl space-y-4 pb-10">
      <PageHeader
        eyebrow="PRODUK · BOM"
        title={t('products.bom.title')}
        subtitle={t('products.bom.description')}
        actions={
          <>
            <Link
              to="/app/products/dashboard"
              className="fn-press inline-flex items-center gap-2 rounded-full border border-gray-200 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200 dark:hover:bg-gray-700"
            >
              <ArrowLeftIcon className="h-4 w-4" />
              Kembali ke dashboard
            </Link>
            <Link
              to="/app/products/boms/new"
              className="fn-press inline-flex items-center gap-2 rounded-full bg-gray-900 px-4 py-2 text-sm font-medium text-white hover:bg-gray-800 dark:bg-gray-700 dark:hover:bg-gray-600"
            >
              <PlusIcon className="h-4 w-4" />
              Buat BOM
            </Link>
          </>
        }
      />

      <p className="fn-card px-4 py-3 text-sm text-gray-600 dark:text-gray-300">
        {t('products.bom.tip')}
      </p>

      {/* Search */}
      <div className="fn-card p-6">
        <div className="relative">
          <MagnifyingGlassIcon className="h-5 w-5 absolute left-3 top-1/2 transform -translate-y-1/2 text-gray-400" />
          <input
            type="text"
            placeholder={t('products.bom.search_placeholder')}
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="w-full pl-10 pr-4 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
          />
        </div>
      </div>

      {/* BOM List */}
      <div className="space-y-4">
        {filteredBOMs.map((bom) => (
          <div key={bom.id} className="fn-card p-6">
            <div className="flex items-start justify-between mb-4">
              <div className="flex items-center">
                <div className="p-2 bg-blue-100 rounded-lg dark:bg-blue-900/30">
                  <ClipboardDocumentListIcon className="h-6 w-6 text-blue-600 dark:text-blue-400" />
                </div>
                <div className="ml-4">
                  <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
                    {bom.product_name} ({bom.product_code})
                  </h3>
                  <p className="text-sm text-gray-600 dark:text-gray-300">{bom.bom_number} - Version {bom.version}</p>
                  {bom.is_alternate && <p className="mt-1 text-sm font-medium text-gray-900 dark:text-white">Alternatif: {bom.alternate_name}</p>}
                  {bom.notes && <p className="mt-0.5 whitespace-pre-line text-sm text-gray-600 dark:text-gray-300">Keterangan: {bom.notes}</p>}
                </div>
              </div>
              <div className="flex items-center space-x-2 flex-wrap">
                <span className={`px-2 py-1 text-xs font-semibold rounded-full ${
                  bom.is_active 
                    ? 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300' 
                    : bom.is_alternate
                    ? 'bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-300'
                    : 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-300'
                }`}>
                  {bom.is_active ? 'Utama' : bom.is_alternate ? 'Alternatif' : 'Nonaktif'}
                </span>
                {bom.is_active && (
                  <Link to={`/app/products/boms/new?alternatif_dari=${bom.id}`} className="text-sm font-medium text-blue-600 hover:underline dark:text-blue-400">Buat alternatif</Link>
                )}
                {bom.is_alternate && (
                  <button type="button" onClick={() => makeMain(bom)} className="text-sm font-medium text-blue-600 hover:underline dark:text-blue-400">Jadikan utama</button>
                )}
                <div className="flex space-x-1 flex-wrap">
                  <Link
                    to={`/app/products/boms/${bom.id}/edit`}
                    className="p-2 text-gray-400 hover:text-blue-600"
                    title={t('products.bom.edit_bom')}
                  >
                    <PencilIcon className="h-4 w-4" />
                  </Link>
                  <button
                    onClick={() => deleteBOM(bom.id)}
                    className="p-2 text-gray-400 hover:text-red-600"
                    title={t('common.delete') + " BOM"}
                  >
                    <TrashIcon className="h-4 w-4" />
                  </button>
                </div>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-4">
              <div className="bg-gray-50 dark:bg-gray-900 rounded-lg p-3">
                <div className="text-sm text-gray-600 dark:text-gray-300">Ukuran Batch</div>
                <div className="text-lg font-semibold text-gray-900 dark:text-white">{batchLabel(bom)}</div>
                {isCarton(bom.batch_uom) && <div className="text-xs text-gray-500 dark:text-gray-400">{batchPacks(bom).toLocaleString('id-ID')} pack</div>}
              </div>
              <div className="bg-gray-50 dark:bg-gray-900 rounded-lg p-3">
                <div className="text-sm text-gray-600 dark:text-gray-300">Ukuran Batch Premix</div>
                <div className={bom.premix_batch_size ? 'text-lg font-semibold text-gray-900 dark:text-white' : 'text-sm text-gray-500 dark:text-gray-400'}>{premixLabel(bom)}</div>
              </div>
            </div>

            <div className="border-t pt-4 mb-4 dark:border-gray-700">
              <button type="button" aria-expanded={rincian.has(bom.id)} className="flex items-center font-medium text-gray-700 hover:text-gray-900 dark:text-white"
                onClick={() => setRincian((s) => { const n = new Set(s); if (!n.delete(bom.id)) n.add(bom.id); return n })}>
                {rincian.has(bom.id) ? <ChevronDownIcon className="mr-2 h-5 w-5" /> : <ChevronRightIcon className="mr-2 h-5 w-5" />}
                Rincian sampai bahan baku
              </button>
              {rincian.has(bom.id) && <div className="mt-3"><RincianBom bomId={bom.id} /></div>}
            </div>

            {/* BOM Items - Expandable */}
            <div className="border-t pt-4">
              <div className="flex justify-between items-center mb-3">
                <button
                  onClick={() => toggleBOMExpand(bom.id)}
                  className="flex items-center text-gray-700 hover:text-gray-900 dark:text-white font-medium dark:hover:text-white"
                >
                  {expandedBOMs.has(bom.id) ? (
                    <ChevronDownIcon className="h-5 w-5 mr-2" />
                  ) : (
                    <ChevronRightIcon className="h-5 w-5 mr-2" />
                  )}
                  {t('products.materials')} ({bom.total_materials})
                </button>
                {expandedBOMs.has(bom.id) && (
                  <button
                    onClick={() => openItemModal(bom)}
                    className="flex items-center px-3 py-1 bg-green-600 text-white text-sm rounded hover:bg-green-700"
                  >
                    <PlusIcon className="h-4 w-4 mr-1" />
                    {t('common.add')} {t('products.bom.material')}
                  </button>
                )}
              </div>
              
              {expandedBOMs.has(bom.id) && (
                <div className="overflow-x-auto">
                  {loadingItems.has(bom.id) ? (
                    <div className="flex items-center justify-center py-8">
                      <div className="animate-spin rounded-full h-6 w-6 border-b-2 border-blue-600"></div>
                      <span className="ml-3 text-sm text-gray-500 dark:text-gray-400">Memuat bahan...</span>
                    </div>
                  ) : (
                    <table className="w-full text-sm">
                      <thead className="bg-gray-50 dark:bg-gray-900">
                        <tr>
                          <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">{t('products.bom.material')}</th>
                          <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">{t('common.quantity')}</th>
                          <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">{t('products.bom.unit_cost')}</th>
                          <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">{t('products.bom.waste_percent')}</th>
                          <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">{t('products.bom.total_cost')}</th>
                          <th className="px-3 py-2 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">{t('common.actions')}</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                        {(bom.items || []).map((item) => (
                          <tr key={item.id}>
                            <td className="px-3 py-2">
                              <div>
                                <div className="font-medium text-gray-900 dark:text-white">{item.material_name || item.product_name}</div>
                                <div className="text-gray-500 dark:text-gray-400">{item.material_code || item.product_code}</div>
                              </div>
                            </td>
                            <td className="px-3 py-2">
                              {formatNumber(item.quantity)} {item.uom}
                            </td>
                            <td className="px-3 py-2">
                              {formatRupiah(item.unit_cost)}
                            </td>
                            <td className="px-3 py-2">
                              {item.scrap_percent}%
                            </td>
                            <td className="px-3 py-2 font-medium">
                              {formatRupiah(item.total_cost)}
                            </td>
                            <td className="px-3 py-2">
                              <div className="flex space-x-1 flex-wrap">
                                <button
                                  onClick={() => openItemModal(bom, item)}
                                  className="p-1 text-gray-400 hover:text-blue-600"
                                  title="Ubah baris"
                                >
                                  <PencilIcon className="h-3 w-3" />
                                </button>
                                <button
                                  onClick={() => deleteItem(bom.id, item.id)}
                                  className="p-1 text-gray-400 hover:text-red-600"
                                  title="Hapus baris"
                                >
                                  <TrashIcon className="h-3 w-3" />
                                </button>
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              )}
            </div>
          </div>
        ))}
      </div>

      {filteredBOMs.length === 0 && (
        <div className="text-center py-12">
          <ClipboardDocumentListIcon className="h-12 w-12 text-gray-400 mx-auto mb-4" />
          <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-2">{t('products.bom.not_found')}</h3>
          <p className="text-gray-600 mb-4 dark:text-gray-300">
            {searchTerm 
              ? t('products.bom.adjust_search')
              : t('products.bom.start_creating')
            }
          </p>
          {!searchTerm && (
            <button
              onClick={() => openBOMModal()}
              className="inline-flex items-center px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700"
            >
              <PlusIcon className="h-5 w-5 mr-2" />
              {t('common.create')} BOM
            </button>
          )}
        </div>
      )}

      {/* BOM Modal */}
      {showBOMModal && (
        <div className="fixed inset-0 bg-gray-600 bg-opacity-50 overflow-y-auto h-full w-full z-50">
          <div className="relative top-20 mx-auto p-5 border w-full max-w-md shadow-lg rounded-md bg-white dark:bg-gray-800 max-h-[90vh] overflow-y-auto">
            <div className="mt-3">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-4">
                {selectedBOM ? t('products.bom.edit_bom') : t('common.create') + ' New BOM'}
              </h3>
              
              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">{t('production.product')}</label>
                  <SearchableSelect
                    options={products}
                    value={bomForm.product_id || null}
                    onChange={(value) => setBomForm({...bomForm, product_id: Number(value)})}
                    placeholder="Pilih produk"
                    className="mt-1 w-full"
                    disabled={!!selectedBOM}
                  />
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">Version</label>
                  <input
                    type="text"
                    value={bomForm.version}
                    onChange={(e) => setBomForm({...bomForm, version: e.target.value})}
                    className="mt-1 block w-full border border-gray-300 dark:border-gray-600 rounded-md px-3 py-2 focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                    placeholder="e.g., 1.0, 2.1"
                  />
                </div>

                <div>
                  <label className="flex items-center">
                    <input
                      type="checkbox"
                      checked={bomForm.is_active}
                      onChange={(e) => setBomForm({...bomForm, is_active: e.target.checked})}
                      className="mr-2 h-4 w-4 text-blue-600 focus:ring-blue-500 border-gray-300 dark:border-gray-600 rounded dark:text-blue-400"
                    />
                    <span className="text-sm text-gray-700 dark:text-gray-200">BOM aktif</span>
                  </label>
                </div>
              </div>

              <div className="flex justify-end space-x-3 pt-6 mt-6 border-t flex-wrap">
                <button
                  onClick={closeBOMModal}
                  className="px-4 py-2 bg-gray-300 text-gray-700 rounded-md hover:bg-gray-400 dark:bg-gray-600 dark:text-gray-200"
                >{t('common.cancel')}</button>
                <button
                  onClick={saveBOM}
                  className="px-4 py-2 bg-blue-600 text-white rounded-md hover:bg-blue-700"
                  disabled={bomForm.product_id === 0 || !bomForm.version.trim()}
                >
                  {selectedBOM ? t('common.update') + ' BOM' : t('common.create') + ' BOM'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Item Modal */}
      {showItemModal && (
        <div className="fixed inset-0 bg-gray-600 bg-opacity-50 overflow-y-auto h-full w-full z-50">
          <div className="relative top-20 mx-auto p-5 border w-full max-w-md shadow-lg rounded-md bg-white dark:bg-gray-800 max-h-[90vh] overflow-y-auto">
            <div className="mt-3">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-4">
                {editingItem ? t('products.bom.edit_material') : t('products.bom.add_material')}
              </h3>
              
              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">{t('products.bom.material')}</label>
                  <select
                    value={itemForm.material_id}
                    onChange={(e) => setItemForm({...itemForm, material_id: parseInt(e.target.value)})}
                    className="mt-1 block w-full border border-gray-300 dark:border-gray-600 rounded-md px-3 py-2 focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                  >
                    <option value={0}>Pilih bahan</option>
                    {materials.map((material) => (
                      <option key={material.id} value={material.id}>
                        {material.name} ({material.code}) - {formatRupiah(material.unit_cost)}/{material.unit}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">{t('common.quantity')}</label>
                  <NumberInput
                    step="0.01"
                    value={itemForm.quantity}
                    onChange={(e) => setItemForm({...itemForm, quantity: parseFloat(e.target.value) || 0})}
                    className="mt-1 block w-full border border-gray-300 dark:border-gray-600 rounded-md px-3 py-2 focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                    placeholder="Jumlah"
                  />
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">Persentase susut</label>
                  <NumberInput
                    step="0.1"
                    value={itemForm.scrap_percent}
                    onChange={(e) => setItemForm({...itemForm, scrap_percent: parseFloat(e.target.value) || 0})}
                    className="mt-1 block w-full border border-gray-300 dark:border-gray-600 rounded-md px-3 py-2 focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                    placeholder="Persentase susut"
                  />
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">Notes</label>
                  <textarea
                    value={itemForm.notes}
                    onChange={(e) => setItemForm({...itemForm, notes: e.target.value})}
                    className="mt-1 block w-full border border-gray-300 dark:border-gray-600 rounded-md px-3 py-2 focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                    rows={2}
                    placeholder="Catatan (opsional)"
                  />
                </div>

                {itemForm.material_id > 0 && itemForm.quantity > 0 && (
                  <div className="bg-blue-50 rounded-lg p-3 dark:bg-blue-900/20">
                    <div className="text-sm text-blue-600 dark:text-blue-400">Perkiraan biaya</div>
                    <div className="text-lg font-semibold text-blue-900 dark:text-blue-200">
                      {formatRupiah(calculateItemCost())}
                    </div>
                  </div>
                )}
              </div>

              <div className="flex justify-end space-x-3 pt-6 mt-6 border-t flex-wrap">
                <button
                  onClick={closeItemModal}
                  className="px-4 py-2 bg-gray-300 text-gray-700 rounded-md hover:bg-gray-400 dark:bg-gray-600 dark:text-gray-200"
                >{t('common.cancel')}</button>
                <button
                  onClick={saveItem}
                  className="px-4 py-2 bg-blue-600 text-white rounded-md hover:bg-blue-700"
                  disabled={itemForm.material_id === 0 || itemForm.quantity <= 0}
                >
                  {editingItem ? 'Simpan bahan' : 'Tambah bahan'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default BOMManagement;
