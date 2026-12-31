import React, { useState, useEffect, useMemo } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
  CalendarIcon as Calendar,
  CheckCircleIcon as CheckCircle,
  CheckIcon as Save,
  CogIcon as Settings,
  CubeIcon,
  DocumentTextIcon,
  ExclamationCircleIcon,
  HashtagIcon as Hash,
  PlusIcon as Plus,
  SquaresPlusIcon as Layers,
  XMarkIcon as X
} from '@heroicons/react/24/outline';
import SearchableSelect from '../../components/SearchableSelect';
import BomItemsGrid from './BomItemsGrid';
import { batchLabel, batchPacks, BomLine, Catalog, CatalogItem, costOf, emptyLine, hasItem, isBlank, lineErrors, priceOf, isCarton } from './bomGrid';
import { useBolehLihatHarga } from '../../hooks/useBolehLihatHarga';
import { showSuccess } from '../../components/ui';
import { useItemsChanged } from '../../utils/itemsChanged';
import { labelSatuan, useSatuan } from '../../hooks/useSatuan'
import NumberInput from '../../components/ui/NumberInput'
import { getApiURL } from '../../utils/apiConfig'
interface Product {
  id: number;
  code: string;
  name: string;
  material_type: string;
  primary_uom: string;
  cost: number;
  price: number;
  category_name?: string;
  pack_per_carton?: number;
}

interface Material {
  id: number;
  code: string;
  name: string;
  material_type: string;
  category: string;
  primary_uom?: string;
  unit_of_measure?: string;
  cost_per_unit?: number;
  supplier_name?: string;
  lead_time_days: number;
  is_hazardous: boolean;
}

interface BOMFormData {
  bom_number: string;
  product_id: number;
  version: string;
  is_active: boolean;
  effective_date: string;
  expiry_date: string;
  batch_size: number;
  batch_uom: string;
  pack_per_carton: number;
  premix_batch_size: number | string;
  premix_batch_uom: string;
  is_alternate: boolean;
  alternate_name: string;
  notes: string;
  items: BomLine[];
}

const BOMForm: React.FC = () => {
  const navigate = useNavigate();
  const { id } = useParams();
  const isEdit = Boolean(id);
  // ?alternatif_dari=<id>: a new alternate that starts as a copy of that BOM.
  const [query] = useSearchParams();
  const copyFrom = isEdit ? null : query.get('alternatif_dari');
  const showCost = useBolehLihatHarga();

  const [formData, setFormData] = useState<BOMFormData>({
    bom_number: '',
    product_id: 0,
    version: '1.0',
    is_active: true,
    effective_date: new Date().toISOString().split('T')[0],
    expiry_date: '',
    batch_size: 1,
    batch_uom: 'CTN',
    pack_per_carton: 1,
    premix_batch_size: '',
    premix_batch_uom: 'KG',
    is_alternate: false,
    alternate_name: '',
    notes: '',
    items: []
  });

  const [products, setProducts] = useState<Product[]>([]);
  const [materials, setMaterials] = useState<Material[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const satuan = useSatuan();

  useEffect(() => {
    fetchProducts();
    fetchMaterials();
    if (isEdit || copyFrom) {
      fetchBOM();
    }
    if (!isEdit) {
      generateBOMNumber();
    }
  }, [id, copyFrom]);

  useItemsChanged(() => { fetchProducts(); fetchMaterials(); });

  const fetchProducts = async () => {
    try {
      // Fetch from products-new API (updated product data)
      const response = await fetch(getApiURL('/api/products-new/?per_page=1000'), {
        headers: {
          'Authorization': `Bearer ${localStorage.getItem('token')}`
        }
      });
      if (response.ok) {
        const data = await response.json();
        // Map products-new fields to expected format
        const mappedProducts = (data.products || []).map((p: any) => ({
          id: p.id,
          code: p.kode_produk || p.code,
          name: p.nama_produk || p.name,
          material_type: p.material_type || 'finished_goods',
          primary_uom: p.satuan || p.primary_uom || 'pcs',
          cost: p.hpp || p.cost || 0,
          price: p.harga_jual || p.price || 0,
          category_name: p.kategori || p.category_name,
          pack_per_carton: p.isi_per_karton || p.pack_per_carton || 1
        }));
        setProducts(mappedProducts);
      } else {
        // Fallback to old API if products-new fails
        const fallbackResponse = await fetch(getApiURL('/api/products?per_page=1000'), {
          headers: {
            'Authorization': `Bearer ${localStorage.getItem('token')}`
          }
        });
        if (fallbackResponse.ok) {
          const data = await fallbackResponse.json();
          setProducts(data.products || []);
        }
      }
    } catch (error) {
      console.error('Failed to fetch products:', error);
    }
  };

  const fetchMaterials = async () => {
    try {
      const response = await fetch(getApiURL('/api/materials?per_page=2000'), {
        headers: {
          'Authorization': `Bearer ${localStorage.getItem('token')}`
        }
      });
      if (response.ok) {
        const data = await response.json();
        setMaterials(data.materials || []);
      } else {
        console.error('Failed to fetch materials:', response.status);
      }
    } catch (error) {
      console.error('Failed to fetch materials:', error);
    }
  };

  const generateBOMNumber = () => {
    const date = new Date();
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, '0');
    const timestamp = Date.now().toString().slice(-4);
    const bomNumber = `BOM-${year}${month}-${timestamp}`;
    
    setFormData(prev => ({
      ...prev,
      bom_number: bomNumber
    }));
  };

  const fetchBOM = async () => {
    try {
      const response = await fetch(getApiURL(`/api/boms/${id || copyFrom}`), {
        headers: {
          'Authorization': `Bearer ${localStorage.getItem('token')}`
        }
      });
      if (response.ok) {
        const responseData = await response.json();
        const data = responseData.bom; // API returns { bom: {...} }
        
        
        setFormData(prev => ({
          bom_number: copyFrom ? prev.bom_number : data.bom_number,
          product_id: data.product_id,
          version: copyFrom ? '1.0' : data.version,
          is_active: data.is_active,
          effective_date: data.effective_date || new Date().toISOString().split('T')[0],
          expiry_date: data.expiry_date || '',
          batch_size: data.batch_size || 1,
          batch_uom: data.batch_uom || 'CTN',
          pack_per_carton: data.pack_per_carton || 1,
          premix_batch_size: data.premix_batch_size ?? '',
          premix_batch_uom: data.premix_batch_uom || 'KG',
          is_alternate: Boolean(copyFrom || data.is_alternate),
          alternate_name: copyFrom ? '' : data.alternate_name || '',
          notes: copyFrom ? '' : data.notes || '',
          items: (data.items || []).map((item: any, index: number) => ({
            id: item.id,
            line_number: item.line_number || index + 1,
            product_id: item.product_id || null,
            material_id: item.material_id || null,
            quantity: parseFloat(item.quantity) || 0,
            uom: item.uom || 'KG',
            conversion_factor: parseFloat(item.conversion_factor) || 1,
            percentage: parseFloat(item.percentage) || 0,
            unit_cost: parseFloat(item.unit_cost) || 0,
            scrap_percent: parseFloat(item.scrap_percent) || 0,
            is_critical: item.is_critical || false,
            notes: item.notes || '',
            item_code: item.material_code || item.product_code || ''
          }))
        }));
        
      } else {
        console.error('Failed to fetch BOM:', response.status);
        setError('Failed to load BOM data');
      }
    } catch (error) {
      console.error('Failed to fetch BOM:', error);
      setError('Network error while loading BOM');
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError('');


    // Validation
    if (formData.product_id === 0) {
      console.error('Validation failed: No product selected');
      setError('Please select a product');
      setLoading(false);
      return;
    }

    if (formData.items.length === 0) {
      console.error('Validation failed: No items');
      setError('Please add at least one BOM item');
      setLoading(false);
      return;
    }

    // Every filled line must be complete: dropping one silently once cost a BOM its fabric.
    const problems = lineErrors(formData.items);
    if (problems.length > 0) {
      setError(problems.join(' '));
      window.scrollTo({ top: 0, behavior: 'smooth' });
      setLoading(false);
      return;
    }
    const validItems = formData.items.filter((item) => !isBlank(item)).map((item, index) => ({
      ...item, line_number: index + 1, uom: item.uom.trim(), unit_cost: priceOf(item, catalog),
    }));
    if (validItems.length === 0) {
      setError('Isi minimal satu komponen.');
      setLoading(false);
      return;
    }

    try {
      const url = isEdit 
        ? getApiURL(`/api/boms/${id}`)
        : getApiURL('/api/boms');
      
      const method = isEdit ? 'PUT' : 'POST';

      // Prepare data with only valid items
      const dataToSend = {
        ...formData,
        pack_per_carton: berkarton ? formData.pack_per_carton : 1,
        items: validItems
      };


      const token = localStorage.getItem('token');

      const response = await fetch(url, {
        method,
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${token}`
        },
        body: JSON.stringify(dataToSend)
      });

      const responseData = await response.json();

      if (response.ok) {
        showSuccess('BOM saved successfully!');
        navigate('/app/products/boms');
      } else {
        console.error('Error saving BOM:', responseData);
        
        // Handle JWT errors
        if (response.status === 401 || response.status === 422) {
          if (responseData.msg === 'Not enough segments' || responseData.msg?.includes('Token')) {
            setError('Session expired. Please login again.');
            // Redirect to login after 2 seconds
            setTimeout(() => {
              localStorage.removeItem('token');
              window.location.href = '/login';
            }, 2000);
            return;
          }
        }
        
        setError(responseData.error || responseData.message || responseData.msg || 'Failed to save BOM');
      }
    } catch (error: any) {
      console.error('Network error:', error);
      setError(`Network error: ${error.message}`);
    } finally {
      setLoading(false);
    }
  };

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => {
    const { name, value, type } = e.target;
    setFormData(prev => ({
      ...prev,
      [name]: type === 'checkbox' 
        ? (e.target as HTMLInputElement).checked
        : ['product_id', 'batch_size'].includes(name) 
          ? (value === '' ? 0 : Number(value))
          : value
    }));
  };

  const addBOMItem = () => {
    setFormData(prev => ({ ...prev, items: [...prev.items, emptyLine(prev.items.length + 1)] }));
  };

  const catalog = useMemo(() => new Catalog([
    ...materials.map((m): CatalogItem => ({
      type: 'material', id: m.id, code: m.code || '', name: m.name, uom: m.primary_uom || m.unit_of_measure || '', cost: Number(m.cost_per_unit) || 0,
    })),
    // A product cannot be a component of itself
    ...products.filter((p) => p.id !== formData.product_id).map((p): CatalogItem => ({
      type: 'product', id: p.id, code: p.code || '', name: p.name, uom: p.primary_uom || '', cost: Number(p.cost) || 0,
    })),
  ]), [materials, products, formData.product_id]);

  // Enter in a field used to submit the form. Saving is only done with the button (click, or Tab to it and Enter).
  const blockEnterSubmit = (e: React.KeyboardEvent<HTMLFormElement>) => {
    if (e.key === 'Enter' && ['INPUT', 'SELECT'].includes((e.target as HTMLElement).tagName)) e.preventDefault();
  };

  const selectedProduct = products.find(p => p.id === formData.product_id);
  // Only finished goods are packed in cartons; fabric, premix and other WIP are not.
  const berkarton = !selectedProduct || selectedProduct.material_type === 'finished_goods' || isCarton(formData.batch_uom);
  const pilihanSatuan = satuan.filter((u) => (berkarton || !isCarton(u.code)) && u.code !== formData.batch_uom);
  const getTotalItems = () => formData.items.filter(hasItem).length;
  const getCriticalItems = () => formData.items.filter(item => item.is_critical).length;
  
  // Calculate total cost and percentages
  const getTotalCost = () => {
    return formData.items.reduce((sum, item) => sum + costOf(item, catalog), 0);
  };
  
  const getHPP = () => {
    const totalCost = getTotalCost();
    // HPP per carton
    const packs = batchPacks(formData);
    return packs > 0 ? (totalCost / packs) * (Number(formData.pack_per_carton) || 1) : 0;
  };
  
  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center flex-wrap justify-between gap-3">
        <div>
          <div className="fn-label mb-1.5">PRODUK · BOM</div>
          <h1 className="text-[28px] font-semibold text-gray-900 dark:text-white tracking-tight leading-tight">
            {formData.is_alternate ? (isEdit ? 'Ubah BOM Alternatif' : 'BOM Alternatif Baru') : isEdit ? 'Ubah BOM' : 'BOM Baru'}
          </h1>
          <p className="text-gray-600 dark:text-gray-300">
            {isEdit ? 'Update BOM structure and components' : 'Create new BOM for product manufacturing'}
          </p>
        </div>
      </div>

      {/* Form */}
      <div className="fn-card">
        <form onSubmit={handleSubmit} onKeyDown={blockEnterSubmit} className="p-6 space-y-6">
          {error && (
            <div className="flex items-center gap-2 p-4 bg-red-50 border border-red-200 rounded-lg text-red-700 dark:bg-red-900/20 dark:text-red-300 dark:border-red-800">
              <ExclamationCircleIcon className="h-5 w-5" />
              <span>{error}</span>
            </div>
          )}

          {/* BOM Header Information */}
          <div className="space-y-6">
            <h3 className="text-lg font-medium text-gray-900 dark:text-white border-b border-gray-200 dark:border-gray-700 pb-2">
              <Layers className="inline h-4 w-4 mr-1" />
              BOM Information
            </h3>

            {formData.is_alternate && (
              <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
                <div>
                  <label htmlFor="alternate_name" className="mb-2 block text-sm font-medium text-gray-700 dark:text-gray-200">Nama BOM alternatif *</label>
                  <input id="alternate_name" name="alternate_name" value={formData.alternate_name} onChange={handleInputChange} required maxLength={100}
                    placeholder="Misalnya: Kain supplier B" className="w-full rounded-lg border border-gray-300 px-3 py-2 focus:ring-2 focus:ring-blue-500 dark:border-gray-600" />
                </div>
                <div>
                  <label htmlFor="alternate_remark" className="mb-2 block text-sm font-medium text-gray-700 dark:text-gray-200">Keterangan *</label>
                  <textarea id="alternate_remark" name="notes" value={formData.notes} onChange={handleInputChange} required rows={2}
                    placeholder="Kapan BOM ini dipakai dan apa bedanya dari BOM utama" className="w-full rounded-lg border border-gray-300 px-3 py-2 focus:ring-2 focus:ring-blue-500 dark:border-gray-600" />
                </div>
              </div>
            )}

            <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  <Hash className="inline h-4 w-4 mr-1" />
                  BOM Number *
                </label>
                <input
                  type="text"
                  name="bom_number"
                  value={formData.bom_number}
                  onChange={handleInputChange}
                  required
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  <CubeIcon className="inline h-4 w-4 mr-1" />
                  Product *
                </label>
                <SearchableSelect
                  options={products}
                  value={formData.product_id || null}
                  onChange={(value) => {
                    const product = products.find(p => p.id === value);
                    setFormData(prev => ({
                      ...prev,
                      product_id: Number(value) || 0,
                      pack_per_carton: product?.pack_per_carton || prev.pack_per_carton,
                      batch_uom: !product ? prev.batch_uom : product.material_type === 'finished_goods' ? 'CTN' : product.primary_uom
                    }));
                  }}
                  placeholder="Pilih produk"
                  className="w-full"
                />
                {selectedProduct && (
                  <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
                    UOM: {selectedProduct.primary_uom}
                    {selectedProduct.pack_per_carton && ` | Pack/Carton: ${selectedProduct.pack_per_carton}`}
                  </p>
                )}
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                </label>
                <input
                  type="text"
                  name="version"
                  value={formData.version}
                  onChange={handleInputChange}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-4 gap-6">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  <Calendar className="inline h-4 w-4 mr-1" />
                  Effective Date
                </label>
                <input
                  type="date"
                  name="effective_date"
                  value={formData.effective_date}
                  onChange={handleInputChange}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  Expiry Date
                </label>
                <input
                  type="date"
                  name="expiry_date"
                  value={formData.expiry_date}
                  onChange={handleInputChange}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                />
              </div>

              {berkarton && <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  Isi per karton *
                </label>
                <NumberInput
                  name="pack_per_carton"
                  value={formData.pack_per_carton}
                  onChange={handleInputChange}
                  required
                  min="1"
                  step="1"
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                />
                <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                  Jumlah satuan jual dalam satu karton
                </p>
              </div>}

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  Ukuran Batch *
                </label>
                <NumberInput
                  name="batch_size"
                  value={formData.batch_size}
                  onChange={handleInputChange}
                  required
                  min="0.01"
                  step="0.01"
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                />
                <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                  Setara {batchPacks(formData).toLocaleString('id-ID')} {selectedProduct?.primary_uom || 'pack'}. Qty komponen di bawah untuk satu batch ini.
                </p>
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  Satuan Batch *
                </label>
                <select
                  name="batch_uom"
                  value={formData.batch_uom}
                  onChange={handleInputChange}
                  required
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                >
                  {/* The stored unit stays selectable even when the master does not list it. */}
                  <option value={formData.batch_uom}>{labelSatuan(formData.batch_uom, satuan)}</option>
                  {pilihanSatuan.map((u) => <option key={u.code} value={u.code}>{labelSatuan(u.code, satuan)}</option>)}
                </select>
              </div>

              <div>
                <label htmlFor="premix_batch_size" className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  Ukuran Batch Premix
                </label>
                <div className="flex gap-2">
                  <NumberInput
                    id="premix_batch_size"
                    name="premix_batch_size"
                    value={formData.premix_batch_size}
                    onChange={handleInputChange}
                    min="0"
                    decimals={4}
                    placeholder="Opsional"
                    className="w-full min-w-0 flex-1 px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                  />
                  <select
                    name="premix_batch_uom"
                    aria-label="Satuan batch premix"
                    value={formData.premix_batch_uom}
                    onChange={handleInputChange}
                    className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                  >
                    <option value="KG">KG</option>
                    <option value="LTR">Liter</option>
                  </select>
                </div>
                <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                  Jumlah premix untuk satu batch, misalnya 45 karton setara 150 liter.
                </p>
              </div>
            </div>

            {!formData.is_alternate && <div className="flex items-center">
              <input
                type="checkbox"
                name="is_active"
                checked={formData.is_active}
                onChange={handleInputChange}
                className="h-4 w-4 text-blue-600 focus:ring-blue-500 border-gray-300 dark:border-gray-600 rounded dark:text-blue-400"
              />
              <label className="ml-2 block text-sm text-gray-700 dark:text-gray-200">
                <CheckCircle className="inline h-4 w-4 mr-1" />
                Active BOM
              </label>
            </div>}
          </div>

          {/* BOM Items */}
          <div className="space-y-6">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white border-b border-gray-200 dark:border-gray-700 pb-2">
                <Settings className="inline h-4 w-4 mr-1" />
                BOM Components
              </h3>
              <button
                type="button"
                onClick={addBOMItem}
                className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 focus:ring-2 focus:ring-blue-500 focus:ring-offset-2"
              >
                <Plus className="inline h-4 w-4 mr-2" />
                Tambah komponen
              </button>
            </div>

            {formData.items.length === 0 ? (
              <div className="text-center py-8 text-gray-500 dark:text-gray-400">
                <CubeIcon className="mx-auto h-12 w-12 text-gray-400 mb-4" />
                <p>Belum ada komponen.</p>
                <p className="text-sm">Klik &quot;Tambah komponen&quot; untuk mulai menyusun BOM.</p>
              </div>
            ) : (
              <>
                <BomItemsGrid
                  lines={formData.items}
                  catalog={catalog}
                  satuan={satuan.map((u) => u.code)}
                  showCost={showCost}
                  onChange={(update) => setFormData(prev => ({ ...prev, items: update(prev.items) }))}
                />
                <p className="text-xs text-gray-500 dark:text-gray-400">
                  Blok sel lalu Ctrl+C untuk menyalin. Tempel satu kolom atau lebih dari Excel dengan Ctrl+V, isinya mengisi baris di bawahnya. Enter pindah ke baris berikutnya.
                </p>
              </>
            )}

            {/* BOM Summary */}
            {showCost && formData.items.length > 0 && (
              <div className="p-6 bg-gradient-to-r from-blue-50 to-indigo-50 rounded-lg border border-blue-200 dark:border-blue-800">
                <h4 className="font-semibold text-blue-900 mb-4 flex items-center dark:text-blue-200">
                  <CubeIcon className="h-5 w-5 mr-2" />
                  Analisis biaya BOM
                </h4>
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-4">
                  <div className="bg-white dark:bg-gray-800 p-3 rounded-lg shadow-sm">
                    <span className="text-gray-600 dark:text-gray-300 text-sm">Jumlah komponen</span>
                    <div className="font-bold text-lg text-gray-900 dark:text-white">{getTotalItems()}</div>
                  </div>
                  <div className="bg-white dark:bg-gray-800 p-3 rounded-lg shadow-sm">
                    <span className="text-gray-600 dark:text-gray-300 text-sm">Bahan kritis</span>
                    <div className="font-bold text-lg text-red-600 dark:text-red-400">{getCriticalItems()}</div>
                  </div>
                  <div className="bg-white dark:bg-gray-800 p-3 rounded-lg shadow-sm">
                    <span className="text-gray-600 dark:text-gray-300 text-sm">Ukuran batch</span>
                    <div className="font-bold text-lg text-gray-900 dark:text-white">{batchLabel(formData)}</div>
                    <div className="text-xs text-gray-500 dark:text-gray-400 mt-1">= {batchPacks(formData).toLocaleString('id-ID')} pak</div>
                  </div>
                  <div className="bg-white dark:bg-gray-800 p-3 rounded-lg shadow-sm">
                    <span className="text-gray-600 dark:text-gray-300 text-sm">Total biaya bahan</span>
                    <div className="font-bold text-lg text-green-600 dark:text-green-400">Rp {getTotalCost().toLocaleString('id-ID')}</div>
                    <div className="text-xs text-gray-500 dark:text-gray-400 mt-1">Untuk {batchLabel(formData)}</div>
                  </div>
                  <div className="bg-white dark:bg-gray-800 p-3 rounded-lg shadow-sm border-2 border-yellow-300">
                    <span className="text-gray-600 dark:text-gray-300 text-sm">HPP per karton</span>
                    <div className="font-bold text-xl text-yellow-600 dark:text-yellow-400">Rp {getHPP().toLocaleString('id-ID')}</div>
                    <div className="text-xs text-gray-500 dark:text-gray-400 mt-1">Biaya per karton ({formData.pack_per_carton} pak)</div>
                  </div>
                </div>
                
                {/* Material Cost Breakdown */}
                <div className="mt-4 bg-white dark:bg-gray-800 p-4 rounded-lg shadow-sm">
                  <h5 className="font-medium text-gray-900 dark:text-white mb-3">Rincian biaya bahan</h5>
                  <div className="space-y-2">
                    {formData.items.filter(hasItem).map((item, index) => (
                      <div key={index} className="flex justify-between items-center py-1 border-b border-gray-100 last:border-b-0 dark:border-gray-800">
                        <div className="flex items-center space-x-2">
                          <span className="text-sm text-gray-600 dark:text-gray-300">{item.line_number}.</span>
                          <span className="text-sm font-medium text-gray-900 dark:text-white">
                            {catalog.of(item)?.name || item.item_code}
                          </span>
                        </div>
                        <div className="flex items-center space-x-4 text-sm">
                          <span className="text-gray-600 dark:text-gray-300">
                            {item.quantity.toLocaleString('id-ID', { maximumFractionDigits: 10 })} {item.uom}{item.scrap_percent ? ` + ${item.scrap_percent}%` : ''}{item.conversion_factor && item.conversion_factor !== 1 ? ` × ${item.conversion_factor.toLocaleString('id-ID', { maximumFractionDigits: 8 })}` : ''} × Rp {priceOf(item, catalog).toLocaleString('id-ID')}
                          </span>
                          <span className="font-medium text-blue-600 dark:text-blue-400">
                            {(getTotalCost() > 0 ? costOf(item, catalog) / getTotalCost() * 100 : 0).toFixed(1)}%
                          </span>
                          <span className="font-bold text-green-600 min-w-[100px] text-right dark:text-green-400">
                            Rp {costOf(item, catalog).toLocaleString('id-ID')}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Notes */}
          {/* An alternate has its remark at the top. */}
          {!formData.is_alternate && <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
              <DocumentTextIcon className="inline h-4 w-4 mr-1" />
            </label>
            <textarea
              name="notes"
              value={formData.notes}
              onChange={handleInputChange}
              rows={3}
              className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
              placeholder="Catatan tambahan untuk BOM ini..."
            />
          </div>}

          {/* Actions */}
          <div className="flex items-center justify-end gap-4 pt-6 border-t-2 border-gray-300 dark:border-gray-600 bg-gray-50 dark:bg-gray-900 -mx-6 -mb-6 px-6 py-4 rounded-b-lg flex-wrap">
            <button
              type="button"
              onClick={() => navigate('/app/products/boms')}
              className="px-6 py-3 text-gray-700 dark:text-gray-200 bg-white dark:bg-gray-800 border border-gray-300 dark:border-gray-600 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900 focus:ring-2 focus:ring-gray-500 focus:ring-offset-2 font-medium"
            >
              <X className="inline h-5 w-5 mr-2" />
              Cancel
            </button>
            <button
              type="submit"
              disabled={loading}
              className="px-6 py-3 bg-blue-600 text-white rounded-lg hover:bg-blue-700 focus:ring-2 focus:ring-blue-500 focus:ring-offset-2 disabled:opacity-50 disabled:cursor-not-allowed font-medium shadow-lg"
            >
              <Save className="inline h-5 w-5 mr-2" />
              {loading ? 'Saving...' : isEdit ? 'Update BOM' : 'Create BOM'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

export default BOMForm;
