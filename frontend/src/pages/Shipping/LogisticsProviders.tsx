import React, { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useLanguage } from '../../contexts/LanguageContext';
import { confirmDialog, showError } from '../../components/ui';
import {
  useGetLogisticsProvidersQuery,
  useCreateLogisticsProviderMutation,
  useUpdateLogisticsProviderMutation,
  useDeleteLogisticsProviderMutation
} from '../../services/shippingApi'
import {
  CheckCircleIcon,
  PencilIcon,
  PlusIcon,
  TrashIcon,
  TruckIcon,
  XCircleIcon
} from '@heroicons/react/24/outline';

export default function LogisticsProviders() {
  const navigate = useNavigate()
  const { t } = useLanguage();
  const [showForm, setShowForm] = useState(false)
  const [editingProvider, setEditingProvider] = useState<any>(null)
  
  // API hooks
  const { data: providersData, isLoading } = useGetLogisticsProvidersQuery({})
  const [createProvider, { isLoading: isCreating }] = useCreateLogisticsProviderMutation()
  const [updateProvider, { isLoading: isUpdating }] = useUpdateLogisticsProviderMutation()
  const [deleteProvider] = useDeleteLogisticsProviderMutation()

  const [formData, setFormData] = useState({
    name: '',
    service_type: 'regular',
    contact_person: '',
    phone: '',
    email: '',
    is_active: true
  })

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    const { name, value, type } = e.target
    setFormData(prev => ({
      ...prev,
      [name]: type === 'checkbox' ? (e.target as HTMLInputElement).checked : value
    }))
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    
    try {
      if (editingProvider) {
        await updateProvider({ id: editingProvider.id, ...formData }).unwrap()
      } else {
        await createProvider(formData).unwrap()
      }
      
      // Reset form
      setFormData({
        name: '',
        service_type: 'regular',
        contact_person: '',
        phone: '',
        email: '',
        is_active: true
      })
      setShowForm(false)
      setEditingProvider(null)
    } catch (error) {
      showError((error as any)?.data?.error || 'Ekspedisi gagal disimpan')
    }
  }

  const handleEdit = (provider: any) => {
    setFormData({
      name: provider.name,
      service_type: provider.service_type,
      contact_person: provider.contact_person || '',
      phone: provider.phone || '',
      email: provider.email || '',
      is_active: provider.is_active
    })
    setEditingProvider(provider)
    setShowForm(true)
  }

  const handleDelete = async (id: number) => {
    if (await confirmDialog('Apakah Anda yakin ingin menghapus ekspedisi ini?')) {
      try {
        await deleteProvider(id).unwrap()
      } catch (error) {
        showError('Ekspedisi tidak bisa dihapus karena sudah dipakai di surat jalan. Nonaktifkan saja.')
      }
    }
  }

  const getServiceTypeLabel = (serviceType: string) => {
    const labels = {
      regular: 'Regular',
      express: 'Express',
      same_day: 'Same Day',
      next_day: 'Next Day'
    }
    return labels[serviceType as keyof typeof labels] || serviceType
  }

  if (isLoading) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-blue-600"></div>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap justify-between items-center gap-3">
        <div>
          <div className="fn-label mb-1.5">PENGIRIMAN · EKSPEDISI</div>
          <h1 className="text-[28px] font-semibold text-gray-900 dark:text-white tracking-tight leading-tight">Ekspedisi</h1>
        </div>
        <div className="flex items-center gap-4 flex-wrap">
          <button
            onClick={() => navigate('/app/shipping')}
            className="btn-outline"
          >
            Kembali ke Dashboard
          </button>
          <button 
            onClick={() => setShowForm(true)}
            className="btn-primary inline-flex items-center gap-2"
          >
            <PlusIcon className="h-5 w-5" />
            Tambah Ekspedisi
          </button>
        </div>
      </div>

      {/* Form Modal */}
      {showForm && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4">
          <div className="bg-white dark:bg-gray-800 rounded-lg p-6 w-full max-w-md max-h-[90vh] overflow-y-auto">
            <h2 className="text-lg font-medium text-gray-900 dark:text-white mb-4">
              {editingProvider ? 'Ubah Ekspedisi' : 'Tambah Ekspedisi'}
            </h2>
            
            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  Nama Ekspedisi
                </label>
                <input
                  type="text"
                  name="name"
                  value={formData.name}
                  onChange={handleInputChange}
                  className="input"
                  required
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  Jenis Layanan
                </label>
                <select
                  name="service_type"
                  value={formData.service_type}
                  onChange={handleInputChange}
                  className="input"
                >
                  <option value="regular">Reguler</option>
                  <option value="express">Ekspres</option>
                  <option value="same_day">Hari yang sama</option>
                  <option value="next_day">Hari berikutnya</option>
                </select>
              </div>

              {([['contact_person', 'Nama kontak', 'text'], ['phone', 'Telepon', 'tel'], ['email', 'Email', 'email']] as const).map(([k, label, jenis]) => (
                <label key={k} className="block text-sm font-medium text-gray-700 dark:text-gray-200">
                  <span className="mb-2 block">{label}</span>
                  <input type={jenis} name={k} value={formData[k]} onChange={handleInputChange} className="input" />
                </label>
              ))}

              <div className="flex items-center">
                <input
                  type="checkbox"
                  name="is_active"
                  checked={formData.is_active}
                  onChange={handleInputChange}
                  className="h-4 w-4 text-blue-600 focus:ring-blue-500 border-gray-300 dark:border-gray-600 rounded dark:text-blue-400"
                />
                <label className="ml-2 block text-sm text-gray-700 dark:text-gray-200">
                  Aktif
                </label>
              </div>

              <div className="flex justify-end gap-4 pt-4 flex-wrap">
                <button
                  type="button"
                  onClick={() => {
                    setShowForm(false)
                    setEditingProvider(null)
                    setFormData({
                      name: '',
                      service_type: 'regular',
                      contact_person: '',
                      phone: '',
                      email: '',
                      is_active: true
                    })
                  }}
                  className="btn-outline"
                >
                  Batal
                </button>
                <button
                  type="submit"
                  disabled={isCreating || isUpdating}
                  className="btn-primary"
                >
                  {isCreating || isUpdating ? 'Menyimpan...' : 'Simpan'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Providers List */}
      <div className="card">
        <h2 className="text-lg font-medium text-gray-900 dark:text-white mb-4">Daftar Ekspedisi</h2>
        
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
            <thead className="bg-gray-50 dark:bg-gray-900">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                  Nama
                </th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                  Jenis Layanan
                </th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                  Kontak
                </th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                  Telepon / Email
                </th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">{t('common.status')}</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                  Aksi
                </th>
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {providersData?.logistics_providers?.map((provider: any) => (
                <tr key={provider.id} className="hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900">
                  <td className="px-6 py-4 whitespace-nowrap">
                    <div className="flex items-center">
                      <TruckIcon className="h-5 w-5 text-gray-400 mr-3" />
                      <div>
                        <div className="text-sm font-medium text-gray-900 dark:text-white">
                          {provider.name}
                        </div>
                      </div>
                    </div>
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                    {getServiceTypeLabel(provider.service_type)}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                    {provider.contact_person || '-'}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                    {[provider.phone, provider.email].filter(Boolean).join(' / ') || '-'}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap">
                    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium ${
                      provider.is_active 
                        ? 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300' 
                        : 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-300'
                    }`}>
                      {provider.is_active ? (
                        <>
                          <CheckCircleIcon className="h-3 w-3 mr-1" />
                          Aktif
                        </>
                      ) : (
                        <>
                          <XCircleIcon className="h-3 w-3 mr-1" />
                          Tidak Aktif
                        </>
                      )}
                    </span>
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">
                    <div className="flex items-center gap-2 flex-wrap">
                      <button
                        onClick={() => handleEdit(provider)}
                        className="text-blue-600 hover:text-blue-500 dark:text-blue-400"
                      >
                        <PencilIcon className="h-4 w-4" />
                      </button>
                      <button
                        onClick={() => handleDelete(provider.id)}
                        className="text-red-600 hover:text-red-500 dark:text-red-400"
                      >
                        <TrashIcon className="h-4 w-4" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {(!providersData?.logistics_providers || providersData.logistics_providers.length === 0) && (
          <div className="text-center py-8">
            <TruckIcon className="h-12 w-12 text-gray-300 mx-auto mb-4" />
            <p className="text-gray-500 dark:text-gray-400">Belum ada ekspedisi</p>
            <button
              onClick={() => setShowForm(true)}
              className="mt-2 btn-primary inline-flex items-center gap-2"
            >
              <PlusIcon className="h-4 w-4" />
              Tambah Ekspedisi
            </button>
          </div>
        )}
      </div>
    </div>
  )
}
