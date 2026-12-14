import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import Clock from 'lucide-react/dist/esm/icons/clock'
import Users from 'lucide-react/dist/esm/icons/users'
import AlertTriangle from 'lucide-react/dist/esm/icons/alert-triangle'
import RefreshCw from 'lucide-react/dist/esm/icons/refresh-cw'
import ArrowLeft from 'lucide-react/dist/esm/icons/arrow-left'
import axiosInstance from '../../lib/axios';
import { useListTools, type ListColumn } from '../../hooks/useListTools';
import { ListToolbar, SortTh } from '../../components/ui/ListTools';
import { kembali } from '../../utils/kembali'

interface NotClockedOutRecord {
  id: number;
  name: string;
  jabatan: string | null;
  departemen: string | null;
  clock_in: string;
  clock_in_time: string;
  status: string;
  hours_since_clock_in: number;
}

const durasiLabel = (h: number) => (h >= 10 ? 'Sangat lama' : h >= 8 ? 'Perlu perhatian' : 'Normal');
const COLUMNS: ListColumn<NotClockedOutRecord>[] = [
  { key: 'name', label: 'Nama', value: (r) => r.name },
  { key: 'jabatan', label: 'Jabatan', value: (r) => r.jabatan },
  { key: 'departemen', label: 'Departemen', value: (r) => r.departemen },
  { key: 'clock_in', label: 'Clock In', value: (r) => r.clock_in },
  { key: 'hours_since_clock_in', label: 'Durasi (jam)', value: (r) => Number(r.hours_since_clock_in.toFixed(1)), type: 'number' },
  { key: 'status', label: 'Status', value: (r) => r.hours_since_clock_in, type: 'number', exportValue: (r) => durasiLabel(r.hours_since_clock_in) },
];

const AttendanceNotClockedOut: React.FC = () => {
  const navigate = useNavigate();
  const [records, setRecords] = useState<NotClockedOutRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [date, setDate] = useState<string>('');
  const [lastRefresh, setLastRefresh] = useState<Date>(new Date());
  const tools = useListTools<NotClockedOutRecord>(records, COLUMNS, { filename: 'Belum_Clock_Out', initialSort: { key: 'hours_since_clock_in', dir: 'desc' } });

  const fetchData = async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await axiosInstance.get('/attendance/dashboard/not-clocked-out');
      setRecords(response.data.records || []);
      setDate(response.data.date || '');
      setLastRefresh(new Date());
    } catch (err: any) {
      setError(err.response?.data?.error || 'Gagal mengambil data');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
    
    // Auto-refresh every 5 minutes
    const interval = setInterval(fetchData, 5 * 60 * 1000);
    return () => clearInterval(interval);
  }, []);

  const formatTime = (timeStr: string) => {
    return timeStr;
  };

  const getStatusBadge = (hours: number) => {
    if (hours >= 10) {
      return <span className="px-2 py-1 bg-red-100 text-red-700 rounded-full text-xs font-medium dark:bg-red-900/30 dark:text-red-300">Sangat Lama</span>;
    } else if (hours >= 8) {
      return <span className="px-2 py-1 bg-orange-100 text-orange-700 rounded-full text-xs font-medium dark:bg-orange-900/30 dark:text-orange-300">Perlu Perhatian</span>;
    }
    return <span className="px-2 py-1 bg-blue-100 text-blue-700 rounded-full text-xs font-medium dark:bg-blue-900/30 dark:text-blue-300">Normal</span>;
  };

  return (
    <div className="p-6">
      {/* Header */}
      <div className="flex items-center flex-wrap justify-between mb-6 gap-3">
        <div className="flex items-center gap-4">
          <button
            onClick={() => kembali(navigate)}
            className="p-2 hover:bg-gray-100 dark:hover:bg-gray-700 dark:bg-gray-800 rounded-lg"
          >
            <ArrowLeft className="w-5 h-5" />
          </button>
          <div>
            <div className="fn-label mb-1.5">SDM · ABSENSI</div>
            <h1 className="text-[28px] font-semibold text-gray-900 dark:text-white tracking-tight leading-tight">Belum Clock Out</h1>
            <p className="text-gray-500 dark:text-gray-400 text-sm">
              {date && new Date(date).toLocaleDateString('id-ID', { 
                weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' 
              })}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <span className="text-sm text-gray-500 dark:text-gray-400">
            Update terakhir: {lastRefresh.toLocaleTimeString('id-ID')}
          </span>
          <button
            onClick={fetchData}
            disabled={loading}
            className="flex items-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:bg-blue-400"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Stats Card */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-6">
        <div className="bg-white dark:bg-gray-800 rounded-xl p-4 border border-gray-200 dark:border-gray-700 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 bg-orange-100 rounded-lg flex items-center justify-center dark:bg-orange-900/30">
              <Users className="w-5 h-5 text-orange-600 dark:text-orange-400" />
            </div>
            <div>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">{records.length}</p>
              <p className="text-sm text-gray-500 dark:text-gray-400">Belum Clock Out</p>
            </div>
          </div>
        </div>
        <div className="bg-white dark:bg-gray-800 rounded-xl p-4 border border-gray-200 dark:border-gray-700 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 bg-red-100 rounded-lg flex items-center justify-center dark:bg-red-900/30">
              <AlertTriangle className="w-5 h-5 text-red-600 dark:text-red-400" />
            </div>
            <div>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">
                {records.filter(r => r.hours_since_clock_in >= 10).length}
              </p>
              <p className="text-sm text-gray-500 dark:text-gray-400">Lebih dari 10 Jam</p>
            </div>
          </div>
        </div>
        <div className="bg-white dark:bg-gray-800 rounded-xl p-4 border border-gray-200 dark:border-gray-700 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 bg-blue-100 rounded-lg flex items-center justify-center dark:bg-blue-900/30">
              <Clock className="w-5 h-5 text-blue-600 dark:text-blue-400" />
            </div>
            <div>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">17:00</p>
              <p className="text-sm text-gray-500 dark:text-gray-400">Jam Pulang Standar</p>
            </div>
          </div>
        </div>
      </div>

      {/* Error Message */}
      {error && (
        <div className="mb-4 p-4 bg-red-50 border border-red-200 rounded-lg text-red-700 dark:bg-red-900/20 dark:text-red-300 dark:border-red-800">
          {error}
        </div>
      )}

      <div className="mb-4">
        <ListToolbar tools={tools} placeholder="Cari nama, jabatan, atau departemen" />
      </div>

      {/* Table */}
      <div className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 shadow-sm overflow-hidden">
        {loading ? (
          <div className="p-8 text-center">
            <RefreshCw className="w-8 h-8 animate-spin mx-auto text-blue-600 mb-2 dark:text-blue-400" />
            <p className="text-gray-500 dark:text-gray-400">Memuat data...</p>
          </div>
        ) : records.length === 0 ? (
          <div className="p-8 text-center">
            <div className="w-16 h-16 bg-green-100 rounded-full flex items-center justify-center mx-auto mb-4 dark:bg-green-900/30">
              <Clock className="w-8 h-8 text-green-600 dark:text-green-400" />
            </div>
            <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-1">Semua Sudah Clock Out</h3>
            <p className="text-gray-500 dark:text-gray-400">Tidak ada staff yang belum clock out hari ini.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="bg-gray-50 dark:bg-gray-900 border-b border-gray-200 dark:border-gray-700">
                <tr>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">No</th>
                  <SortTh tools={tools} col="name" className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400">Nama</SortTh>
                  <SortTh tools={tools} col="jabatan" className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400">Jabatan</SortTh>
                  <SortTh tools={tools} col="departemen" className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400">Departemen</SortTh>
                  <SortTh tools={tools} col="clock_in" className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400">Clock In</SortTh>
                  <SortTh tools={tools} col="hours_since_clock_in" className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400">Durasi</SortTh>
                  <SortTh tools={tools} col="status" className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400">Status</SortTh>
                </tr>
              </thead>
              <tbody key={tools.rowsKey} className="ui-rows divide-y divide-gray-200 dark:divide-gray-700">
                {tools.rows.map((record, index) => (
                  <tr key={record.id} className="hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900">
                    <td className="px-4 py-3 text-sm text-gray-500 dark:text-gray-400">{index + 1}</td>
                    <td className="px-4 py-3">
                      <span className="font-medium text-gray-900 dark:text-white">{record.name}</span>
                    </td>
                    <td className="px-4 py-3 text-sm text-gray-600 dark:text-gray-300">{record.jabatan || '-'}</td>
                    <td className="px-4 py-3 text-sm text-gray-600 dark:text-gray-300">{record.departemen || '-'}</td>
                    <td className="px-4 py-3 text-sm font-mono text-gray-600 dark:text-gray-300">{formatTime(record.clock_in)}</td>
                    <td className="px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                      {record.hours_since_clock_in.toFixed(1)} jam
                    </td>
                    <td className="px-4 py-3">{getStatusBadge(record.hours_since_clock_in)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Footer Note */}
      {records.length > 0 && (
        <div className="mt-4 p-4 bg-yellow-50 border border-yellow-200 rounded-lg dark:bg-yellow-900/20 dark:border-yellow-800">
          <p className="text-sm text-yellow-800 dark:text-yellow-300">
            <strong>Tips:</strong> Ingatkan staff untuk melakukan clock out sebelum pulang. 
            Staff dapat membuka halaman absensi dan data mereka akan otomatis terisi jika sudah clock in hari ini.
          </p>
        </div>
      )}
    </div>
  );
};

export default AttendanceNotClockedOut;
