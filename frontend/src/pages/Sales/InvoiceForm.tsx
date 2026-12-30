import React, { useState, useEffect } from 'react';
import { useItemsChanged } from '../../utils/itemsChanged';
import { useNavigate, useParams } from 'react-router-dom';
import { useLanguage } from '../../contexts/LanguageContext';
import axiosInstance from '../../utils/axiosConfig';
import SearchableSelect from '../../components/SearchableSelect';
import {
  BuildingOfficeIcon as Building,
  CalendarIcon as Calendar,
  ChartBarIcon as Calculator,
  CheckIcon as Save,
  CubeIcon,
  CurrencyDollarIcon,
  DocumentTextIcon,
  ExclamationCircleIcon,
  HashtagIcon as Hash,
  PlusIcon as Plus,
  TrashIcon as Trash2,
  XMarkIcon as X
} from '@heroicons/react/24/outline';
import NumberInput from '../../components/ui/NumberInput'
import PilihanPpn from '../../components/Sales/PilihanPpn'
import { ModePpn, pecahPpn } from '../../utils/ppn'
import { jatuhTempoDari, SYARAT_BAYAR } from '../../utils/syaratBayar'
interface Customer {
  id: number;
  company_name: string;
  code: string;
  email: string;
  phone: string;
}

interface SalesOrder {
  id: number;
  so_number: string;
  customer_name: string;
  total_amount: number;
  status: string;
}

interface Product {
  id: number;
  name: string;
  code: string;
  selling_price: number;
  primary_uom: string;
}

interface InvoiceItem {
  id?: number;
  line_number: number;
  product_id: number | null;
  description: string;
  quantity: number;
  uom: string;
  unit_price: number;
  discount_percent: number;
  tax_percent: number;
}

interface InvoiceFormData {
  invoice_type: string;
  invoice_date: string;
  due_date: string;
  sales_order_id: number | null;
  customer_id: number;
  currency: string;
  payment_terms: string;
  tax_mode: ModePpn;
  notes: string;
  items: InvoiceItem[];
}

const InvoiceForm: React.FC = () => {
  const { t } = useLanguage();

  const navigate = useNavigate();
  const { id } = useParams();
  const isEdit = Boolean(id);

  const [formData, setFormData] = useState<InvoiceFormData>({
    invoice_type: 'sales',
    invoice_date: new Date().toISOString().split('T')[0],
    due_date: jatuhTempoDari(new Date().toISOString().split('T')[0], 'net_30'),
    sales_order_id: null,
    customer_id: 0,
    currency: 'IDR',
    payment_terms: 'net_30',
    tax_mode: 'exclude',
    notes: '',
    items: [{
      line_number: 1,
      product_id: null,
      description: '',
      quantity: 1,
      uom: '',
      unit_price: 0,
      discount_percent: 0,
      tax_percent: 11
    }]
  });

  const [customers, setCustomers] = useState<Customer[]>([]);
  const [salesOrders, setSalesOrders] = useState<SalesOrder[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const currencies = ['IDR', 'USD', 'EUR', 'SGD'];

  useEffect(() => {
    fetchCustomers();
    fetchSalesOrders();
    fetchProducts();
    if (isEdit) {
      fetchInvoice();
    }
  }, [id]);

  const fetchCustomers = async () => {
    try {
      const response = await axiosInstance.get('/api/sales/customers?per_page=1000');
      setCustomers(response.data.customers || []);
    } catch (error) {
      console.error('Failed to fetch customers:', error);
    }
  };

  const fetchSalesOrders = async () => {
    try {
      const response = await axiosInstance.get('/api/sales/orders?per_page=300');
      setSalesOrders((response.data.orders || []).map((o: any) => ({
        id: o.id,
        so_number: o.order_number || o.so_number || '',
        customer_name: o.customer_name || o.customer?.company_name || '',
        total_amount: Number(o.total_amount) || 0,
        status: o.status || '',
      })));
    } catch (error) {
      console.error('Failed to fetch sales orders:', error);
    }
  };

  // Items added while this form is open can be picked right away.
  useItemsChanged(() => fetchProducts());

  const fetchProducts = async () => {
    try {
      const response = await axiosInstance.get('/api/products-new/?per_page=1000');
      const mappedProducts = (response.data.products || []).map((p: any) => ({
        id: p.id,
        code: p.kode_produk || p.code,
        name: p.nama_produk || p.name,
        primary_uom: p.satuan || p.primary_uom || 'pcs',
        selling_price: Number(p.harga_jual || p.price) || 0,
      }));
      setProducts(mappedProducts);
    } catch (error) {
      console.error('Failed to fetch products:', error);
    }
  };

  const fetchInvoice = async () => {
    try {
      const response = await axiosInstance.get(`/api/finance/invoices/${id}`);
      {
        const data = response.data.invoice || response.data;
        // PPN yang diisi satu tarif untuk seluruh faktur hanya ada di kepalanya;
        // bagian yang sudah ditagih di invoice DP ditambahkan kembali.
        const adaPpnBaris = (data.items || []).some((i: any) => i.tax_amount > 0);
        const ppnPenuh = (data.tax_amount || 0) + (data.down_payments || []).reduce((t: number, u: any) => t + (u.tax_amount || 0), 0);
        const tarifKepala = !adaPpnBaris && data.subtotal ? Math.round((ppnPenuh / data.subtotal) * 10000) / 100 : 0;
        setFormData({
          invoice_type: data.invoice_type,
          invoice_date: String(data.invoice_date || '').slice(0, 10),
          due_date: String(data.due_date || '').slice(0, 10),
          sales_order_id: data.sales_order_id,
          customer_id: data.customer_id,
          currency: data.currency,
          payment_terms: data.payment_terms || '',
          tax_mode: data.tax_mode || 'exclude',
          notes: data.notes || '',
          // Server menyimpan PPN sebagai nilai; form ini bekerja dengan persen.
          items: (data.items || []).map((i: any) => ({
            ...i, tax_percent: i.tax_amount && i.amount ? Math.round((i.tax_amount / i.amount) * 10000) / 100 : tarifKepala,
          }))
        });
      }
    } catch (error) {
      console.error('Failed to fetch invoice:', error);
      setError('Gagal memuat faktur. Muat ulang halaman ini.');
    }
  };

  const baris = (i: InvoiceItem) => pecahPpn(i.quantity * i.unit_price, i.discount_percent || 0, i.tax_percent || 0, formData.tax_mode);

  // Leaving "Tanpa PPN" puts the normal rate back on lines that had none.
  const gantiModePpn = (mode: ModePpn) => setFormData(prev => ({
    ...prev, tax_mode: mode,
    items: prev.tax_mode === 'none' && mode !== 'none' && prev.items.every(i => !i.tax_percent)
      ? prev.items.map(i => ({ ...i, tax_percent: 11 })) : prev.items,
  }));

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError('');

    // Validation
    if (formData.items.length === 0) {
      setError('Isi minimal satu barang');
      setLoading(false);
      return;
    }

    const hasEmptyItems = formData.items.some(item => 
      !item.description.trim() || item.quantity <= 0 || item.unit_price <= 0
    );

    if (hasEmptyItems) {
      setError('Keterangan, jumlah, dan harga tiap barang harus diisi');
      setLoading(false);
      return;
    }

    try {
      // Ubah faktur = faktur pengganti dengan nomor yang sama; jurnal faktur lama
      // dibalik dan nomornya diberi akhiran -V. Pola yang sama dipakai faktur
      // pembelian dan pembayaran - dokumen terposting tidak ditimpa diam-diam.
      // PPN dihitung ulang dari persennya: nilai PPN faktur lama tidak berlaku
      // lagi kalau qty atau harganya diubah.
      const items = formData.items.map((i) => ({
        ...i,
        tax_amount: baris(i).ppn,
      }));
      const res = await axiosInstance.post('/api/finance/invoices',
        isEdit ? { ...formData, items, replace_invoice_id: Number(id) } : formData);
      // The replacement has a new id, so go to it instead of back to the old page.
      navigate(isEdit && res.data?.invoice_id ? `/app/sales/invoices/${res.data.invoice_id}` : '/app/sales/invoices', { replace: isEdit });
    } catch (error: any) {
      setError(error?.response?.data?.error || error?.response?.data?.message || 'Gagal menyimpan faktur');
    } finally {
      setLoading(false);
    }
  };

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => {
    const { name, value } = e.target;
    setFormData(prev => {
      const next = {
        ...prev,
        [name]: ['customer_id', 'sales_order_id'].includes(name)
          ? (value === '' ? (name === 'sales_order_id' ? null : 0) : Number(value))
          : value
      };
      // The due date follows the terms only when the user changes them, so opening
      // an invoice never alters the date that was saved.
      if (name === 'invoice_date' || name === 'payment_terms') {
        next.due_date = jatuhTempoDari(next.invoice_date, next.payment_terms) || next.due_date;
      }
      return next;
    });
  };

  const handleItemChange = (index: number, field: keyof InvoiceItem, value: any) => {
    setFormData(prev => ({
      ...prev,
      items: prev.items.map((item, i) => {
        if (i === index) {
          const updatedItem = {
            ...item,
            [field]: ['product_id', 'quantity', 'unit_price', 'discount_percent', 'tax_percent', 'line_number'].includes(field)
              ? (value === '' ? (field === 'product_id' ? null : 0) : Number(value))
              : value
          };

          // Auto-fill product details when product is selected
          if (field === 'product_id' && value) {
            const selectedProduct = products.find(p => p.id === Number(value));
            if (selectedProduct) {
              updatedItem.description = selectedProduct.name;
              updatedItem.unit_price = selectedProduct.selling_price;
              updatedItem.uom = selectedProduct.primary_uom;
            }
          }

          return updatedItem;
        }
        return item;
      })
    }));
  };

  const addItem = () => {
    const newLineNumber = Math.max(...formData.items.map(item => item.line_number)) + 1;
    setFormData(prev => ({
      ...prev,
      items: [...prev.items, {
        line_number: newLineNumber,
        product_id: null,
        description: '',
        quantity: 1,
        uom: '',
        unit_price: 0,
        discount_percent: 0,
        tax_percent: 11
      }]
    }));
  };

  const removeItem = (index: number) => {
    if (formData.items.length > 1) {
      setFormData(prev => ({
        ...prev,
        items: prev.items.filter((_, i) => i !== index)
      }));
    }
  };

  const calculateItemTotal = (item: InvoiceItem) => {
    const b = baris(item);
    return b.dpp + b.ppn;
  };

  const getSubtotal = () => {
    return formData.items.reduce((sum, item) => {
      return sum + baris(item).bruto;
    }, 0);
  };

  const getTotalDiscount = () => {
    return formData.items.reduce((sum, item) => {
      return sum + baris(item).diskon;
    }, 0);
  };

  const getTotalTax = () => {
    return formData.items.reduce((sum, item) => {
      return sum + baris(item).ppn;
    }, 0);
  };

  const getGrandTotal = () => {
    return formData.items.reduce((sum, item) => sum + calculateItemTotal(item), 0);
  };

  const selectedCustomer = customers.find(c => c.id === formData.customer_id);
  const selectedSalesOrder = salesOrders.find(so => so.id === formData.sales_order_id);

  const getMinDueDate = () => {
    return formData.invoice_date;
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center flex-wrap justify-between gap-3">
        <div>
          <div className="fn-label mb-1.5">PENJUALAN · FAKTUR PENJUALAN</div>
          <h1 className="text-[28px] font-semibold text-gray-900 dark:text-white tracking-tight leading-tight">
            {isEdit ? 'Ubah Faktur Penjualan' : 'Faktur Penjualan Baru'}
          </h1>
          <p className="text-gray-600 dark:text-gray-300">
            {isEdit ? 'Nomor faktur tetap sama. Jurnal lama dibalik dan diganti dengan yang baru.' : 'Buat faktur penjualan untuk pelanggan'}
          </p>
        </div>
      </div>

      {/* Form */}
      <div className="fn-card">
        <form onSubmit={handleSubmit} className="p-6 space-y-6">
          {error && (
            <div className="flex items-center gap-2 p-4 bg-red-50 border border-red-200 rounded-lg text-red-700 dark:bg-red-900/20 dark:text-red-300 dark:border-red-800">
              <ExclamationCircleIcon className="h-5 w-5" />
              <span>{error}</span>
            </div>
          )}

          {/* Invoice Header Information */}
          <div className="space-y-6">
            <h3 className="text-lg font-medium text-gray-900 dark:text-white border-b border-gray-200 dark:border-gray-700 pb-2">
              Data Faktur
            </h3>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  <Building className="inline h-4 w-4 mr-1" />
                  Pelanggan *
                </label>
                <SearchableSelect
                  options={customers.map((x: any) => ({ id: x.id, name: `${x.code} - ${x.company_name}` }))}
                  value={formData.customer_id ? Number(formData.customer_id) : null}
                  onChange={(v) => handleInputChange({ target: { name: 'customer_id', value: v == null ? '' : String(v) } } as any)}
                  placeholder="Pilih pelanggan"
                  className="w-full"
                />
                {selectedCustomer && (
                  <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
                    {selectedCustomer.email} • {selectedCustomer.phone}
                  </p>
                )}
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  <DocumentTextIcon className="inline h-4 w-4 mr-1" />
                  Pesanan Penjualan
                </label>
                <select
                  name="sales_order_id"
                  value={formData.sales_order_id || ''}
                  onChange={handleInputChange}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                >
                  <option value="">Tanpa referensi pesanan penjualan</option>
                  {formData.sales_order_id && !selectedSalesOrder && (
                    <option value={formData.sales_order_id}>Pesanan penjualan faktur ini</option>
                  )}
                  {salesOrders.map(so => (
                    <option key={so.id} value={so.id}>
                      {so.so_number} - {so.customer_name}
                    </option>
                  ))}
                </select>
                {selectedSalesOrder && (
                  <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
                    Nilai: {selectedSalesOrder.total_amount.toLocaleString('id-ID')} • Status: {selectedSalesOrder.status}
                  </p>
                )}
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  <Calendar className="inline h-4 w-4 mr-1" />
                  Tanggal Faktur *
                </label>
                <input
                  type="date"
                  name="invoice_date"
                  value={formData.invoice_date}
                  onChange={handleInputChange}
                  required
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  Jatuh Tempo
                </label>
                <input
                  type="date"
                  name="due_date"
                  value={formData.due_date}
                  onChange={handleInputChange}
                  min={getMinDueDate()}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  <CurrencyDollarIcon className="inline h-4 w-4 mr-1" />
                  Mata Uang
                </label>
                <select
                  name="currency"
                  value={formData.currency}
                  onChange={handleInputChange}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                >
                  {currencies.map(currency => (
                    <option key={currency} value={currency}>{currency}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                  Syarat Pembayaran
                </label>
                <select
                  name="payment_terms"
                  value={formData.payment_terms}
                  onChange={handleInputChange}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                >
                  {!SYARAT_BAYAR[formData.payment_terms] && (
                    <option value={formData.payment_terms}>{formData.payment_terms || 'Belum diisi'}</option>
                  )}
                  {Object.entries(SYARAT_BAYAR).map(([kode, s]) => (
                    <option key={kode} value={kode}>{s.label}</option>
                  ))}
                </select>
              </div>
            </div>
          </div>

          {/* Invoice Items */}
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white">Barang</h3>
              <button
                type="button"
                onClick={addItem}
                className="px-3 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 focus:ring-2 focus:ring-blue-500 focus:ring-offset-2"
              >
                <Plus className="inline h-4 w-4 mr-1" />
                Tambah Barang
              </button>
            </div>

            <div className="space-y-4">
              {formData.items.map((item, index) => (
                <div key={index} className="p-4 border border-gray-200 dark:border-gray-700 rounded-lg space-y-4">
                  <div className="flex items-center justify-between">
                    <h4 className="font-medium text-gray-900 dark:text-white">
                      <Hash className="inline h-4 w-4 mr-1" />
                      Baris {item.line_number}
                    </h4>
                    {formData.items.length > 1 && (
                      <button
                        type="button"
                        onClick={() => removeItem(index)}
                        className="text-red-600 hover:text-red-700 dark:text-red-400"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    )}
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                        <CubeIcon className="inline h-4 w-4 mr-1" />{t('production.product')}</label>
                      <SearchableSelect
                        options={products}
                        value={item.product_id || null}
                        onChange={(value) => handleItemChange(index, 'product_id', value)}
                        placeholder="Pilih barang"
                        className="w-full"
                      />
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                        Satuan
                      </label>
                      <input
                        type="text"
                        value={item.uom}
                        onChange={(e) => handleItemChange(index, 'uom', e.target.value)}
                        className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                        placeholder="Misalnya PCS, ROL, KG"
                      />
                    </div>
                  </div>

                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                      Keterangan *
                    </label>
                    <textarea
                      value={item.description}
                      onChange={(e) => handleItemChange(index, 'description', e.target.value)}
                      required
                      rows={2}
                      className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                      placeholder="Nama atau keterangan barang"
                    />
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-5 gap-4">
                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                        Jumlah *
                      </label>
                      <NumberInput
                        value={item.quantity}
                        onChange={(e) => handleItemChange(index, 'quantity', e.target.value)}
                        required
                        min="0"
                        step="0.01"
                        className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                      />
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                        Harga Satuan *
                      </label>
                      <NumberInput currency
                        value={item.unit_price}
                        onChange={(e) => handleItemChange(index, 'unit_price', e.target.value)}
                        required
                        min="0"
                        step="0.01"
                        className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                      />
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                        Diskon (%)
                      </label>
                      <NumberInput
                        value={item.discount_percent}
                        onChange={(e) => handleItemChange(index, 'discount_percent', e.target.value)}
                        min="0"
                        max="100"
                        step="0.01"
                        className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                      />
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                        PPN (%)
                      </label>
                      <NumberInput
                        value={formData.tax_mode === 'none' ? 0 : item.tax_percent}
                        disabled={formData.tax_mode === 'none'}
                        onChange={(e) => handleItemChange(index, 'tax_percent', e.target.value)}
                        min="0"
                        max="100"
                        step="0.01"
                        className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                      />
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-1">
                        <Calculator className="inline h-4 w-4 mr-1" />{t('common.total')}</label>
                      <div className="px-3 py-2 bg-gray-50 dark:bg-gray-900 border border-gray-300 dark:border-gray-600 rounded-lg text-gray-700 dark:text-gray-200">
                        {calculateItemTotal(item).toLocaleString('id-ID')}
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>

            {/* Invoice Summary */}
            <div className="p-4 bg-gray-50 dark:bg-gray-900 rounded-lg">
              <h4 className="font-medium text-gray-900 dark:text-white mb-3">Ringkasan</h4>
              <div className="space-y-2 text-sm">
                <div className="mb-3 max-w-sm"><PilihanPpn value={formData.tax_mode} onChange={gantiModePpn} /></div>
                <div className="flex justify-between">
                  <span>{formData.tax_mode === 'include' ? 'Subtotal (sebelum PPN):' : 'Subtotal:'}</span>
                  <span>{formData.currency} {getSubtotal().toLocaleString('id-ID')}</span>
                </div>
                <div className="flex justify-between">
                  <span>Diskon:</span>
                  <span className="text-red-600 dark:text-red-400">-{formData.currency} {getTotalDiscount().toLocaleString('id-ID')}</span>
                </div>
                {formData.tax_mode !== 'none' && <div className="flex justify-between">
                  <span>{formData.tax_mode === 'include' ? 'PPN (termasuk):' : 'PPN:'}</span>
                  <span>{formData.currency} {getTotalTax().toLocaleString('id-ID')}</span>
                </div>}
                <div className="flex justify-between font-bold text-lg border-t pt-2">
                  <span>Total:</span>
                  <span className="text-blue-600 dark:text-blue-400">{formData.currency} {getGrandTotal().toLocaleString('id-ID')}</span>
                </div>
              </div>
            </div>
          </div>

          {/* Notes */}
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
              <DocumentTextIcon className="inline h-4 w-4 mr-1" />
              Catatan
            </label>
            <textarea
              name="notes"
              value={formData.notes}
              onChange={handleInputChange}
              rows={3}
              className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
              placeholder="Catatan yang tercetak di faktur"
            />
          </div>

          {/* Actions */}
          <div className="flex items-center justify-end gap-4 pt-6 border-t border-gray-200 dark:border-gray-700 flex-wrap">
            <button
              type="button"
              onClick={() => navigate('/app/sales/invoices')}
              className="px-4 py-2 text-gray-700 dark:text-gray-200 bg-white dark:bg-gray-800 border border-gray-300 dark:border-gray-600 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-700 dark:bg-gray-900 focus:ring-2 focus:ring-gray-500 focus:ring-offset-2"
            >
              <X className="inline h-4 w-4 mr-2" />{t('common.cancel')}</button>
            <button
              type="submit"
              disabled={loading}
              className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 focus:ring-2 focus:ring-blue-500 focus:ring-offset-2 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <Save className="inline h-4 w-4 mr-2" />
              {loading ? 'Menyimpan...' : isEdit ? 'Simpan faktur' : 'Buat faktur'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

export default InvoiceForm;
