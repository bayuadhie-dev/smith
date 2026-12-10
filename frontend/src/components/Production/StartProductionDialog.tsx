import React, { useState } from 'react';
import {
  ExclamationTriangleIcon,
  CheckCircleIcon,
  XMarkIcon,
  PlayIcon
} from '@heroicons/react/24/outline';
import axiosInstance from '../../utils/axiosConfig';
import MaterialAvailabilityCheck from './MaterialAvailabilityCheck';

interface Props {
  workOrderId: number;
  woNumber: string;
  isOpen: boolean;
  onClose: () => void;
  onSuccess: () => void;
}

const StartProductionDialog: React.FC<Props> = ({ 
  workOrderId, 
  woNumber, 
  isOpen, 
  onClose, 
  onSuccess 
}) => {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [materialAvailable, setMaterialAvailable] = useState(false);

  const handleStartProduction = async () => {
    setLoading(true);
    setError(null);

    try {
      const res = await axiosInstance.put(`/api/production/work-orders/${workOrderId}/status`, {
        status: 'in_progress',
      });

      if (res.data.integration_results?.material_deduction) {
        const deduction = res.data.integration_results.material_deduction;
        if (!deduction.success) {
          setError(deduction.message);
          setLoading(false);
          return;
        }
      }

      onSuccess();
      onClose();
    } catch (err: any) {
      const errorMsg = err.response?.data?.error || err.response?.data?.details?.message || 'Failed to start production';
      setError(errorMsg);
    } finally {
      setLoading(false);
    }
  };

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4">
      <div className="bg-white dark:bg-gray-800 rounded-xl shadow-2xl max-w-2xl w-full mx-4 max-h-[90vh] overflow-y-auto">
        {/* Header */}
        <div className="flex items-center justify-between p-6 border-b border-slate-200 dark:border-slate-700">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-blue-100 rounded-full dark:bg-blue-900/30">
              <PlayIcon className="h-6 w-6 text-blue-600 dark:text-blue-400" />
            </div>
            <div>
              <h2 className="text-xl font-bold text-slate-800 dark:text-slate-100">Start Production</h2>
              <p className="text-sm text-slate-500 dark:text-slate-400">WO: {woNumber}</p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-2 hover:bg-slate-100 rounded-lg transition-colors dark:hover:bg-slate-800"
          >
            <XMarkIcon className="h-6 w-6 text-slate-600 dark:text-slate-300" />
          </button>
        </div>

        {/* Content */}
        <div className="p-6 space-y-6">
          {/* Material Availability Check */}
          <div>
            <h3 className="text-sm font-semibold text-slate-700 mb-3 dark:text-slate-200">Material Availability</h3>
            <MaterialAvailabilityCheck
              workOrderId={workOrderId}
              onAvailabilityChange={setMaterialAvailable}
            />
          </div>

          {/* Bahan TIDAK dipotong dari sini. */}
          <div className="bg-slate-50 rounded-lg p-4 dark:bg-slate-900">
            <p className="font-medium text-slate-800 dark:text-slate-100">Bahan tidak dipotong dari sini</p>
            <p className="text-sm text-slate-600 mt-1 dark:text-slate-300">
              Memulai SPK tidak mengurangi stok gudang. Bahannya diminta lewat Permintaan Barang,
              diserahkan gudang lewat Kirim Barang ke Area Produksi, lalu produksi mencatat
              Pemakaian Barang atas yang benar-benar dipakai — di situlah stok berkurang dan
              jurnalnya terbentuk.
            </p>
          </div>

          {/* Warning */}
          {!materialAvailable && (
            <div className="bg-yellow-50 border border-yellow-200 rounded-lg p-4 dark:bg-yellow-900/20 dark:border-yellow-800">
              <div className="flex items-start gap-3">
                <ExclamationTriangleIcon className="h-5 w-5 text-yellow-600 mt-0.5 dark:text-yellow-400" />
                <div>
                  <p className="font-medium text-yellow-800 dark:text-yellow-300">Bahan belum cukup di gudang</p>
                  <p className="text-sm text-yellow-700 mt-1 dark:text-yellow-300">
                    Sebagian bahan belum cukup menurut BOM. SPK tetap boleh dimulai — yang
                    menentukan bisa jalan atau tidak adalah bahan yang sudah ada di Area Produksi.
                  </p>
                </div>
              </div>
            </div>
          )}

          {/* Success Info */}
          {materialAvailable && (
            <div className="bg-green-50 border border-green-200 rounded-lg p-4 dark:bg-green-900/20 dark:border-green-800">
              <div className="flex items-start gap-3">
                <CheckCircleIcon className="h-5 w-5 text-green-600 mt-0.5 dark:text-green-400" />
                <div>
                  <p className="font-medium text-green-800 dark:text-green-300">Ready to Start</p>
                  <p className="text-sm text-green-700 mt-1 dark:text-green-300">
                    Bahan menurut BOM tersedia di gudang. Pastikan yang dibutuhkan sudah diserahkan
                    ke Area Produksi sebelum dipakai.
                  </p>
                </div>
              </div>
            </div>
          )}

          {/* Error Message */}
          {error && (
            <div className="bg-red-50 border border-red-200 rounded-lg p-4 dark:bg-red-900/20 dark:border-red-800">
              <div className="flex items-start gap-3">
                <ExclamationTriangleIcon className="h-5 w-5 text-red-600 mt-0.5 dark:text-red-400" />
                <div>
                  <p className="font-medium text-red-800 dark:text-red-300">Error</p>
                  <p className="text-sm text-red-700 mt-1 dark:text-red-300">{error}</p>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-3 p-6 border-t border-slate-200 bg-slate-50 dark:bg-slate-900 dark:border-slate-700 flex-wrap">
          <button
            onClick={onClose}
            className="px-4 py-2 text-slate-700 hover:bg-slate-200 rounded-lg transition-colors dark:hover:bg-slate-600 dark:text-slate-200"
            disabled={loading}
          >
            Cancel
          </button>
          <button
            onClick={handleStartProduction}
            disabled={loading}
            className={`px-6 py-2 rounded-lg font-medium transition-colors flex items-center gap-2 ${
              loading
                ? 'bg-slate-300 text-slate-500 cursor-not-allowed dark:text-slate-400 dark:bg-slate-600'
                : 'bg-blue-600 text-white hover:bg-blue-700'
            }`}
          >
            {loading ? (
              <>
                <svg className="animate-spin h-5 w-5" viewBox="0 0 24 24">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" fill="none" />
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
                </svg>
                Starting...
              </>
            ) : (
              <>
                <PlayIcon className="h-5 w-5" />
                Start Production
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
};

export default StartProductionDialog;
