import React, { useEffect, useState } from 'react';
import axiosInstance from '../../utils/axiosConfig';
import toast from 'react-hot-toast';

interface CompetingOrder {
  order_id: number;
  order_number: string;
  customer_name: string | null;
  quantity: number;
}

interface AtpPreviewItem {
  product_id: number;
  product_name: string | null;
  required: number;
  on_hand: number;
  committed_elsewhere: number;
  free_to_promise: number;
  available: boolean;
  shortage: number;
  competing_orders: CompetingOrder[];
}

interface Props {
  orderId: number | string;
  orderNumber: string;
  itemCount: number;
  onClose: () => void;
  onSuccess: () => void;
}

const angka = (v: number) => v.toLocaleString('id-ID');

// Approving an order only moves it to 'confirmed'. It used to create work
// orders in the same click, which blocked orders for goods that already exist
// (no BOM) and produced old-style work orders next to the ones PPIC issues per
// batch. Production now starts only from Produksi > Rencana Bulanan.
const ApproveSalesOrderModal: React.FC<Props> = ({ orderId, orderNumber, itemCount, onClose, onSuccess }) => {
  const [isConfirming, setIsConfirming] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [atpPreview, setAtpPreview] = useState<AtpPreviewItem[] | null>(null);

  // Informational only: shows stock already promised to other open orders.
  useEffect(() => {
    axiosInstance
      .get(`/api/sales/orders/${orderId}/atp-preview`)
      .then((res) => setAtpPreview(res.data.items || []))
      .catch(() => setAtpPreview(null));
  }, [orderId]);

  const shortItems = (atpPreview || []).filter((i) => !i.available);

  const handleConfirm = async () => {
    setIsConfirming(true);
    setConfirmError(null);
    try {
      await axiosInstance.put(`/api/sales/orders/${orderId}/confirm`);
      toast.success(`${orderNumber} disetujui`);
      onSuccess();
      onClose();
    } catch (err: any) {
      setConfirmError(err.response?.data?.error || 'Gagal menyetujui Sales Order');
      setIsConfirming(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4">
      <div className="bg-white dark:bg-gray-800 rounded-lg shadow-xl max-w-lg w-full p-6 max-h-[90vh] overflow-y-auto">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-2">Setujui Sales Order</h3>
        <p className="text-sm text-gray-600 dark:text-gray-300 mb-4">
          <strong>{orderNumber}</strong> ({itemCount} barang) akan berstatus Dikonfirmasi dan bisa dibuatkan
          faktur atau surat jalan. SPK tidak ikut dibuat. Kalau barangnya perlu diproduksi, centang
          Untuk produksi di pesanan ini supaya PPIC bisa mengambilnya di Rencana Bulanan.
        </p>
        {confirmError && (
          <div className="mb-4 text-sm text-red-600 bg-red-50 dark:bg-red-900/20 p-3 rounded dark:text-red-400">
            {confirmError}
          </div>
        )}
        {shortItems.length > 0 && (
          <div className="mb-4 text-sm text-amber-700 bg-amber-50 dark:bg-amber-900/20 p-3 rounded dark:text-amber-300">
            <p className="font-medium mb-1">Stok belum cukup, SO tetap bisa disetujui:</p>
            <ul className="list-disc list-inside space-y-1">
              {shortItems.map((it) => (
                <li key={it.product_id}>
                  {it.product_name}: butuh {angka(it.required)}, sisa bisa dijanjikan {angka(it.free_to_promise)} (stok{' '}
                  {angka(it.on_hand)}
                  {it.committed_elsewhere > 0 && `, sudah dijanjikan ${angka(it.committed_elsewhere)} ke SO lain`})
                  {it.competing_orders.length > 0 && (
                    <ul className="list-[circle] list-inside ml-4 text-xs">
                      {it.competing_orders.map((c) => (
                        <li key={c.order_id}>
                          {c.order_number} ({c.customer_name || 'tanpa nama pelanggan'}): {angka(c.quantity)}
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}
        <div className="flex justify-end gap-2 flex-wrap">
          <button className="btn-outline" onClick={onClose} disabled={isConfirming}>Batal</button>
          <button className="btn-primary" onClick={handleConfirm} disabled={isConfirming}>
            {isConfirming ? 'Memproses...' : 'Ya, Setujui'}
          </button>
        </div>
      </div>
    </div>
  );
};

export default ApproveSalesOrderModal;
