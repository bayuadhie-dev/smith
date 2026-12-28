import React, { useState, useEffect } from 'react';
import { reloadList, useItemsChanged } from '../utils/itemsChanged';
import { useLanguage } from '../contexts/LanguageContext';
import axiosInstance from '../utils/axiosConfig';
import Plus from 'lucide-react/dist/esm/icons/plus'
import Save from 'lucide-react/dist/esm/icons/save'
import Trash2 from 'lucide-react/dist/esm/icons/trash-2'
import X from 'lucide-react/dist/esm/icons/x'
import AccountSlotSelector from './Finance/AccountSlotSelector';
import NumberInput from './ui/NumberInput'
import { showError } from './ui'
import { useUomOptions } from '../hooks/useUomOptions'
import SearchableSelect from './SearchableSelect'

interface Machine {
  id: number;
  code: string;
  name: string;
  machine_type: string;
  status: string;
}
/** Barang jadi, WIP, premix, waste: jenisnya menentukan gudang dan modul yang memakainya. */
const JENIS: [string, string][] = [['finished_goods', 'Barang jadi'], ['wip', 'WIP (setengah jadi)'], ['premix', 'Premix'], ['waste', 'Waste']];

interface ProductNew {
  id?: number;
  material_type?: string;
  primary_uom?: string;
  kode_produk: string;
  nama_produk: string;
  gramasi?: number;
  cd?: number;
  md?: number;
  sheet_per_pack?: number;
  pack_per_karton?: number;
  berat_kering?: number;
  ratio?: number;
  ingredient?: number;
  ukuran_batch_vol?: number;
  ukuran_batch_ctn?: number;
  spunlace?: string;
  rayon?: number;
  polyester?: number;
  es?: number;
  slitting_cm?: number;
  lebar_mr_net_cm?: number;
  lebar_mr_gross_cm?: number;
  keterangan_slitting?: string;
  no_mesin_epd?: string;
  speed_epd_pack_menit?: number;
  meter_kain?: number;
  kg_kain?: number;
  kebutuhan_rayon_kg?: number;
  kebutuhan_polyester_kg?: number;
  kebutuhan_es_kg?: number;
  process_produksi?: string;
  kode_jumbo_roll?: string;
  nama_jumbo_roll?: string;
  kode_main_roll?: string;
  ingredient_product_id?: number | null;
  wip_product_id?: number | null;
  wipc_product_id?: number | null;
  wipp_product_id?: number | null;
  waste_product_id?: number | null;
  nama_main_roll?: string;
  kapasitas_mixing_kg?: number;
  actual_mixing_kg?: number;
  dosing_kg?: number;
  is_active?: boolean;
  version?: number;
  notes?: string;
}

interface ProductFormNewProps {
  product?: ProductNew;
  onSave: (product: ProductNew) => void;
  onCancel: () => void;
}

const ACCOUNT_PREFERENCE_SLOTS: { key: string; label: string }[] = [
  { key: 'akun_persediaan_id', label: 'Akun Persediaan' },
  { key: 'akun_penjualan_id', label: 'Akun Penjualan' },
  { key: 'akun_retur_penjualan_id', label: 'Akun Retur Penjualan' },
  { key: 'akun_diskon_penjualan_id', label: 'Akun Diskon Penjualan' },
  { key: 'akun_barang_terkirim_id', label: 'Akun Barang Terkirim' },
  { key: 'akun_hpp_id', label: 'Akun HPP' },
  { key: 'akun_retur_pembelian_id', label: 'Akun Retur Pembelian' },
  { key: 'akun_beban_id', label: 'Akun Beban' },
  { key: 'akun_pembelian_belum_tertagih_id', label: 'Akun Pembelian Belum Tertagih' },
];

const ProductFormNew: React.FC<ProductFormNewProps> = ({ product, onSave, onCancel }) => {
  const { t } = useLanguage();

  const [formData, setFormData] = useState<ProductNew>({
    kode_produk: '',
    nama_produk: '',
    material_type: 'finished_goods',
    primary_uom: '',
    gramasi: undefined,
    cd: undefined,
    md: undefined,
    sheet_per_pack: undefined,
    pack_per_karton: undefined,
    berat_kering: undefined,
    ratio: undefined,
    ingredient: undefined,
    ukuran_batch_vol: undefined,
    ukuran_batch_ctn: undefined,
    spunlace: '',
    rayon: undefined,
    polyester: undefined,
    es: undefined,
    slitting_cm: undefined,
    lebar_mr_net_cm: undefined,
    lebar_mr_gross_cm: undefined,
    keterangan_slitting: '',
    no_mesin_epd: '',
    speed_epd_pack_menit: undefined,
    meter_kain: undefined,
    kg_kain: undefined,
    kebutuhan_rayon_kg: undefined,
    kebutuhan_polyester_kg: undefined,
    kebutuhan_es_kg: undefined,
    process_produksi: '',
    kode_jumbo_roll: '',
    nama_jumbo_roll: '',
    kode_main_roll: '',
    ingredient_product_id: null,
    wip_product_id: null,
    wipc_product_id: null,
    wipp_product_id: null,
    waste_product_id: null,
    nama_main_roll: '',
    kapasitas_mixing_kg: undefined,
    actual_mixing_kg: undefined,
    dosing_kg: undefined,
    is_active: true,
    version: 0,
    notes: '',
    ...product
  });

  const uomOptions = useUomOptions(formData.primary_uom);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [machines, setMachines] = useState<Machine[]>([]);
  const [loadingMachines, setLoadingMachines] = useState(false);

  const [allProducts, setAllProducts] = useState<{ id: number; name: string }[]>([]);
  useEffect(() => {
    axiosInstance.get('/api/products-new/', { params: { per_page: 2000 } })
      .then((r) => setAllProducts((r.data?.products || []).map((x: any) => ({ id: x.id, name: `${x.kode_produk} - ${x.nama_produk}` }))))
      .catch(() => setAllProducts([]));
  }, []);

  useItemsChanged(() => reloadList('/api/products-new/?per_page=2000', (d) => setAllProducts((d.products || []).map((x: any) => ({ id: x.id, name: `${x.kode_produk} - ${x.nama_produk}` })))));

  // Fetch machines for dropdown
  useEffect(() => {
    const fetchMachines = async () => {
      try {
        setLoadingMachines(true);
        const response = await axiosInstance.get('/api/production/machines');
        setMachines(response.data?.machines || []);
      } catch (error) {
        console.error('Failed to fetch machines:', error);
      } finally {
        setLoadingMachines(false);
      }
    };
    fetchMachines();
  }, []);

  const handleInputChange = (field: string, value: string | number | boolean | undefined) => {
    setFormData(prev => ({
      ...prev,
      [field]: value
    }));
    
    // Clear error for this field
    if (errors[field]) {
      setErrors(prev => ({
        ...prev,
        [field]: ''
      }));
    }
  };

  const validateForm = (): boolean => {
    const newErrors: Record<string, string> = {};

    if (!formData.kode_produk.trim()) {
      newErrors.kode_produk = 'Kode Produk harus diisi';
    }

    if (!formData.nama_produk.trim()) {
      newErrors.nama_produk = 'Nama Produk harus diisi';
    }

    if (!product && !formData.primary_uom) {
      newErrors.primary_uom = 'Satuan harus dipilih';
    }

    // Validate material composition totals
    const rayon = formData.rayon || 0;
    const polyester = formData.polyester || 0;
    const es = formData.es || 0;
    const totalComposition = rayon + polyester + es;

    if (totalComposition > 0 && Math.abs(totalComposition - 100) > 0.1) {
      newErrors.composition = 'Total komposisi material harus 100%';
    }

    setErrors(newErrors);
    // The form is long: the message next to the field may be off screen.
    const pesan = Object.values(newErrors);
    if (pesan.length) showError(`Belum disimpan. ${pesan.join('. ')}`);
    return Object.keys(newErrors).length === 0;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    
    if (!validateForm()) {
      return;
    }

    setIsSubmitting(true);
    try {
      await onSave(formData);
    } catch (error) {
      console.error('Error saving product:', error);
    } finally {
      setIsSubmitting(false);
    }
  };

  // Common spunlace options
  const spunlaceOptions = [
    'FN 40-25 D',
    'FN 45-76 H', 
    'SFBR 50-60',
    'FN 70-6H',
    'Other'
  ];

  // Common process options
  const processOptions = [
    'SPUNLACE-SLITTING-EPD-PACKING',
    'SPUNLACE-SLITTING-CUTTING-PACKING',
    'SPUNLACE-CUTTING-PACKING',
    'Other'
  ];

  return (
    <div className="mx-auto w-full max-w-6xl p-4">
      <div className="fn-card-xl w-full">
        {/* Header */}
        <div className="border-b px-6 py-4 flex items-center justify-between">
          <h2 className="text-xl font-semibold text-gray-900 dark:text-white">
            {product ? 'Edit Produk' : 'Tambah Produk Baru'}
          </h2>
          <button
            type="button"
            aria-label="Tutup"
            onClick={onCancel}
            className="text-gray-400 hover:text-gray-600 dark:text-gray-300 transition-colors dark:hover:text-white"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Form */}
        <form onSubmit={handleSubmit} className="p-6">
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
            
            {/* Basic Information */}
            <div className="space-y-4">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white border-b pb-2">
                Informasi Dasar
              </h3>
              
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Kode Produk *
                </label>
                <input
                  type="text"
                  value={formData.kode_produk}
                  disabled={!!product}
                  onChange={(e) => handleInputChange('kode_produk', e.target.value)}
                  className={`w-full px-3 py-2 border rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500 ${
                    errors.kode_produk ? 'border-red-500' : 'border-gray-300 dark:border-gray-600'
                  }`}
                  placeholder="Contoh: 4020701001"
                />
                {errors.kode_produk && (
                  <p className="text-red-500 text-sm mt-1">{errors.kode_produk}</p>
                )}
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Nama Produk *
                </label>
                <input
                  type="text"
                  value={formData.nama_produk}
                  onChange={(e) => handleInputChange('nama_produk', e.target.value)}
                  className={`w-full px-3 py-2 border rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500 ${
                    errors.nama_produk ? 'border-red-500' : 'border-gray-300 dark:border-gray-600'
                  }`}
                  placeholder="Contoh: ANDALAN 10S @72"
                />
                {errors.nama_produk && (
                  <p className="text-red-500 text-sm mt-1">{errors.nama_produk}</p>
                )}
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="jenis-produk" className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">Jenis *</label>
                  <select id="jenis-produk" className="input-field" value={formData.material_type || ''} disabled={!!product}
                    onChange={(e) => handleInputChange('material_type', e.target.value)}>
                    {product && !JENIS.some(([v]) => v === formData.material_type) && <option value={formData.material_type || ''}>{formData.material_type || '-'}</option>}
                    {JENIS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                  </select>
                </div>
                <div>
                  <label htmlFor="satuan-produk" className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">Satuan *</label>
                  <select id="satuan-produk" className="input-field" value={formData.primary_uom || ''} disabled={!!product}
                    onChange={(e) => handleInputChange('primary_uom', e.target.value)}>
                    <option value="">Pilih satuan</option>
                    {uomOptions.map((u) => <option key={u} value={u}>{u}</option>)}
                  </select>
                  {errors.primary_uom && <p className="text-red-500 text-sm mt-1">{errors.primary_uom}</p>}
                </div>
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Status Aktif
                </label>
                <select
                  value={formData.is_active ? 'true' : 'false'}
                  onChange={(e) => handleInputChange('is_active', e.target.value === 'true')}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  <option value="true">Aktif</option>
                  <option value="false">Tidak Aktif</option>
                </select>
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Catatan
                </label>
                <textarea
                  value={formData.notes || ''}
                  onChange={(e) => handleInputChange('notes', e.target.value)}
                  rows={3}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Catatan tambahan..."
                />
              </div>
            </div>

            {/* Specifications */}
            <div className="space-y-4">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white border-b pb-2">
                Spesifikasi
              </h3>
              
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Gramasi (GSM)
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.gramasi || ''}
                  onChange={(e) => handleInputChange('gramasi', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 40"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  CD (Lebar Kain - mm)
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.cd || ''}
                  onChange={(e) => handleInputChange('cd', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 150"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  MD (Panjang Kain - mm)
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.md || ''}
                  onChange={(e) => handleInputChange('md', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 200"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Berat Kering (g/pack)
                </label>
                <NumberInput
                  step="0.01"
                  value={formData.berat_kering || ''}
                  onChange={(e) => handleInputChange('berat_kering', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 0.864"
                />
              </div>
            </div>

            {/* Packaging */}
            <div className="space-y-4">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white border-b pb-2">
                Kemasan
              </h3>
              
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Sheet per Pack
                </label>
                <NumberInput
                  value={formData.sheet_per_pack || ''}
                  onChange={(e) => handleInputChange('sheet_per_pack', parseInt(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 10"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Pack per Karton
                </label>
                <NumberInput
                  value={formData.pack_per_karton || ''}
                  onChange={(e) => handleInputChange('pack_per_karton', parseInt(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 72"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Volume per Batch
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.ukuran_batch_vol || ''}
                  onChange={(e) => handleInputChange('ukuran_batch_vol', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 712.8"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Karton per Batch
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.ukuran_batch_ctn || ''}
                  onChange={(e) => handleInputChange('ukuran_batch_ctn', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 300"
                />
              </div>
            </div>

            {/* Material Composition */}
            <div className="space-y-4">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white border-b pb-2">
                Komposisi Material
              </h3>
              
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Jenis Spunlace
                </label>
                <select
                  value={formData.spunlace || ''}
                  onChange={(e) => handleInputChange('spunlace', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  <option value="">Pilih Jenis Spunlace</option>
                  {spunlaceOptions.map(option => (
                    <option key={option} value={option}>{option}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Rayon (%)
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.rayon || ''}
                  onChange={(e) => handleInputChange('rayon', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 50"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Polyester (%)
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.polyester || ''}
                  onChange={(e) => handleInputChange('polyester', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 50"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  ES (%)
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.es || ''}
                  onChange={(e) => handleInputChange('es', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 0"
                />
              </div>

              {errors.composition && (
                <p className="text-red-500 text-sm">{errors.composition}</p>
              )}
            </div>

            {/* Production Process */}
            <div className="space-y-4">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white border-b pb-2">
                Proses Produksi
              </h3>
              
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Slitting (cm)
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.slitting_cm || ''}
                  onChange={(e) => handleInputChange('slitting_cm', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 30"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Lebar MR Nett (cm)
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.lebar_mr_net_cm || ''}
                  onChange={(e) => handleInputChange('lebar_mr_net_cm', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 150"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Lebar MR Gross (cm)
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.lebar_mr_gross_cm || ''}
                  onChange={(e) => handleInputChange('lebar_mr_gross_cm', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 160"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Keterangan Slitting
                </label>
                <input
                  type="text"
                  value={formData.keterangan_slitting || ''}
                  onChange={(e) => handleInputChange('keterangan_slitting', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 5 REPEAT"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  No. Mesin EPD
                </label>
                <select
                  value={formData.no_mesin_epd || ''}
                  onChange={(e) => handleInputChange('no_mesin_epd', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  disabled={loadingMachines}
                >
                  <option value="">-- Pilih Mesin --</option>
                  {machines
                    .filter(m => m.status === 'active' || m.status === 'running' || m.status === 'idle')
                    .map(machine => (
                      <option key={machine.id} value={machine.code}>
                        {machine.code} - {machine.name}
                      </option>
                    ))
                  }
                </select>
                {loadingMachines && (
                  <p className="text-xs text-gray-500 dark:text-gray-400 mt-1">Loading machines...</p>
                )}
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Speed EPD (pack/menit)
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.speed_epd_pack_menit || ''}
                  onChange={(e) => handleInputChange('speed_epd_pack_menit', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 60"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Process Produksi
                </label>
                <select
                  value={formData.process_produksi || ''}
                  onChange={(e) => handleInputChange('process_produksi', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  <option value="">Pilih Process Produksi</option>
                  {processOptions.map(option => (
                    <option key={option} value={option}>{option}</option>
                  ))}
                </select>
              </div>
            </div>

            {/* Material Requirements */}
            <div className="space-y-4">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white border-b pb-2">
                Kebutuhan Material
              </h3>
              
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Meter Kain
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.meter_kain || ''}
                  onChange={(e) => handleInputChange('meter_kain', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 14.4"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  KG Kain
                </label>
                <NumberInput
                  step="0.001"
                  value={formData.kg_kain || ''}
                  onChange={(e) => handleInputChange('kg_kain', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 0.922"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Kebutuhan Rayon (kg)
                </label>
                <NumberInput
                  step="0.001"
                  value={formData.kebutuhan_rayon_kg || ''}
                  onChange={(e) => handleInputChange('kebutuhan_rayon_kg', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 0.507"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Kebutuhan Polyester (kg)
                </label>
                <NumberInput
                  step="0.001"
                  value={formData.kebutuhan_polyester_kg || ''}
                  onChange={(e) => handleInputChange('kebutuhan_polyester_kg', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 0.461"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Kebutuhan ES (kg)
                </label>
                <NumberInput
                  step="0.001"
                  value={formData.kebutuhan_es_kg || ''}
                  onChange={(e) => handleInputChange('kebutuhan_es_kg', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 0"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Ratio (mm)
                </label>
                <NumberInput
                  step="0.01"
                  value={formData.ratio || ''}
                  onChange={(e) => handleInputChange('ratio', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 2.75"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Ingredient (mm)
                </label>
                <NumberInput
                  step="0.01"
                  value={formData.ingredient || ''}
                  onChange={(e) => handleInputChange('ingredient', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 2.376"
                />
              </div>
            </div>

            {/* Roll Information */}
            <div className="space-y-4">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white border-b pb-2">
                Informasi Roll
              </h3>
              
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Kode Jumbo Roll
                </label>
                <input
                  type="text"
                  value={formData.kode_jumbo_roll || ''}
                  onChange={(e) => handleInputChange('kode_jumbo_roll', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 3020201002"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Nama Jumbo Roll
                </label>
                <input
                  type="text"
                  value={formData.nama_jumbo_roll || ''}
                  onChange={(e) => handleInputChange('nama_jumbo_roll', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: JR FN 45-76 H 50% R/50%P 30 CM"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Kode Main Roll
                </label>
                <input
                  type="text"
                  value={formData.kode_main_roll || ''}
                  onChange={(e) => handleInputChange('kode_main_roll', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 3010302001"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Nama Main Roll
                </label>
                <input
                  type="text"
                  value={formData.nama_main_roll || ''}
                  onChange={(e) => handleInputChange('nama_main_roll', e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: MR FN 40-25 D 50%R/50%P 160 CM"
                />
              </div>
            </div>

            {/* Paket pengerjaan: Ingredient, WIP, WASTE */}
            <div className="space-y-4">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white border-b pb-2">
                Paket Pengerjaan (Ingredient, WIP, Waste)
              </h3>
              <p className="text-xs text-gray-500 dark:text-gray-400">Produk pasangan untuk FG ini. Dipakai saat membuat SPK Ingredient, WIP (WIPC = Cutting, WIPP = Perforating), dan Waste.</p>
              {([
                ['ingredient_product_id', 'Produk Ingredient'],
                ['wip_product_id', 'Produk WIP'],
                ['wipc_product_id', 'Produk WIPC (Cutting)'],
                ['wipp_product_id', 'Produk WIPP (Perforating)'],
                ['waste_product_id', 'Produk Waste'],
              ] as const).map(([field, label]) => (
                <div key={field}>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">{label}</label>
                  <SearchableSelect
                    options={allProducts}
                    value={(formData as any)[field] ?? null}
                    onChange={(v) => handleInputChange(field, v ? Number(v) : null as any)}
                    placeholder="Tidak ada"
                    className="w-full"
                  />
                </div>
              ))}
            </div>

            {/* Mixing Process */}
            <div className="space-y-4">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white border-b pb-2">
                Proses Mixing
              </h3>
              
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Kapasitas Mixing (kg)
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.kapasitas_mixing_kg || ''}
                  onChange={(e) => handleInputChange('kapasitas_mixing_kg', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 2060"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Actual Mixing (kg)
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.actual_mixing_kg || ''}
                  onChange={(e) => handleInputChange('actual_mixing_kg', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 1930"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Dosing (kg)
                </label>
                <NumberInput
                  step="0.1"
                  value={formData.dosing_kg || ''}
                  onChange={(e) => handleInputChange('dosing_kg', parseFloat(e.target.value) || undefined)}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Contoh: 900"
                />
              </div>
            </div>
          </div>

          {/* Account Preferences (9-slot GL account overrides for this item) */}
          <div className="space-y-4 mt-8">
            <h3 className="text-lg font-medium text-gray-900 dark:text-white border-b pb-2">
              Preferensi Akun
            </h3>
            <p className="text-sm text-gray-500 dark:text-gray-400">
              Kosongkan untuk memakai default dari kategori atau pengaturan global.
              Lihat Settings &gt; Preferensi Akun untuk pengaturan massal per kategori.
            </p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {ACCOUNT_PREFERENCE_SLOTS.map((slot) => (
                <AccountSlotSelector
                  key={slot.key}
                  label={slot.label}
                  slot={slot.key}
                  value={(formData as any)[slot.key] ?? null}
                  onChange={(accountId) => handleInputChange(slot.key, accountId ?? undefined)}
                />
              ))}
            </div>
          </div>

          {/* Form Actions */}
          <div className="mt-8 flex justify-end space-x-3 border-t pt-6 flex-wrap">
            <button
              type="button"
              onClick={onCancel}
              className="px-4 py-2 text-gray-700 dark:text-gray-200 bg-gray-100 dark:bg-gray-800 hover:bg-gray-200 dark:bg-gray-700 rounded-md transition-colors dark:hover:bg-gray-600"
            >
              Batal
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="px-4 py-2 bg-blue-600 text-white rounded-md hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors flex items-center space-x-2"
            >
              <Save className="w-4 h-4" />
              <span>{isSubmitting ? 'Menyimpan...' : 'Simpan'}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

export default ProductFormNew;
