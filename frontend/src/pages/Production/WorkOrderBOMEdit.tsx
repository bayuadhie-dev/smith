import { useState, useEffect } from 'react';
import { reloadList, useItemsChanged } from '../../utils/itemsChanged';
import { parseDisplayNumber } from '../../utils/numberFormat'
import { useParams, useNavigate, Link } from 'react-router-dom';
import { ArrowLeftIcon, PlusIcon, TrashIcon, PencilIcon, ArrowPathIcon, CheckCircleIcon, ExclamationTriangleIcon } from '@heroicons/react/24/outline';
import axiosInstance from '../../utils/axiosConfig';
import { toast } from 'react-hot-toast';
import { confirmDialog } from '../../components/ui';
import NumberInput from '../../components/ui/NumberInput'

interface BOMItem {
  id: number;
  line_number: number;
  material_id: number | null;
  product_id: number | null;
  item_name: string;
  item_code: string;
  item_type: string;
  quantity_per_unit: number;
  quantity?: number; // For master BOM
  uom: string;
  scrap_percent: number;
  quantity_planned?: number;
  quantity_actual?: number;
  unit_cost: number;
  is_modified?: boolean;
  is_added?: boolean;
  modification_reason?: string;
  notes: string;
}

interface WorkOrder {
  id: number;
  wo_number: string;
  product_name: string;
  quantity: number;
  status: string;
}

interface CostSummary {
  total_cost_planned: number;
  total_cost_actual: number | null;
  variance: number | null;
  variance_percent: number | null;
  items_with_actual_cost: number;
  items_total: number;
}

interface Material {
  id: number;
  code: string;
  name: string;
  material_type: string;
  uom: string;
}

export default function WorkOrderBOMEdit() {
  const { id: workOrderId } = useParams();
  const navigate = useNavigate();
  
  const [workOrder, setWorkOrder] = useState<WorkOrder | null>(null);
  const [bomItems, setBomItems] = useState<BOMItem[]>([]);
  const [bomSource, setBomSource] = useState<string>('none');
  const [costSummary, setCostSummary] = useState<CostSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [materials, setMaterials] = useState<Material[]>([]);
  const [editingItem, setEditingItem] = useState<number | null>(null);
  const [showAddModal, setShowAddModal] = useState(false);
  
  // New item form
  const [newItem, setNewItem] = useState({
    material_id: '',
    item_name: '',
    item_code: '',
    item_type: '',
    quantity_per_unit: '',
    uom: 'kg',
    scrap_percent: '0',
    notes: '',
    modification_reason: ''
  });

  useEffect(() => {
    fetchData();
  }, [workOrderId]);

  // Items added while this form is open can be picked right away.
  useItemsChanged(() => reloadList('/api/materials?per_page=5000', (d) => setMaterials(d.materials || [])));

  const fetchData = async () => {
    try {
      setLoading(true);
      const [woRes, bomRes, matRes] = await Promise.all([
        axiosInstance.get(`/api/production/work-orders/${workOrderId}`),
        axiosInstance.get(`/api/production/work-orders/${workOrderId}/bom`),
        axiosInstance.get('/api/materials?per_page=5000')  // Get all materials
      ]);
      
      setWorkOrder(woRes.data.work_order);
      setBomSource(bomRes.data.source);
      setBomItems(bomRes.data.bom_items || []);
      setCostSummary(bomRes.data.cost_summary || null);
      setMaterials(matRes.data.materials || []);
    } catch (error) {
      console.error('Error fetching data:', error);
      toast.error('Gagal memuat data');
    } finally {
      setLoading(false);
    }
  };

  const handleCopyFromMaster = async () => {
    if (!(await confirmDialog('Copy BOM dari master ke SPK ini? BOM ini akan bisa diedit tanpa mengubah BOM master.'))) {
      return;
    }
    
    try {
      setSaving(true);
      await axiosInstance.post(`/api/production/work-orders/${workOrderId}/bom/copy-from-master`);
      toast.success('BOM berhasil di-copy dari master');
      fetchData();
    } catch (error: any) {
      toast.error(error.response?.data?.error || 'Gagal copy BOM');
    } finally {
      setSaving(false);
    }
  };

  const handleResetBOM = async () => {
    if (!(await confirmDialog('Reset BOM SPK? Semua perubahan akan dihapus dan bisa di-copy ulang dari master.'))) {
      return;
    }
    
    try {
      setSaving(true);
      await axiosInstance.post(`/api/production/work-orders/${workOrderId}/bom/reset`);
      toast.success('BOM SPK berhasil di-reset');
      fetchData();
    } catch (error: any) {
      toast.error(error.response?.data?.error || 'Gagal reset BOM');
    } finally {
      setSaving(false);
    }
  };

  const handleUpdateItem = async (itemId: number, updates: Partial<BOMItem>) => {
    try {
      setSaving(true);
      await axiosInstance.put(`/api/production/work-orders/${workOrderId}/bom/${itemId}`, updates);
      toast.success('Item berhasil diupdate (BOM master tidak berubah)');
      setEditingItem(null);
      fetchData();
    } catch (error: any) {
      toast.error(error.response?.data?.error || 'Gagal update item');
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteItem = async (itemId: number) => {
    if (!(await confirmDialog('Hapus item ini dari BOM SPK? BOM master tidak akan terpengaruh.'))) {
      return;
    }
    
    try {
      setSaving(true);
      await axiosInstance.delete(`/api/production/work-orders/${workOrderId}/bom/${itemId}`);
      toast.success('Item berhasil dihapus (BOM master tidak berubah)');
      fetchData();
    } catch (error: any) {
      toast.error(error.response?.data?.error || 'Gagal hapus item');
    } finally {
      setSaving(false);
    }
  };

  const handleAddItem = async () => {
    if (!newItem.item_name && !newItem.material_id) {
      toast.error('Pilih material atau isi nama item');
      return;
    }
    
    try {
      setSaving(true);
      await axiosInstance.post(`/api/production/work-orders/${workOrderId}/bom`, {
        material_id: newItem.material_id ? parseInt(newItem.material_id) : null,
        item_name: newItem.item_name,
        item_code: newItem.item_code,
        item_type: newItem.item_type,
        quantity_per_unit: parseFloat(newItem.quantity_per_unit) || 0,
        uom: newItem.uom,
        scrap_percent: parseFloat(newItem.scrap_percent) || 0,
        notes: newItem.notes,
        modification_reason: newItem.modification_reason || 'Ditambahkan manual'
      });
      toast.success('Item berhasil ditambahkan');
      setShowAddModal(false);
      setNewItem({
        material_id: '',
        item_name: '',
        item_code: '',
        item_type: '',
        quantity_per_unit: '',
        uom: 'kg',
        scrap_percent: '0',
        notes: '',
        modification_reason: ''
      });
      fetchData();
    } catch (error: any) {
      toast.error(error.response?.data?.error || 'Gagal tambah item');
    } finally {
      setSaving(false);
    }
  };

  const handleMaterialSelect = (materialId: string) => {
    const material = materials.find(m => m.id === parseInt(materialId));
    if (material) {
      setNewItem(prev => ({
        ...prev,
        material_id: materialId,
        item_name: material.name,
        item_code: material.code,
        item_type: material.material_type,
        uom: material.uom || 'kg'
      }));
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-blue-600"></div>
      </div>
    );
  }

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex items-center flex-wrap justify-between gap-3">
        <div className="flex items-center space-x-4">
          <Link
            to={`/app/production/work-orders/${workOrderId}`}
            className="p-2 hover:bg-gray-100 dark:hover:bg-gray-700 dark:bg-gray-800 rounded-lg"
          >
            <ArrowLeftIcon className="h-5 w-5" />
          </Link>
          <div>
            <div className="fn-label mb-1.5">PRODUKSI · SPK</div>
            <h1 className="text-[28px] font-semibold text-gray-900 dark:text-white tracking-tight leading-tight">Edit BOM SPK</h1>
            <p className="text-gray-600 dark:text-gray-300">{workOrder?.wo_number} - {workOrder?.product_name}</p>
          </div>
        </div>
        
        <div className="flex gap-2 flex-wrap">
          {bomSource === 'work_order' && (
            <button
              onClick={handleResetBOM}
              disabled={saving}
              className="px-4 py-2 border border-red-300 text-red-700 rounded-lg hover:bg-red-50 inline-flex items-center dark:text-red-300"
            >
              <ArrowPathIcon className="h-4 w-4 mr-2" />
              Reset ke Master
            </button>
          )}
          {bomSource === 'master_bom' && (
            <button
              onClick={handleCopyFromMaster}
              disabled={saving}
              className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 inline-flex items-center"
            >
              <CheckCircleIcon className="h-4 w-4 mr-2" />
              Copy BOM untuk Edit
            </button>
          )}
        </div>
      </div>

      {/* Info Box */}
      <div className={`border rounded-lg p-4 ${
        bomSource === 'work_order' ? 'bg-green-50 border-green-200 dark:bg-green-900/20 dark:border-green-800' : 
        bomSource === 'master_bom' ? 'bg-blue-50 border-blue-200 dark:bg-blue-900/20 dark:border-blue-800' : 
        'bg-yellow-50 border-yellow-200 dark:bg-yellow-900/20 dark:border-yellow-800'
      }`}>
        <div className="flex items-start gap-3">
          <ExclamationTriangleIcon className={`h-5 w-5 mt-0.5 ${
            bomSource === 'work_order' ? 'text-green-600 dark:text-green-400' : 
            bomSource === 'master_bom' ? 'text-blue-600 dark:text-blue-400' : 
            'text-yellow-600 dark:text-yellow-400'
          }`} />
          <div>
            {bomSource === 'work_order' && (
              <>
                <p className="font-medium text-green-800 dark:text-green-300">BOM SPK (Editable)</p>
                <p className="text-sm text-green-700 dark:text-green-300">
                  BOM ini adalah copy khusus untuk SPK ini. Perubahan <strong>TIDAK</strong> akan mempengaruhi BOM master.
                </p>
              </>
            )}
            {bomSource === 'master_bom' && (
              <>
                <p className="font-medium text-blue-800 dark:text-blue-300">BOM Master (Read-only)</p>
                <p className="text-sm text-blue-700 dark:text-blue-300">
                  Ini adalah BOM master. Klik "Copy BOM untuk Edit" untuk membuat copy yang bisa diedit tanpa mengubah master.
                </p>
              </>
            )}
            {bomSource === 'none' && (
              <>
                <p className="font-medium text-yellow-800 dark:text-yellow-300">Tidak Ada BOM</p>
                <p className="text-sm text-yellow-700 dark:text-yellow-300">
                  SPK ini tidak memiliki BOM. Anda bisa menambahkan item secara manual.
                </p>
              </>
            )}
          </div>
        </div>
      </div>

      {/* Cost Variance Summary - informasional (produksi pakai actual costing,
          selisih ini bukan jurnal GL, HPP sudah diposting pakai biaya
          aktual/FIFO riil di Shipping) */}
      {bomSource === 'work_order' && costSummary && (
        <div className="bg-white dark:bg-gray-800 shadow rounded-lg p-4">
          <h2 className="text-sm font-medium text-gray-500 dark:text-gray-400 mb-3">
            Ringkasan Biaya Material (Rencana vs Aktual)
          </h2>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div>
              <p className="text-xs text-gray-500 dark:text-gray-400">Biaya Rencana (BOM)</p>
              <p className="text-lg font-semibold text-gray-900 dark:text-white">
                Rp {costSummary.total_cost_planned.toLocaleString('id-ID')}
              </p>
            </div>
            <div>
              <p className="text-xs text-gray-500 dark:text-gray-400">Biaya Aktual</p>
              <p className="text-lg font-semibold text-gray-900 dark:text-white">
                {costSummary.total_cost_actual !== null
                  ? `Rp ${costSummary.total_cost_actual.toLocaleString('id-ID')}`
                  : '-'}
              </p>
            </div>
            <div>
              <p className="text-xs text-gray-500 dark:text-gray-400">Selisih</p>
              <p className={`text-lg font-semibold ${
                costSummary.variance === null ? 'text-gray-400' :
                costSummary.variance > 0 ? 'text-red-600 dark:text-red-400' : costSummary.variance < 0 ? 'text-green-600 dark:text-green-400' : 'text-gray-900 dark:text-white'
              }`}>
                {costSummary.variance !== null
                  ? `${costSummary.variance > 0 ? '+' : ''}Rp ${costSummary.variance.toLocaleString('id-ID')}`
                  : 'Belum ada input aktual'}
              </p>
            </div>
            <div>
              <p className="text-xs text-gray-500 dark:text-gray-400">% Selisih</p>
              <p className={`text-lg font-semibold ${
                costSummary.variance_percent === null ? 'text-gray-400' :
                costSummary.variance_percent > 0 ? 'text-red-600 dark:text-red-400' : costSummary.variance_percent < 0 ? 'text-green-600 dark:text-green-400' : 'text-gray-900 dark:text-white'
              }`}>
                {costSummary.variance_percent !== null ? `${costSummary.variance_percent > 0 ? '+' : ''}${costSummary.variance_percent}%` : '-'}
              </p>
            </div>
          </div>
          <p className="text-xs text-gray-400 mt-3">
            {costSummary.items_with_actual_cost} dari {costSummary.items_total} item sudah ada input aktual. Ringkasan ini informasional untuk kontrol produksi - tidak memengaruhi jurnal akuntansi (HPP sudah dicatat dari biaya aktual FIFO saat pengiriman).
          </p>
        </div>
      )}

      {/* BOM Items Table */}
      <div className="bg-white dark:bg-gray-800 shadow rounded-lg overflow-hidden">
        <div className="px-6 py-4 border-b flex justify-between items-center">
          <h2 className="text-lg font-medium text-gray-900 dark:text-white">
            Daftar Bahan Baku ({bomItems.length} items)
          </h2>
          {(bomSource === 'work_order' || bomSource === 'none') && (
            <button
              onClick={() => setShowAddModal(true)}
              className="px-3 py-1.5 bg-green-600 text-white rounded-lg hover:bg-green-700 inline-flex items-center text-sm"
            >
              <PlusIcon className="h-4 w-4 mr-1" />
              Tambah Item
            </button>
          )}
        </div>
        
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
            <thead className="bg-gray-50 dark:bg-gray-900">
              <tr>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">No</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Kode</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Nama Item</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Tipe</th>
                <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Qty/Unit</th>
                <th className="px-4 py-3 text-center text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">UOM</th>
                <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Qty Planned</th>
                <th className="px-4 py-3 text-center text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Status</th>
                {bomSource === 'work_order' && (
                  <th className="px-4 py-3 text-center text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Aksi</th>
                )}
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {bomItems.length === 0 ? (
                <tr>
                  <td colSpan={bomSource === 'work_order' ? 9 : 8} className="px-4 py-8 text-center text-gray-500 dark:text-gray-400">
                    Tidak ada item BOM
                  </td>
                </tr>
              ) : (
                bomItems.map((item, index) => (
                  <tr key={item.id} className={item.is_modified ? 'bg-yellow-50 dark:bg-yellow-900/20' : item.is_added ? 'bg-green-50 dark:bg-green-900/20' : ''}>
                    <td className="px-4 py-3 text-sm text-gray-900 dark:text-white">{index + 1}</td>
                    <td className="px-4 py-3 text-sm text-gray-600 dark:text-gray-300">{item.item_code || '-'}</td>
                    <td className="px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">{item.item_name}</td>
                    <td className="px-4 py-3 text-sm text-gray-600 dark:text-gray-300">{item.item_type || '-'}</td>
                    <td className="px-4 py-3 text-sm text-right">
                      {editingItem === item.id ? (
                        <NumberInput
                          defaultValue={item.quantity_per_unit || item.quantity}
                          className="w-24 px-2 py-1 border rounded text-right"
                          onBlur={(e) => handleUpdateItem(item.id, { 
                            quantity_per_unit: parseFloat(parseDisplayNumber(e.target.value)) || 0,
                            modification_reason: 'Qty diubah dari lapangan'
                          })}
                          decimals={10}
                        />
                      ) : (
                        <span>{(item.quantity_per_unit || item.quantity || 0).toFixed(4)}</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-sm text-center text-gray-600 dark:text-gray-300">{item.uom}</td>
                    <td className="px-4 py-3 text-sm text-right font-medium">
                      {item.quantity_planned ? item.quantity_planned.toFixed(2) : 
                       ((item.quantity_per_unit || item.quantity || 0) * (workOrder?.quantity || 0)).toFixed(2)}
                    </td>
                    <td className="px-4 py-3 text-center">
                      {item.is_added && (
                        <span className="px-2 py-1 text-xs bg-green-100 text-green-800 rounded-full dark:bg-green-900/30 dark:text-green-300">Ditambahkan</span>
                      )}
                      {item.is_modified && !item.is_added && (
                        <span className="px-2 py-1 text-xs bg-yellow-100 text-yellow-800 rounded-full dark:bg-yellow-900/30 dark:text-yellow-300">Diubah</span>
                      )}
                      {!item.is_modified && !item.is_added && bomSource === 'work_order' && (
                        <span className="px-2 py-1 text-xs bg-gray-100 dark:bg-gray-800 text-gray-600 dark:text-gray-300 rounded-full">Original</span>
                      )}
                    </td>
                    {bomSource === 'work_order' && (
                      <td className="px-4 py-3 text-center">
                        <div className="flex justify-center gap-1 flex-wrap">
                          <button
                            onClick={() => setEditingItem(editingItem === item.id ? null : item.id)}
                            className="p-1 text-blue-600 hover:bg-blue-50 rounded dark:text-blue-400"
                            title="Edit"
                          >
                            <PencilIcon className="h-4 w-4" />
                          </button>
                          <button
                            onClick={() => handleDeleteItem(item.id)}
                            className="p-1 text-red-600 hover:bg-red-50 rounded dark:text-red-400"
                            title="Hapus"
                          >
                            <TrashIcon className="h-4 w-4" />
                          </button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Add Item Modal */}
      {showAddModal && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4">
          <div className="bg-white dark:bg-gray-800 rounded-lg shadow-xl max-w-lg w-full mx-4 max-h-[90vh] overflow-y-auto">
            <div className="px-6 py-4 border-b">
              <h3 className="text-lg font-medium">Tambah Item BOM</h3>
            </div>
            <div className="px-6 py-4 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                  Pilih Material (opsional)
                </label>
                <select
                  value={newItem.material_id}
                  onChange={(e) => handleMaterialSelect(e.target.value)}
                  className="w-full px-3 py-2 border rounded-lg"
                >
                  <option value="">-- Pilih Material --</option>
                  {materials.map(m => (
                    <option key={m.id} value={m.id}>{m.code} - {m.name}</option>
                  ))}
                </select>
              </div>
              
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">Nama Item *</label>
                  <input
                    type="text"
                    value={newItem.item_name}
                    onChange={(e) => setNewItem(prev => ({ ...prev, item_name: e.target.value }))}
                    className="w-full px-3 py-2 border rounded-lg"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">Kode</label>
                  <input
                    type="text"
                    value={newItem.item_code}
                    onChange={(e) => setNewItem(prev => ({ ...prev, item_code: e.target.value }))}
                    className="w-full px-3 py-2 border rounded-lg"
                  />
                </div>
              </div>
              
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">Qty per Unit *</label>
                  <NumberInput
                    value={newItem.quantity_per_unit}
                    onChange={(e) => setNewItem(prev => ({ ...prev, quantity_per_unit: e.target.value }))}
                    className="w-full px-3 py-2 border rounded-lg"
                    step="0.0001"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">UOM</label>
                  <select
                    value={newItem.uom}
                    onChange={(e) => setNewItem(prev => ({ ...prev, uom: e.target.value }))}
                    className="w-full px-3 py-2 border rounded-lg"
                  >
                    <option value="kg">kg</option>
                    <option value="g">g</option>
                    <option value="pcs">pcs</option>
                    <option value="m">m</option>
                    <option value="roll">roll</option>
                    <option value="liter">liter</option>
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">Tipe</label>
                  <select
                    value={newItem.item_type}
                    onChange={(e) => setNewItem(prev => ({ ...prev, item_type: e.target.value }))}
                    className="w-full px-3 py-2 border rounded-lg"
                  >
                    <option value="">-- Pilih --</option>
                    <option value="kain">Kain</option>
                    <option value="ingredient">Ingredient</option>
                    <option value="packaging">Packaging</option>
                    <option value="stiker">Stiker</option>
                    <option value="other">Lainnya</option>
                  </select>
                </div>
              </div>
              
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">Alasan Penambahan</label>
                <input
                  type="text"
                  value={newItem.modification_reason}
                  onChange={(e) => setNewItem(prev => ({ ...prev, modification_reason: e.target.value }))}
                  className="w-full px-3 py-2 border rounded-lg"
                  placeholder="Contoh: Pengganti material yang habis"
                />
              </div>
            </div>
            <div className="px-6 py-4 border-t flex justify-end gap-3 flex-wrap">
              <button
                onClick={() => setShowAddModal(false)}
                className="px-4 py-2 border rounded-lg hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900"
              >
                Batal
              </button>
              <button
                onClick={handleAddItem}
                disabled={saving}
                className="px-4 py-2 bg-green-600 text-white rounded-lg hover:bg-green-700"
              >
                {saving ? 'Menyimpan...' : 'Tambah Item'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
