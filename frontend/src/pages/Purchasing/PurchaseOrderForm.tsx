import { enterMovesDown } from '../../utils/enterNavigation'
import { PendingAttachments, uploadAttachments } from '../../components/AttachmentsPanel'
import React, { useState, useEffect } from 'react'
import { useFormDraft } from '../../workspace/drafts'
import { useNavigate, useParams } from 'react-router-dom'
import { useLanguage } from '../../contexts/LanguageContext';
import { useForm, useFieldArray } from 'react-hook-form'
import toast from 'react-hot-toast'
import SearchableSelect from '../../components/SearchableSelect'
import axiosInstance from '../../utils/axiosConfig'
import { PO_CURRENCIES, currencySymbol, formatCurrencyAmount, formatRupiah } from '../../utils/currencyUtils'
import {
  useGetSuppliersQuery,
  useGetProductsQuery,
  useGetMaterialsListQuery,
  useCreatePurchaseOrderMutation,
  useUpdatePurchaseOrderMutation,
  useGetPurchaseOrderQuery
} from '../../services/api'
import {
  PlusIcon,
  TrashIcon
} from '@heroicons/react/24/outline';
import NumberInput from '../../components/ui/NumberInput'
interface PurchaseOrderFormData {
  supplier_id: number
  order_date: string
  required_date?: string
  expected_date?: string
  payment_terms?: string
  delivery_address?: string
  po_number?: string
  use_manual_rate?: boolean
  manual_exchange_rate?: number | string
  is_taxable?: boolean
  tax_inclusive?: boolean
  ppn_code?: string
  currency: string
  notes?: string
  items: {
    id?: number
    product_id: number | null
    material_id: number | null
    quantity: number
    unit_price: number
    uom: string
    description?: string
    notes?: string
    ppn_code?: string
  }[]
}

const PPN_RATES: Record<string, number> = { Y: 11, A: 1.1, B: 1.2, L: 12 }
const PPN_LABEL: Record<string, string> = { Y: 'Y - 11%', A: 'A - 1,1%', B: 'B - 1,2%', L: 'L - 12%' }

export default function PurchaseOrderForm() {
    const { t } = useLanguage();

const navigate = useNavigate()
  const [attFiles, setAttFiles] = useState<File[]>([])
  const { id } = useParams<{ id: string }>()
  const isEdit = Boolean(id)
  const [isLoading, setIsLoading] = useState(false)
  const [uomCodes, setUomCodes] = useState<string[]>([])
  useEffect(() => {
    axiosInstance.get('/api/uom/units')
      .then(r => setUomCodes((r.data?.units || []).map((u: any) => u.code).filter(Boolean)))
      .catch(() => setUomCodes([]))
  }, [])
  const [rateInfo, setRateInfo] = useState<{ rate: number | null; available: boolean; loading: boolean }>({
    rate: 1,
    available: true,
    loading: false
  })

  const { data: suppliers } = useGetSuppliersQuery({ per_page: 1000 })
  const { data: products } = useGetProductsQuery({})
  const { data: materials } = useGetMaterialsListQuery({ per_page: 2000 })
  const [createPO] = useCreatePurchaseOrderMutation()
  const [updatePO] = useUpdatePurchaseOrderMutation()
  const { data: existingPO } = useGetPurchaseOrderQuery(id, { skip: !isEdit })

  const { register, control, handleSubmit, watch, setValue, reset, getValues, formState: { errors } } = useForm<PurchaseOrderFormData>({
    defaultValues: {
      order_date: new Date().toISOString().split('T')[0],
      currency: 'IDR',
      po_number: '',
      use_manual_rate: false,
      manual_exchange_rate: '',
      is_taxable: false,
      tax_inclusive: false,
      ppn_code: '',
      items: [{ product_id: null, material_id: null, quantity: 1, unit_price: 0, uom: 'PCS', description: '', notes: '' }]
    }
  })

  const { fields, append, remove } = useFieldArray({
    control,
    name: 'items'
  })
  const discardDraft = useFormDraft({ watch, getValues, reset }, !isEdit)

  // Show the number the backend would hand out, so the format set in
  // Settings > Document Numbering is visible before saving.
  const [nextNumber, setNextNumber] = useState('')
  useEffect(() => {
    if (isEdit) return
    axiosInstance.get('/api/purchasing/purchase-orders/next-number')
      .then((r) => setNextNumber(r.data?.next_number || ''))
      .catch(() => undefined)
  }, [isEdit])

  // Alamat penerima bawaan = alamat perusahaan di pengaturan; hanya untuk PO baru dan hanya bila masih kosong.
  useEffect(() => {
    if (isEdit) return
    axiosInstance.get('/api/settings/company').then((r) => {
      const c = r.data || {}
      const addr = [c.address, c.city, c.country].filter((x: any) => x && String(x).trim()).join(', ')
      if (addr && !(watch('delivery_address') || '').trim()) setValue('delivery_address', addr, { shouldDirty: false })
    }).catch(() => undefined)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isEdit])

  const watchedItems = watch('items')
  const watchedCurrency = watch('currency') || 'IDR'
  const watchedTaxable = Boolean(watch('is_taxable'))
  const watchedUseManual = Boolean(watch('use_manual_rate'))
  const watchedManualRate = Number(watch('manual_exchange_rate')) || 0
  const effectiveRate = watchedUseManual && watchedManualRate > 0 ? watchedManualRate : rateInfo.rate
  const watchedInclusive = Boolean(watch('tax_inclusive'))
  const watchedPpn = watch('ppn_code') || ''
  const watchedSupplier = watch('supplier_id')
  const hasGrn = Boolean(existingPO?.has_grn)
  const isNotDraft = Boolean(isEdit && existingPO && existingPO.status !== 'draft')

  useEffect(() => {
    if (isEdit && existingPO) {
      reset({
        supplier_id: existingPO.supplier_id,
        order_date: existingPO.order_date,
        required_date: existingPO.required_date || '',
        expected_date: existingPO.expected_date || '',
        payment_terms: existingPO.payment_terms || '',
        delivery_address: existingPO.delivery_address || '',
        po_number: existingPO.po_number || '',
        use_manual_rate: Boolean(existingPO.manual_exchange_rate),
        manual_exchange_rate: existingPO.manual_exchange_rate ?? '',
        is_taxable: Boolean(existingPO.is_taxable),
        tax_inclusive: Boolean(existingPO.tax_inclusive),
        ppn_code: existingPO.ppn_code || '',
        currency: existingPO.currency || 'IDR',
        notes: existingPO.notes || '',
        items: (existingPO.items || []).map((item: any) => ({
          id: item.id,
          product_id: item.product_id ?? null,
          material_id: item.material_id ?? null,
          quantity: item.quantity,
          unit_price: item.unit_price,
          uom: item.uom || 'PCS',
          description: item.description || '',
          notes: item.notes || '',
          ppn_code: item.ppn_code || ''
        }))
      })
    }
  }, [isEdit, existingPO, reset])

  useEffect(() => {
    if (watchedCurrency === 'IDR') {
      setRateInfo({ rate: 1, available: true, loading: false })
      return
    }
    if (isNotDraft && existingPO?.exchange_rate) {
      setRateInfo({ rate: Number(existingPO.exchange_rate), available: true, loading: false })
      return
    }
    let cancelled = false
    setRateInfo(prev => ({ ...prev, loading: true }))
    axiosInstance.get('/api/purchasing/exchange-rate', { params: { currency: watchedCurrency } })
      .then(res => {
        if (!cancelled) {
          setRateInfo({
            rate: res.data.rate,
            available: Boolean(res.data.available),
            loading: false
          })
        }
      })
      .catch(() => {
        if (!cancelled) {
          setRateInfo({ rate: null, available: false, loading: false })
        }
      })
    return () => { cancelled = true }
  }, [watchedCurrency, isNotDraft, existingPO?.exchange_rate])

  useEffect(() => {
    if (!watchedTaxable) {
      if (watchedInclusive) setValue('tax_inclusive', false)
      return
    }
    if (!watchedPpn) {
      const sup = (suppliers?.suppliers || []).find((x: any) => x.id === Number(watchedSupplier))
      setValue('ppn_code', sup?.ppn_code || 'Y')
    }
  }, [watchedTaxable, watchedSupplier, watchedPpn, suppliers])

  // Mata uang dari master pemasok: PO baru ke pemasok bermata uang asing otomatis memakai mata uang itu (kurs otomatis ikut).
  useEffect(() => {
    if (isEdit || !watchedSupplier) return
    const sup = (suppliers?.suppliers || []).find((x: any) => x.id === Number(watchedSupplier))
    const cur = String(sup?.currency || 'IDR').toUpperCase()
    if ((PO_CURRENCIES as readonly string[]).includes(cur)) setValue('currency', cur, { shouldDirty: true })
  }, [watchedSupplier, suppliers, isEdit])

  // Termin dari master pemasok: saat pemasok dipilih di PO baru, termin ikut (hari -> NET_n / COD); tetap bisa diubah.
  useEffect(() => {
    if (isEdit || !watchedSupplier) return
    const sup = (suppliers?.suppliers || []).find((x: any) => x.id === Number(watchedSupplier))
    if (!sup || sup.payment_terms === undefined || sup.payment_terms === null || sup.payment_terms === '') return
    const days = parseInt(String(sup.payment_terms), 10)
    if (Number.isNaN(days)) return
    const code = days === 0 ? 'COD' : `NET_${days}`
    const allowed = ['COD', 'NET_7', 'NET_14', 'NET_30', 'NET_45', 'NET_60', 'NET_90']
    setValue('payment_terms', allowed.includes(code) ? code : '', { shouldDirty: true })
  }, [watchedSupplier, suppliers, isEdit])

  const rateOfItem = (code?: string) => {
    if (!watchedTaxable) return 0
    const c = code || watchedPpn
    return c === 'N' ? 0 : (PPN_RATES[c] ?? 0)
  }

  const taxSummary = () => {
    let dpp = 0
    let tax = 0
    const rates = new Set<number>()
    watchedItems.forEach((item) => {
      const base = (item.quantity || 0) * (item.unit_price || 0)
      const rate = rateOfItem(item.ppn_code)
      const inclusive = watchedTaxable && watchedInclusive && rate > 0
      const t = !rate ? 0 : inclusive ? base - base / (1 + rate / 100) : (base * rate) / 100
      dpp += inclusive ? base - t : base
      tax += t
      if (rate > 0) rates.add(rate)
    })
    const inclusive = watchedTaxable && watchedInclusive && rates.size > 0
    const rate = rates.size === 1 ? Array.from(rates)[0] : rates.size > 1 ? -1 : 0
    return { rate, tax, dpp, grand: dpp + tax, inclusive, mixed: rates.size > 1 || (rates.size > 0 && watchedItems.some((i) => watchedTaxable && rateOfItem(i.ppn_code) === 0)) }
  }

  const calculateTotal = () => {
    return watchedItems.reduce((total, item) => {
      return total + (item.quantity || 0) * (item.unit_price || 0)
    }, 0)
  }

  /** Dipanggil kalau validasi menolak isian. Tanpa ini tombol "Create Purchase
   *  Order" diam saja: dari empat isian yang divalidasi, cuma dua yang pesannya
   *  ditampilkan - galat pada Quantity dan Unit Price per baris tidak muncul di
   *  mana pun, jadi layarnya tampak mati tanpa sebab (2026-12-09). */
  const onInvalid = (errs: any) => {
    const nama: Record<string, string> = {
      supplier_id: 'Pemasok', order_date: 'Tanggal pesanan',
      quantity: 'Quantity', unit_price: 'Unit Price',
    }
    const pesan: string[] = []
    if (errs.supplier_id) pesan.push(`${nama.supplier_id}: ${errs.supplier_id.message}`)
    if (errs.order_date) pesan.push(`${nama.order_date}: ${errs.order_date.message}`)
    const baris = errs.items
    if (Array.isArray(baris)) {
      baris.forEach((b: any, i: number) => {
        if (!b) return
        Object.keys(b).forEach((k) => {
          pesan.push(`Baris ${i + 1} — ${nama[k] || k}: ${b[k]?.message || 'belum benar'}`)
        })
      })
    }
    toast.error(pesan.length
      ? `Belum bisa disimpan:\n${pesan.slice(0, 6).join('\n')}`
      : 'Ada isian yang belum benar, periksa kembali formulirnya')
  }

  const onSubmit = async (data: PurchaseOrderFormData) => {
    setIsLoading(true)
    try {
      // Validate items - each row must reference either a product or a material
      const validItems = data.items.filter(item =>
        (item.product_id || item.material_id) && item.quantity > 0 && item.unit_price > 0
      )

      if (!hasGrn && validItems.length === 0) {
        toast.error('Please add at least one valid item')
        return
      }

      const payload: any = {
        ...data,
        po_number: !isEdit && data.po_number && data.po_number.trim() ? data.po_number.trim() : undefined,
        manual_exchange_rate: !isNotDraft ? (data.use_manual_rate && data.currency !== 'IDR' && Number(data.manual_exchange_rate) > 0 ? Number(data.manual_exchange_rate) : null) : undefined,
        use_manual_rate: undefined,
        supplier_id: parseInt(data.supplier_id.toString()),
        items: validItems.map(item => ({
          quantity: parseFloat(item.quantity.toString()),
          unit_price: parseFloat(item.unit_price.toString()),
          uom: item.uom,
          description: (item.description || '').trim() || undefined,
          notes: (item.notes || '').trim() || undefined,
          ppn_code: watchedTaxable && item.ppn_code ? item.ppn_code : undefined,
          ...(item.id ? { id: item.id } : {}),
          ...(item.product_id ? { product_id: parseInt(item.product_id.toString()) } : {}),
          ...(item.material_id ? { material_id: parseInt(item.material_id.toString()) } : {})
        }))
      }

      if (isEdit) {
        if (hasGrn) {
          // Items/supplier are locked server-side once a GRN exists - only send header fields
          payload.item_text = data.items.filter(i => i.id).map(i => ({ id: i.id, description: (i.description || '').trim(), notes: (i.notes || '').trim() }))
          delete payload.items
          delete payload.supplier_id
        }
        await updatePO({ id, ...payload }).unwrap()
        await uploadAttachments('purchase_order', id, attFiles)
        toast.success('Purchase Order updated successfully!')
      } else {
        const created: any = await createPO(payload).unwrap()
        await uploadAttachments('purchase_order', created?.po_id, attFiles)
        toast.success('Purchase Order created successfully!')
      }
      discardDraft()
      navigate('/app/purchasing/purchase-orders')
    } catch (error: any) {
      toast.error(error.data?.error || `Failed to ${isEdit ? 'update' : 'create'} purchase order`)
    } finally {
      setIsLoading(false)
    }
  }

  const addItem = () => {
    append({ product_id: null, material_id: null, quantity: 1, unit_price: 0, uom: 'PCS', description: '', notes: '', ppn_code: '' })
  }

  /** Satuan yang didaftarkan untuk barang pada baris ini (utama lalu satuan kedua). */
  const itemUoms = (item: any): string[] => {
    if (!item) return []
    const picked: any = item.product_id ? getProductById(item.product_id) : getMaterialById(item.material_id)
    return [picked?.primary_uom || picked?.unit_of_measure, picked?.secondary_uom].filter(Boolean) as string[]
  }

  const getProductById = (productId: number) => {
    return products?.products?.find((p: any) => p.id == productId)
  }

  const getMaterialById = (materialId: number) => {
    return materials?.materials?.find((m: any) => m.id == materialId)
  }

  // Combined searchable options across products (purchasable+active) and
  // materials (fix for the SAP-equivalence E2E finding, 2026-10: materials
  // only have a materials-table row, never a mirrored products row, so a
  // real PR auto-generated for a raw-material shortage could never actually
  // be put on a PO before this - the backend already accepted material_id
  // on PurchaseOrderItem, this form just never offered it) - prefixed with
  // "p-"/"m-" composite ids since SearchableSelect only supports one flat id.
  const itemOptions = [
    ...(products?.products || [])
      .filter((p: any) => p.is_purchasable && p.is_active)
      .map((product: any) => ({
        id: `p-${product.id}`,
        code: product.code,
        name: `[Produk] ${product.name}`
      })),
    ...(materials?.materials || [])
      .filter((m: any) => m.is_active)
      .map((material: any) => ({
        id: `m-${material.id}`,
        code: material.code,
        name: `[Material] ${material.name}`
      }))
  ]

  return (
    <div className="space-y-6">
      <div className="flex items-center flex-wrap justify-between gap-3">
        <div>
          <div className="fn-label mb-1.5">PEMBELIAN · PESANAN PEMBELIAN</div>
          <h1 className="text-[28px] font-semibold text-gray-900 dark:text-white tracking-tight leading-tight">{isEdit ? 'Edit Purchase Order' : 'Create Purchase Order'}</h1>
          <p className="text-gray-600 dark:text-gray-300">
            {isEdit
              ? (hasGrn ? 'Item dan supplier terkunci karena sudah ada Penerimaan Barang (GRN)' : 'Update this purchase order')
              : 'Request materials and products from suppliers'}
          </p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          {isEdit && (
            <button
              onClick={() => navigate(`/app/purchasing/grn/new?po_id=${id}`)}
              className="btn-primary"
            >
              Buat GRN
            </button>
          )}
          <button
            onClick={() => navigate('/app/purchasing/purchase-orders')}
            className="btn-secondary"
          >
            Back to List
          </button>
        </div>
      </div>

      <form onSubmit={handleSubmit(onSubmit, onInvalid)} onKeyDown={enterMovesDown} className="space-y-6">
<PendingAttachments files={attFiles} onChange={setAttFiles} entityType="purchase_order" entityId={isEdit ? id : undefined} />
        {/* Header Information */}
        <div className="card p-6">
          <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-4">Order Information</h3>
          
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                Nomor PO <span className="text-gray-400 font-normal">(opsional)</span>
              </label>
              <input
                {...register('po_number')}
                className="input-field"
                placeholder={nextNumber ? `Kosongkan agar otomatis: ${nextNumber}` : 'Kosongkan agar nomor dibuat otomatis'}
                disabled={isEdit}
                maxLength={100}
              />
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                {isEdit
                  ? 'Nomor PO tidak bisa diubah setelah dibuat.'
                  : nextNumber
                    ? `Dibiarkan kosong, nomornya jadi ${nextNumber}. Formatnya diatur di Pengaturan > Penomoran Dokumen.`
                    : 'Diisi = dipakai sebagai nomor PO. Kosong = nomor otomatis.'}
              </p>
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                Supplier *
              </label>
              <input type="hidden" {...register('supplier_id', { required: 'Pemasok wajib dipilih' })} />
              <SearchableSelect
                options={(suppliers?.suppliers || []).map((sp: any) => ({ id: sp.id, name: `${sp.code} - ${sp.company_name}${sp.supplier_type ? ' [' + sp.supplier_type + (sp.supplier_subtype ? ' - ' + sp.supplier_subtype : '') + ']' : ''}` }))}
                value={watch('supplier_id') ? Number(watch('supplier_id')) : null}
                onChange={(v) => setValue('supplier_id', (v ?? '') as any, { shouldValidate: true, shouldDirty: true })}
                placeholder="Select a supplier"
                disabled={hasGrn}
                className="w-full"
              />
              {errors.supplier_id && (
                <p className="mt-1 text-sm text-red-600 dark:text-red-400">{errors.supplier_id.message}</p>
              )}
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                Order Date *
              </label>
              <input
                type="date"
                {...register('order_date', { required: 'Order date is required' })}
                className="input-field"
              />
              {errors.order_date && (
                <p className="mt-1 text-sm text-red-600 dark:text-red-400">{errors.order_date.message}</p>
              )}
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                Required Date
              </label>
              <input
                type="date"
                {...register('required_date')}
                className="input-field"
              />
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                Estimasi Kedatangan
              </label>
              <input type="date" {...register('expected_date')} className="input-field" />
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                Termin Pembayaran
              </label>
              <select {...register('payment_terms')} className="input-field">
                <option value="">Pilih termin pembayaran</option>
                <option value="COD">Tunai saat barang diterima (COD)</option>
                <option value="NET_7">NET 7</option>
                <option value="NET_14">NET 14</option>
                <option value="NET_30">NET 30</option>
                <option value="NET_45">NET 45</option>
                <option value="NET_60">NET 60</option>
                <option value="NET_90">NET 90</option>
                <option value="ADVANCE">Bayar di muka</option>
              </select>
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                Mata Uang (Currency) *
              </label>
              <select
                {...register('currency')}
                className="input-field"
                disabled={isNotDraft || hasGrn}
              >
                {PO_CURRENCIES.map(c => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
              {isNotDraft && (
                <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">Mata uang terkunci karena PO sudah bukan draft.</p>
              )}
              {watchedCurrency !== 'IDR' && (
                <p className="mt-1 text-xs text-blue-600 dark:text-blue-400">
                  {rateInfo.loading
                    ? 'Memuat kurs...'
                    : rateInfo.rate
                      ? `${isNotDraft ? 'Kurs terkunci' : 'Estimasi kurs saat ini'}: 1 ${watchedCurrency} = ${formatRupiah(rateInfo.rate)}`
                      : 'Kurs otomatis belum tersedia — kurs akan diminta secara manual saat Submit Approval.'}
                </p>
              )}
              {watchedCurrency !== 'IDR' && !isNotDraft && (
                <div className="mt-3 space-y-2">
                  <label className="inline-flex items-center gap-2 text-sm">
                    <input type="checkbox" {...register('use_manual_rate')} className="h-4 w-4" />
                    Input kurs manual
                  </label>
                  {watchedUseManual && (
                    <div className="flex items-center gap-2">
                      <span className="text-sm text-gray-600 dark:text-gray-300">1 {watchedCurrency} =</span>
                      <NumberInput
                        step="0.0001"
                        min="0"
                        {...register('manual_exchange_rate')}
                        className="input-field w-48"
                        placeholder="Kurs ke Rupiah"
                      />
                      <span className="text-sm text-gray-600 dark:text-gray-300">IDR</span>
                    </div>
                  )}
                  {watchedUseManual && (
                    <p className="text-xs text-amber-600 dark:text-amber-400">Kurs manual dipakai menggantikan kurs otomatis saat PO di-submit untuk approval, lalu terkunci.</p>
                  )}
                </div>
              )}
            </div>

            <div className="md:col-span-2 rounded-lg border border-gray-200 dark:border-gray-700 p-4 space-y-3">
              <p className="text-sm font-medium text-gray-700 dark:text-gray-200">Pajak (PPN)</p>
              <div className="flex flex-wrap items-center gap-6">
                <label className="inline-flex items-center gap-2 text-sm">
                  <input type="checkbox" {...register('is_taxable')} disabled={hasGrn} className="h-4 w-4" />
                  Kena Pajak
                </label>
                <label className={`inline-flex items-center gap-2 text-sm ${watchedTaxable ? '' : 'opacity-50'}`}>
                  <input type="checkbox" {...register('tax_inclusive')} disabled={!watchedTaxable || hasGrn} className="h-4 w-4" />
                  Total Termasuk Pajak
                </label>
                {watchedTaxable && (
                  <label className="inline-flex items-center gap-2 text-sm">
                    Jenis PPN
                    <select {...register('ppn_code')} disabled={hasGrn} className="input-field w-auto">
                      <option value="Y">Y - 11%</option>
                      <option value="A">A - 1,1%</option>
                      <option value="B">B - 1,2%</option>
                      <option value="L">L - 12%</option>
                    </select>
                  </label>
                )}
              </div>
              <p className="text-xs text-gray-500 dark:text-gray-400">
                {!watchedTaxable
                  ? 'Tanpa pajak.'
                  : watchedInclusive
                    ? 'Harga sudah termasuk pajak: PPN dipisahkan dari harga, total pembayaran tidak bertambah.'
                    : 'PPN ditambahkan di atas harga sesuai jenis PPN pemasok (bisa diganti di sini).'}
              </p>
            </div>

            <div className="md:col-span-2">
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">Alamat Penerima (kirim ke)</label>
              <textarea {...register('delivery_address')} rows={2} className="input-field" placeholder="Terisi alamat perusahaan dari Pengaturan; ubah bila barang dikirim ke gudang lain" />
            </div>

            <div className="md:col-span-2">
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">Catatan</label>
              <textarea
                {...register('notes')}
                rows={3}
                className="input-field"
                placeholder="Catatan tambahan atau instruksi khusus..."
              />
            </div>
          </div>
        </div>

        {/* Items */}
        <div className="card p-6">
          <div className="flex justify-between items-center mb-4">
            <h3 className="text-lg font-medium text-gray-900 dark:text-white">Order Items</h3>
            {!hasGrn && (
              <button
                type="button"
                onClick={addItem}
                className="btn-secondary inline-flex items-center gap-2"
              >
                <PlusIcon className="h-4 w-4" />
                Add Item
              </button>
            )}
          </div>

          <div className="space-y-4">
            {fields.map((field, index) => {
              const selectedProduct = getProductById(watchedItems[index]?.product_id as any)
              const selectedMaterial = getMaterialById(watchedItems[index]?.material_id as any)
              const itemRefValue = watchedItems[index]?.product_id
                ? `p-${watchedItems[index].product_id}`
                : watchedItems[index]?.material_id
                  ? `m-${watchedItems[index].material_id}`
                  : null

              return (
                <div key={field.id} className="border border-gray-200 dark:border-gray-700 rounded-lg p-4">
                  <div className="grid grid-cols-1 md:grid-cols-8 gap-4 items-start">
                    <div className="md:col-span-2">
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                        Product *
                      </label>
                      <SearchableSelect
                        options={itemOptions}
                        value={itemRefValue}
                        onChange={(value) => {
                          const ref = value as string | null
                          if (!ref) {
                            setValue(`items.${index}.product_id`, null, { shouldValidate: true })
                            setValue(`items.${index}.material_id`, null, { shouldValidate: true })
                            return
                          }
                          const [kind, rawId] = ref.split('-')
                          const parsedId = parseInt(rawId, 10)
                          setValue(`items.${index}.product_id`, kind === 'p' ? parsedId : null, { shouldValidate: true })
                          setValue(`items.${index}.material_id`, kind === 'm' ? parsedId : null, { shouldValidate: true })
                          const picked: any = kind === 'p' ? getProductById(parsedId as any) : getMaterialById(parsedId as any)
                          const pickedUom = kind === 'p' ? picked?.primary_uom : picked?.unit_of_measure
                          if (pickedUom) setValue(`items.${index}.uom`, pickedUom, { shouldDirty: true })
                          const prevPicked: any = watchedItems[index]?.product_id ? getProductById(watchedItems[index].product_id as any) : getMaterialById(watchedItems[index]?.material_id as any)
                          const curDesc = (watchedItems[index]?.description || '').trim()
                          if (!curDesc || curDesc === (prevPicked?.name || '').trim()) setValue(`items.${index}.description`, picked?.name || '', { shouldDirty: true })
                        }}
                        placeholder="Select product or material"
                        disabled={hasGrn}
                        required
                      />
                    </div>

                    <div className="md:col-span-2">
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">Nama</label>
                      <input
                        type="text"
                        className="input w-full"
                        placeholder="Terisi nama barang, bisa diubah (mis. nama sparepart)"
                        {...register(`items.${index}.description` as const)}
                      />
                    </div>

                    <div className="md:col-span-2">
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">Keterangan</label>
                      <input
                        type="text"
                        className="input w-full"
                        placeholder="Catatan tambahan untuk baris ini (opsional)"
                        {...register(`items.${index}.notes` as const)}
                      />
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                        Quantity *
                      </label>
                      <NumberInput
                        step="0.01"
                        min="0"
                        {...register(`items.${index}.quantity` as const, {
                          required: 'Quantity is required',
                          min: { value: 0.01, message: 'Quantity must be greater than 0' }
                        })}
                        className="input-field"
                        disabled={hasGrn}
                      />
                      {errors.items?.[index]?.quantity && (
                        <p className="mt-1 text-sm text-red-600 dark:text-red-400">
                          {errors.items[index]?.quantity?.message as string}
                        </p>
                      )}
                      <select
                        {...register(`items.${index}.uom` as const)}
                        className="input-field mt-1 text-sm"
                        disabled={hasGrn}
                        title="Satuan"
                      >
                        {/* Satuan milik barangnya dulu, baru daftar satuan umum. */}
                        {Array.from(new Set([
                          watchedItems[index]?.uom,
                          ...itemUoms(watchedItems[index]),
                          ...uomCodes,
                        ].filter(Boolean) as string[])).map((u) => (
                          <option key={u} value={u}>{u}</option>
                        ))}
                      </select>
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                        Unit Price ({currencySymbol(watchedCurrency)}) *
                      </label>
                      <NumberInput
                        currency={watchedCurrency === 'IDR'}
                        decimals={2}
                        step="0.01"
                        min="0"
                        {...register(`items.${index}.unit_price` as const, {
                          required: 'Unit price is required',
                          min: { value: 0, message: 'Price must be non-negative' }
                        })}
                        className="input-field"
                        placeholder="0.00"
                        disabled={hasGrn}
                      />
                      {errors.items?.[index]?.unit_price && (
                        <p className="mt-1 text-sm text-red-600 dark:text-red-400">
                          {errors.items[index]?.unit_price?.message as string}
                        </p>
                      )}
                    </div>

                    {watchedTaxable && (
                      <div>
                        <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">PPN</label>
                        <select
                          {...register(`items.${index}.ppn_code` as const)}
                          className="input-field"
                          disabled={hasGrn}
                          title="Jenis PPN untuk barang ini"
                        >
                          <option value="">Ikut PO ({PPN_LABEL[watchedPpn] || 'Y - 11%'})</option>
                          {Object.entries(PPN_LABEL).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
                          <option value="N">Tanpa PPN</option>
                        </select>
                      </div>
                    )}

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">Total</label>
                      <div className="input-field bg-gray-50 dark:bg-gray-900">
                        {formatCurrencyAmount((watchedItems[index]?.quantity || 0) * (watchedItems[index]?.unit_price || 0), watchedCurrency)}
                      </div>
                    </div>

                    <div>
                      {fields.length > 1 && !hasGrn && (
                        <button
                          type="button"
                          onClick={() => remove(index)}
                          className="btn-danger p-2"
                        >
                          <TrashIcon className="h-4 w-4" />
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              )
            })}
          </div>

          {/* Order Summary */}
          <div className="mt-6 pt-4 border-t">
            <div className="flex justify-end">
              <div className="w-80 space-y-1">
                {watchedTaxable && (
                  <>
                    <div className="flex justify-between items-center text-sm text-gray-600 dark:text-gray-300">
                      <span>{taxSummary().inclusive ? 'DPP (harga tanpa PPN):' : 'Subtotal:'}</span>
                      <span>{formatCurrencyAmount(taxSummary().dpp, watchedCurrency)}</span>
                    </div>
                    <div className="flex justify-between items-center text-sm text-gray-600 dark:text-gray-300">
                      <span>{taxSummary().rate > 0 && !taxSummary().mixed ? `PPN ${taxSummary().rate}%` : 'PPN (per barang)'}{taxSummary().inclusive ? ' (sudah termasuk)' : ''}:</span>
                      <span>{formatCurrencyAmount(taxSummary().tax, watchedCurrency)}</span>
                    </div>
                  </>
                )}
                <div className="flex justify-between items-center text-lg font-semibold">
                  <span>Total Amount ({watchedCurrency}):</span>
                  <span>{formatCurrencyAmount(taxSummary().grand, watchedCurrency)}</span>
                </div>
                {watchedCurrency !== 'IDR' && effectiveRate && (
                  <div className="flex justify-between items-center text-sm text-gray-500 dark:text-gray-400">
                    <span>{isNotDraft ? 'Ekuivalen IDR (kurs terkunci):' : 'Estimasi IDR:'}</span>
                    <span>≈ {formatRupiah(taxSummary().grand * effectiveRate)}</span>
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* Form Actions */}
        <div className="flex justify-end gap-4 flex-wrap">
          <button
            type="button"
            onClick={() => navigate('/app/purchasing/purchase-orders')}
            className="btn-secondary"
            disabled={isLoading}
          >{t('common.cancel')}</button>
          <button
            type="submit"
            className="btn-primary"
            disabled={isLoading}
          >
            {isLoading ? (isEdit ? 'Saving...' : 'Creating...') : (isEdit ? 'Save Changes' : 'Create Purchase Order')}
          </button>
        </div>
      </form>

      {/* Quick Tips */}
      <div className="card p-4 bg-green-50 border border-green-200 dark:bg-green-900/20 dark:border-green-800">
        <h4 className="font-medium text-green-900 mb-2 dark:text-green-200">💡 Purchasing Tips</h4>
        <ul className="text-sm text-green-800 space-y-1 dark:text-green-300">
          <li>• Verify supplier information and payment terms before creating PO</li>
          <li>• Check current market prices for accurate cost estimation</li>
          <li>• Set realistic required dates considering supplier lead times</li>
          <li>• Only select products marked as "purchasable" in product master</li>
        </ul>
      </div>
    </div>
  )
}
