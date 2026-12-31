import { PendingAttachments, uploadAttachments } from '../../components/AttachmentsPanel'
import React, { useState, useEffect } from 'react'
import { reloadList, useItemsChanged } from '../../utils/itemsChanged';
import { useFormDraft } from '../../workspace/drafts'
import { useNavigate, useParams } from 'react-router-dom'
import { useLanguage } from '../../contexts/LanguageContext';
import { useForm, useFieldArray } from 'react-hook-form'
import toast from 'react-hot-toast'
import axiosInstance from '../../utils/axiosConfig'
import SearchableSelect from '../../components/SearchableSelect'
import ShortageRow, { MaterialShortage } from '../../components/Sales/ShortageRow'
import {
  useCreateSalesOrderMutation,
  useUpdateSalesOrderMutation,
  useGetSalesOrderQuery,
  useGetCustomersQuery,
  useLazyCalculatePricingQuery
} from '../../services/api'
import {
  PlusIcon,
  TrashIcon,
  CheckCircleIcon,
  ExclamationTriangleIcon,
  ClipboardDocumentListIcon
} from '@heroicons/react/24/outline';
import NumberInput from '../../components/ui/NumberInput'
import PilihanPpn from '../../components/Sales/PilihanPpn'
import { ModePpn, pecahPpn } from '../../utils/ppn'
import { labelHari, SYARAT_BAYAR, syaratDariHari } from '../../utils/syaratBayar'
interface SalesOrderFormData {
  customer_id: number
  order_date: string
  required_date?: string
  order_number?: string
  customer_po_number?: string
  expired_date?: string
  priority?: string
  notes?: string
  shipping_cost?: number
  shipping_ppn_code?: string
  tax_mode?: ModePpn
  untuk_produksi?: boolean
  payment_terms?: string
  items: {
    product_id: number
    quantity: number
    unit_price: number
    discount_percent?: number
    discount_tiers?: string
    uom?: string
    description?: string
    customer_po_number?: string
    po_rincian?: { po_number: string; qty: number }[]
  }[]
}

const effectiveDiscount = (tiers?: string, pct?: number) => {
  if (tiers && String(tiers).trim()) {
    const parts = String(tiers).replace('%', '').split('+').map(x => parseFloat(x.trim().replace(',', '.'))).filter(x => !isNaN(x))
    return (1 - parts.reduce((k, d) => k * (1 - d / 100), 1)) * 100
  }
  return Number(pct) || 0
}

interface BOMInfo {
  [productId: number]: {
    hasBOM: boolean
    bom_number?: string
    version?: number
    total_cost?: number
    items_count?: number
  }
}

interface BOMProduct {
  id: number;
  product_id: number;
  product_code: string;
  product_name: string;
  bom_number: string;
  version: number;
  batch_size: number;
  batch_uom: string;
  total_cost: number;
  total_materials: number;
  pack_per_carton: number;
  // Optional product details
  primary_uom?: string;
  price?: number;
  category?: string;
}

interface MaterialRequirements {
  product_id: number;
  product_name: string;
  quantity: number;
  total_shortage_items: number;
  total_shortage_cost: number;
  shortage_items: MaterialShortage[];
  has_sufficient_stock: boolean;
}

export default function SalesOrderForm() {
    const { t } = useLanguage();

const navigate = useNavigate()
  const [attFiles, setAttFiles] = useState<File[]>([])
  const { id } = useParams<{ id: string }>()
  const isEdit = Boolean(id)
  const [isLoading, setIsLoading] = useState(false)
  const [bomProducts, setBomProducts] = useState<BOMProduct[]>([])
  const [bomInfo, setBomInfo] = useState<BOMInfo>({})
  const [sellable, setSellable] = useState<any[]>([])
  const [materialRequirements, setMaterialRequirements] = useState<MaterialRequirements[]>([])
  const [loadingMRP, setLoadingMRP] = useState(false)
  const [showMRPPanel, setShowMRPPanel] = useState(false)

  const { data: customers } = useGetCustomersQuery({ per_page: 1000 })
  const { data: existingOrder, isLoading: isLoadingOrder } = useGetSalesOrderQuery(id!, { skip: !isEdit })
  const [createOrder] = useCreateSalesOrderMutation()
  const [updateOrder] = useUpdateSalesOrderMutation()
  const [fetchPricing] = useLazyCalculatePricingQuery()
  const [uomCodes, setUomCodes] = useState<string[]>([])
  useEffect(() => {
    axiosInstance.get('/api/uom/units')
      .then(r => setUomCodes((r.data?.units || []).map((u: any) => u.code).filter(Boolean)))
      .catch(() => setUomCodes([]))
  }, [])

  const { register, control, handleSubmit, watch, reset, setValue, getValues, formState: { errors } } = useForm<SalesOrderFormData>({
    defaultValues: {
      order_date: new Date().toISOString().split('T')[0],
      priority: 'normal',
      shipping_cost: 0,
      shipping_ppn_code: 'Y',
      tax_mode: 'exclude',
      untuk_produksi: false,
      payment_terms: '',
      items: [{ product_id: 0, quantity: 1, unit_price: 0, discount_percent: 0, discount_tiers: '', uom: 'PCS', description: '' }]
    }
  })

  // Pre-fill the form once the existing order arrives (edit mode only)
  useEffect(() => {
    if (isEdit && existingOrder) {
      reset({
        customer_id: existingOrder.customer_id,
        order_date: existingOrder.order_date ? existingOrder.order_date.split('T')[0] : new Date().toISOString().split('T')[0],
        required_date: existingOrder.required_date ? existingOrder.required_date.split('T')[0] : undefined,
        order_number: existingOrder.order_number || '',
        customer_po_number: existingOrder.customer_po_number || '',
        expired_date: existingOrder.expired_date ? existingOrder.expired_date.split('T')[0] : undefined,
        priority: existingOrder.priority || 'normal',
        notes: existingOrder.notes || '',
        shipping_cost: existingOrder.shipping_cost || 0,
        shipping_ppn_code: existingOrder.shipping_ppn_code || 'Y',
        tax_mode: existingOrder.tax_mode || 'exclude',
        untuk_produksi: !!existingOrder.untuk_produksi,
        payment_terms: existingOrder.payment_terms || '',
        items: (existingOrder.items || []).map((item: any) => ({
          product_id: item.product_id,
          quantity: item.quantity,
          unit_price: item.unit_price,
          discount_percent: item.discount_percent || 0,
          discount_tiers: item.discount_tiers || '',
          uom: item.uom || 'PCS',
          description: item.description || '',
          // Dibawa apa adanya supaya edit SO tidak menghapus nomor PO dan
          // rincian qty per PO. Server membuang rinciannya sendiri kalau qty
          // barisnya sudah diubah dan jumlahnya tidak lagi cocok.
          customer_po_number: item.customer_po_number || undefined,
          po_rincian: item.po_rincian || undefined,
        }))
      })
    }
  }, [isEdit, existingOrder, reset])

  const { fields, append, remove } = useFieldArray({
    control,
    name: 'items'
  })
  const discardDraft = useFormDraft({ watch, getValues, reset }, !isEdit)

  const watchedItems = watch('items')

  // Fetch BOM products for dropdown
  useEffect(() => {
    fetchBOMProducts()
    axiosInstance.get('/api/products', { params: { all: true, is_active: true } })
      .then((r) => setSellable((r.data?.products || []).filter((p: any) => p.is_sellable !== false)))
      .catch(() => toast.error('Gagal memuat daftar produk'))
  }, [])

  // Items added while this form is open can be picked right away.
  useItemsChanged(() => reloadList('/api/products?all=true&is_active=true', (d) => setSellable((d.products || []).filter((p: any) => p.is_sellable !== false))));

  const fetchBOMProducts = async () => {
    try {
      const response = await axiosInstance.get('/api/production/boms?all=true')

      {
        const data = response.data
        const bomMap: BOMInfo = {}
        const products: BOMProduct[] = []
        
        // Map BOMs to products - only active BOMs
        data.boms?.forEach((bom: any) => {
          if (bom.is_active) {
            bomMap[bom.product_id] = {
              hasBOM: true,
              bom_number: bom.bom_number,
              version: bom.version,
              total_cost: bom.total_cost,
              items_count: bom.total_materials
            }
            products.push({
              id: bom.id,
              product_id: bom.product_id,
              product_code: bom.product_code,
              product_name: bom.product_name,
              bom_number: bom.bom_number,
              version: bom.version,
              batch_size: bom.batch_size,
              batch_uom: bom.batch_uom,
              total_cost: bom.total_cost,
              total_materials: bom.total_materials,
              pack_per_carton: bom.pack_per_carton || 1
            })
          }
        })
        
        setBomInfo(bomMap)
        setBomProducts(products)
      }
    } catch (error) {
      console.error('Error fetching BOM products:', error)
    }
  }

  // Check Material Requirements for all items
  const checkMaterialRequirements = async () => {
    const validItems = watchedItems.filter(item => item.product_id && item.quantity > 0)
    console.log('MRP Check - Valid items:', validItems)
    console.log('MRP Check - BOM Products:', bomProducts)
    
    if (validItems.length === 0) {
      setMaterialRequirements([])
      return
    }

    setLoadingMRP(true)
    setShowMRPPanel(true) // Show panel immediately when checking
    try {
      const requirements: MaterialRequirements[] = []
      
      for (const item of validItems) {
        // Convert to number for comparison since select value is string
        const itemProductId = parseInt(item.product_id.toString())
        const bomProduct = bomProducts.find(p => p.product_id === itemProductId)
        console.log('MRP Check - Looking for product_id:', itemProductId, '(original:', item.product_id, ') Found:', bomProduct)
        if (!bomProduct) continue
        
        // Calculate cartons needed (quantity is in PCS, BOM is per carton)
        const cartonsNeeded = item.quantity / (bomProduct.pack_per_carton || 1)
        console.log('MRP Check - Cartons needed:', cartonsNeeded, 'for BOM ID:', bomProduct.id)
        
        // Fetch shortage analysis
        const url = `/api/production/boms/${bomProduct.id}/shortage-analysis?production_qty=${cartonsNeeded}`
        console.log('MRP Check - Fetching:', url)
        
        try {
          const response = await axiosInstance.get(url)
          const data = response.data
          console.log('MRP Check - Response data:', data)
          requirements.push({
            product_id: bomProduct.product_id,
            product_name: bomProduct.product_name,
            quantity: item.quantity,
            total_shortage_items: data.total_shortage_items || 0,
            total_shortage_cost: data.total_shortage_cost || 0,
            shortage_items: data.shortage_items || [],
            has_sufficient_stock: (data.total_shortage_items || 0) === 0
          })
        } catch (err) {
          console.error('MRP Check - Error response:', err)
        }
      }
      
      console.log('MRP Check - Final requirements:', requirements)
      setMaterialRequirements(requirements)
    } catch (error) {
      console.error('Error checking material requirements:', error)
    } finally {
      setLoadingMRP(false)
    }
  }

  // Debounced MRP check when items change
  useEffect(() => {
    const timer = setTimeout(() => {
      const hasValidItems = watchedItems.some(item => item.product_id && item.quantity > 0)
      if (hasValidItems && bomProducts.length > 0) {
        checkMaterialRequirements()
      }
    }, 800)
    
    return () => clearTimeout(timer)
  }, [watchedItems, bomProducts])

  const formatRupiah = (amount: number) => {
    return new Intl.NumberFormat('id-ID', {
      style: 'currency',
      currency: 'IDR',
      minimumFractionDigits: 0,
      maximumFractionDigits: 2
    }).format(amount)
  }

  const calculateItemTotal = (index: number) => {
    const item = watchedItems[index]
    if (!item) return 0
    const subtotal = (item.quantity || 0) * (item.unit_price || 0)
    const discount = subtotal * (effectiveDiscount(item.discount_tiers, item.discount_percent) / 100)
    return subtotal - discount
  }

  const watchedShippingCost = watch('shipping_cost')
  const watchedShippingPpnCode = watch('shipping_ppn_code')
  const watchedTerms = watch('payment_terms')
  const modePpn = (watch('tax_mode') || 'exclude') as ModePpn

  // Mirrors backend utils.tax_helpers.PPN_RATE_MAP - display-only, the
  // server recomputes authoritatively (SAP-equivalence plan item #3).
  const SHIPPING_PPN_RATE_MAP: Record<string, number> = { Y: 11, A: 1.1, B: 1.2, L: 12 }

  const calculateShippingTax = () => {
    const rate = SHIPPING_PPN_RATE_MAP[watchedShippingPpnCode || ''] || 0
    return pecahPpn(Number(watchedShippingCost) || 0, 0, rate, modePpn).ppn
  }

  // Same split as the printed order: DPP after discount, PPN from each
  // product's own code (as the server does on save), then the total.
  const ringkasan = (() => {
    let bruto = 0
    let dppBarang = 0
    let ppnBarang = 0
    watchedItems.forEach((item) => {
      const kode = sellable.find((p: any) => p.id === Number(item?.product_id))?.ppn_code
      const tarif = SHIPPING_PPN_RATE_MAP[kode || ''] || (modePpn === 'include' ? 11 : 0)
      const b = pecahPpn((Number(item?.quantity) || 0) * (Number(item?.unit_price) || 0),
        effectiveDiscount(item?.discount_tiers, item?.discount_percent), tarif, modePpn)
      bruto += b.bruto
      dppBarang += b.dpp
      ppnBarang += b.ppn
    })
    const ongkir = Number(watchedShippingCost) || 0
    const ppnOngkir = calculateShippingTax()
    const dpp = dppBarang + ongkir - (modePpn === 'include' ? ppnOngkir : 0)
    const ppn = ppnBarang + ppnOngkir
    return { bruto, diskon: bruto - dppBarang, dpp, ppn, total: dpp + ppn }
  })()

  const onSubmit = async (data: SalesOrderFormData) => {
    setIsLoading(true)
    try {
      // Validate items
      const validItems = data.items.filter(item =>
        item.product_id && item.quantity > 0 && item.unit_price > 0
      )

      if (validItems.length === 0) {
        toast.error('Please add at least one valid item')
        return
      }

      const normalizedItems = validItems.map(item => ({
        ...item,
        product_id: parseInt(item.product_id.toString()),
        quantity: parseFloat(item.quantity.toString()),
        unit_price: parseFloat(item.unit_price.toString()),
        uom: item.uom || undefined,
        description: (item.description || '').trim() || undefined,
        discount_tiers: item.discount_tiers && String(item.discount_tiers).trim() ? String(item.discount_tiers).trim() : undefined,
        discount_percent: effectiveDiscount(item.discount_tiers, item.discount_percent)
      }))

      if (isEdit) {
        try {
          await updateOrder({
            id: id!,
            customer_id: parseInt(data.customer_id.toString()),
            required_date: data.required_date,
            order_number: data.order_number,
            customer_po_number: data.customer_po_number || '',
            expired_date: data.expired_date || '',
            priority: data.priority,
            notes: data.notes,
            shipping_cost: parseFloat((data.shipping_cost || 0).toString()),
            shipping_ppn_code: data.shipping_ppn_code || null,
            tax_mode: data.tax_mode,
            untuk_produksi: !!data.untuk_produksi,
            payment_terms: data.payment_terms || '',
            items: normalizedItems
          }).unwrap()
          await uploadAttachments('sales_order', id, attFiles)
          toast.success('Sales Order updated successfully!')
          navigate('/app/sales/orders')
        } catch (error: any) {
          // 409 = specific item(s) blocked because a linked SPK already started
          if (error.status === 409 && error.data?.blocked_items) {
            toast.error(error.data.error || 'Sebagian item tidak bisa diedit karena SPK terkait sudah berjalan', { duration: 8000 })
          } else {
            toast.error(error.data?.error || 'Failed to update sales order')
          }
        } finally {
          setIsLoading(false)
        }
        return
      }

      const result = await createOrder({
        ...data,
        customer_id: parseInt(data.customer_id.toString()),
        shipping_cost: parseFloat((data.shipping_cost || 0).toString()),
        shipping_ppn_code: data.shipping_ppn_code || null,
        items: normalizedItems
      }).unwrap()

      // Check for material shortage and auto-create PO
      const hasShortage = materialRequirements.some(r => !r.has_sufficient_stock)
      if (hasShortage && result.order_id) {
        try {
          // Collect all shortage items
          const allShortageItems = materialRequirements
            .filter(r => !r.has_sufficient_stock)
            .flatMap(r => r.shortage_items.map(item => ({
              ...item,
              material_id: item.item_code ? undefined : undefined, // Will be resolved by backend
              item_name: item.item_name,
              item_code: item.item_code,
              shortage_quantity: item.shortage_quantity,
              unit_cost: item.unit_cost || 0,
              supplier_name: item.supplier_name
            })))
          
          // Call MRP to create PO
          const poResponse = await axiosInstance.post('/api/mrp/check-and-create-po', {
            items: validItems.map(item => ({
              product_id: parseInt(item.product_id.toString()),
              quantity: parseFloat(item.quantity.toString())
            })),
            reference_type: 'sales_order',
            reference_id: result.order_id,
            reference_number: result.order_number,
            auto_create_po: true
          })

          {
            const poResult = poResponse.data
            if (poResult.purchase_orders && poResult.purchase_orders.length > 0) {
              toast.success(
                `${poResult.purchase_orders.length} Purchase Order(s) auto-created for material shortage!`,
                { duration: 5000 }
              )
            }
          }
        } catch (poError) {
          console.error('Error creating PO from shortage:', poError)
          toast.error('Warning: Could not auto-create Purchase Order for shortage')
        }
      }
      
      await uploadAttachments('sales_order', (result as any).order_id, attFiles)
      toast.success(`Sales Order ${result.order_number || ''} ${(result as any).auto_approved ? 'dibuat dan dikonfirmasi' : 'berhasil dibuat'}`)
      discardDraft()
      navigate('/app/sales/orders')
    } catch (error: any) {
      toast.error(error.data?.error || 'Failed to create sales order')
    } finally {
      setIsLoading(false)
    }
  }

  const addItem = () => {
    append({ product_id: 0, quantity: 1, unit_price: 0, discount_percent: 0, discount_tiers: '', uom: 'PCS', description: '' })
  }

  const getProductById = (productId: number | string) => {
    const id = parseInt(productId?.toString() || '0')
    const fromBom = bomProducts.find((p) => p.product_id === id)
    if (fromBom) return fromBom
    const p = sellable.find((x: any) => x.id === id)
    return p ? ({ product_id: p.id, product_code: p.code, product_name: p.name } as any) : undefined
  }

  const getProductBOMInfo = (productId: number | string) => {
    const id = parseInt(productId?.toString() || '0')
    return bomInfo[id] || { hasBOM: false }
  }

  const selectedCustomer = customers?.customers?.find((c: any) => c.id == watch('customer_id'))

  // Pricing Procedure (SAP SD concept, 2026-09-14) - previously unit_price was
  // manually typed with zero server-side lookup. Now, when a product is picked
  // (or already-picked and the customer changes), fetch the calculated price
  // (customer special price if one exists via Customer-Material Info Record,
  // else Product.price, with any active PricingCondition discounts/surcharges/tax
  // applied) and prefill unit_price/discount_percent - still fully editable after.
  const handleProductPricing = async (index: number, productId: number) => {
    if (!productId) return
    const customerId = watch('customer_id')
    const quantity = watch(`items.${index}.quantity`) || 1
    try {
      const result = await fetchPricing({ product_id: productId, customer_id: customerId || undefined, quantity }).unwrap()
      setValue(`items.${index}.unit_price`, result.unit_price)
      setValue(`items.${index}.discount_percent`, result.discount_percent || 0)
      setValue(`items.${index}.discount_tiers`, result.discount_percent ? String(result.discount_percent) : '')
      if (result.moq_warning) {
        toast.error(result.moq_warning)
      }
      if (result.customer_material_code) {
        toast.success(`Kode barang customer: ${result.customer_material_code}`)
      }
    } catch (e) {
      // Silent - pricing lookup is a convenience prefill, not a required step
    }
  }

  if (isEdit && isLoadingOrder) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600"></div>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center flex-wrap justify-between gap-3">
        <div>
          <div className="fn-label mb-1.5">PENJUALAN · PESANAN PENJUALAN</div>
          <h1 className="text-[28px] font-semibold text-gray-900 dark:text-white tracking-tight leading-tight">{isEdit ? 'Edit Sales Order' : 'Buat pesanan penjualan'}</h1>
          <p className="text-gray-600 dark:text-gray-300">{isEdit ? 'Update an existing sales order' : 'Create a new sales order for customer'}</p>
        </div>
        <button
          onClick={() => navigate('/app/sales/orders')}
          className="btn-secondary"
        >
          Back to List
        </button>
      </div>

      <form onSubmit={handleSubmit(onSubmit)} className="space-y-6">
<PendingAttachments files={attFiles} onChange={setAttFiles} entityType="sales_order" entityId={isEdit ? id : undefined} />
        {/* Header Information */}
        <div className="card p-6">
          <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-4">Order Information</h3>
          
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                Customer *
              </label>
              <input type="hidden" {...register('customer_id', { required: 'Pelanggan wajib dipilih' })} />
              <SearchableSelect
                options={(customers?.customers || []).map((x: any) => ({ id: x.id, name: `${x.code} - ${x.company_name}` }))}
                value={watch('customer_id') ? Number(watch('customer_id')) : null}
                onChange={(v) => {
                  setValue('customer_id', (v ?? '') as any, { shouldValidate: true, shouldDirty: true })
                  const c = customers?.customers?.find((x: any) => x.id === Number(v))
                  setValue('payment_terms', syaratDariHari(c?.payment_terms_days), { shouldDirty: true })
                }}
                placeholder="Select a customer"
                className="w-full"
              />
              {errors.customer_id && (
                <p className="mt-1 text-sm text-red-600 dark:text-red-400">{errors.customer_id.message}</p>
              )}
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                No. SO
              </label>
              <input type="text" {...register('order_number')} className="input-field" placeholder="Otomatis bila dikosongkan" />
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                No. PO Pelanggan
              </label>
              <input type="text" {...register('customer_po_number')} className="input-field" />
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                Tgl Expired PO
              </label>
              <input type="date" {...register('expired_date')} className="input-field" />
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
                min={new Date().toISOString().split('T')[0]}
              />
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
              </label>
              <select {...register('priority')} className="input-field">
                <option value="low">Low</option>
                <option value="normal">Normal</option>
                <option value="high">High</option>
                <option value="urgent">Urgent</option>
              </select>
            </div>

            <div>
              <label htmlFor="so-top" className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                Syarat Pembayaran (TOP)
              </label>
              <select id="so-top" {...register('payment_terms')} className="input-field">
                <option value="">Ikut data pelanggan{selectedCustomer ? ` (${labelHari(selectedCustomer.payment_terms_days)})` : ''}</option>
                {watchedTerms && !SYARAT_BAYAR[watchedTerms] && <option value={watchedTerms}>{watchedTerms}</option>}
                {Object.entries(SYARAT_BAYAR).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
              </select>
            </div>

            <label className="flex items-start gap-3 md:col-span-2">
              <input type="checkbox" {...register('untuk_produksi')} className="mt-1 h-4 w-4 rounded border-gray-300" />
              <span className="text-sm text-gray-700 dark:text-gray-200">
                <span className="font-medium">Untuk produksi</span>
                <span className="block text-xs text-gray-500 dark:text-gray-400">Centang kalau barangnya harus diproduksi. Pesanan ini lalu muncul di Rencana Bulanan PPIC.</span>
              </span>
            </label>

            <div className="md:col-span-2">
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
              </label>
              <textarea
                {...register('notes')}
                rows={3}
                className="input-field"
                placeholder="Additional notes or special instructions..."
              />
            </div>
          </div>

          {/* Customer Info Display */}
          {selectedCustomer && (
            <div className="mt-4 p-4 bg-blue-50 border border-blue-200 rounded-lg dark:bg-blue-900/20 dark:border-blue-800">
              <h4 className="font-medium text-blue-900 mb-2 dark:text-blue-200">Informasi Pelanggan</h4>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-4 text-sm">
                <div>
                  <span className="text-blue-600 dark:text-blue-400">Type:</span>
                  <p className="font-medium">{selectedCustomer.customer_type?.replace('_', ' ')}</p>
                </div>
                <div>
                  <span className="text-blue-600 dark:text-blue-400">Credit Limit:</span>
                  <p className="font-medium">Rp {selectedCustomer.credit_limit?.toLocaleString() || '0'}</p>
                </div>
                <div>
                  <span className="text-blue-600 dark:text-blue-400">TOP pelanggan:</span>
                  <p className="font-medium">{labelHari(selectedCustomer.payment_terms_days)}</p>
                </div>
                <div>
                  <span className="text-blue-600 dark:text-blue-400">Contact:</span>
                  <p className="font-medium">{selectedCustomer.contact_person || 'N/A'}</p>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Items */}
        <div className="card p-6">
          <div className="flex justify-between items-center mb-4">
            <h3 className="text-lg font-medium text-gray-900 dark:text-white">Order Items</h3>
            <div className="flex gap-2 flex-wrap">
              <button
                type="button"
                onClick={() => {
                  setShowMRPPanel(true);
                  checkMaterialRequirements();
                }}
                disabled={loadingMRP}
                className="px-4 py-2 bg-orange-500 text-white rounded-lg hover:bg-orange-600 disabled:opacity-50 inline-flex items-center gap-2"
              >
                {loadingMRP ? (
                  <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white"></div>
                ) : (
                  <ClipboardDocumentListIcon className="h-4 w-4" />
                )}
                Cek Material
              </button>
              <button
                type="button"
                onClick={addItem}
                className="btn-secondary inline-flex items-center gap-2"
              >
                <PlusIcon className="h-4 w-4" />
                Add Item
              </button>
            </div>
          </div>

          <div className="space-y-4">
            {fields.map((field, index) => {
              const selectedProduct = getProductById(watchedItems[index]?.product_id)
              
              return (
                <div key={field.id} className="border border-gray-200 dark:border-gray-700 rounded-lg p-4">
                  <div className="grid grid-cols-1 md:grid-cols-8 gap-4 items-end">
                    <div className="md:col-span-2">
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                        Product *
                      </label>
                      <SearchableSelect
                        options={sellable.map((product: any) => ({
                          id: product.id,
                          code: product.code,
                          name: product.name
                        }))}
                        value={watchedItems[index]?.product_id || null}
                        onChange={(value) => {
                          setValue(`items.${index}.product_id`, value as any, { shouldValidate: true })
                          if (value) {
                            const bp: any = sellable.find((x: any) => x.id === value)
                            const prevName = (getProductById(watchedItems[index]?.product_id)?.product_name || '').trim()
                            const curDesc = (watchedItems[index]?.description || '').trim()
                            if (!curDesc || curDesc === prevName) setValue(`items.${index}.description`, bp?.name || '', { shouldDirty: true })
                            if (bp?.primary_uom) setValue(`items.${index}.uom`, bp.primary_uom, { shouldDirty: true })
                            handleProductPricing(index, value as number)
                          }
                        }}
                        placeholder="Select product"
                        className="w-full"
                        required
                      />
                    </div>

                    <div className="md:col-span-6">
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">Keterangan</label>
                      <input
                        type="text"
                        className="input-field"
                        placeholder="Terisi nama barang, bisa diubah"
                        {...register(`items.${index}.description` as const)}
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
                      />
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">Satuan</label>
                      <select {...register(`items.${index}.uom` as const)} className="input-field">
                        {Array.from(new Set([watchedItems[index]?.uom, selectedProduct?.primary_uom, ...uomCodes].filter(Boolean) as string[])).map((u) => (
                          <option key={u} value={u}>{u}</option>
                        ))}
                      </select>
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                        Unit Price *
                      </label>
                      <NumberInput currency
                        step="0.01"
                        min="0"
                        {...register(`items.${index}.unit_price` as const, {
                          required: 'Unit price is required',
                          min: { value: 0, message: 'Price must be non-negative' }
                        })}
                        className="input-field"
                        placeholder={selectedProduct?.price?.toString() || '0.00'}
                      />
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">
                        Diskon % (bertingkat)
                      </label>
                      <input
                        type="text"
                        inputMode="decimal"
                        {...register(`items.${index}.discount_tiers` as const)}
                        className="input-field"
                        placeholder="mis. 10+5+2"
                      />
                      {String(watchedItems[index]?.discount_tiers || '').includes('+') && (
                        <p className="text-xs text-gray-500 mt-1 dark:text-gray-400">Efektif {effectiveDiscount(watchedItems[index]?.discount_tiers).toFixed(2)}%</p>
                      )}
                    </div>

                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-200 mb-2">{t('common.total')}</label>
                      <div className="input-field bg-gray-50 dark:bg-gray-900">
                        Rp {calculateItemTotal(index).toLocaleString()}
                      </div>
                    </div>

                    <div>
                      {fields.length > 1 && (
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

                  {/* Product Info */}
                  {selectedProduct && (
                    <div className="mt-3 space-y-2">
                      <div className="p-3 bg-green-50 border border-green-200 rounded-lg dark:bg-green-900/20 dark:border-green-800">
                        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 text-sm">
                          <div>
                            <span className="text-green-600 dark:text-green-400">Category:</span>
                            <p className="font-medium">{selectedProduct.category || 'N/A'}</p>
                          </div>
                          <div>
                            <span className="text-green-600 dark:text-green-400">Stock Available:</span>
                            <p className="font-medium">Check inventory</p>
                          </div>
                          <div>
                            <span className="text-green-600 dark:text-green-400">List Price:</span>
                            <p className="font-medium">Rp {selectedProduct.price?.toLocaleString()}</p>
                          </div>
                        </div>
                      </div>
                      
                      {/* BOM Availability Indicator */}
                      {(() => {
                        const bomData = getProductBOMInfo(selectedProduct.product_id)
                        return bomData.hasBOM ? (
                          <div className="p-3 bg-blue-50 border border-blue-200 rounded-lg dark:bg-blue-900/20 dark:border-blue-800">
                            <div className="flex items-center gap-2 mb-2">
                              <CheckCircleIcon className="h-5 w-5 text-blue-600 dark:text-blue-400" />
                              <span className="text-sm font-medium text-blue-900 dark:text-blue-200">
                                BOM Available - Production Ready
                              </span>
                            </div>
                            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 text-xs text-blue-700 dark:text-blue-300">
                              <div>
                                <span className="font-medium">BOM:</span> {bomData.bom_number} (v{bomData.version})
                              </div>
                              <div>
                                <span className="font-medium">Materials:</span> {bomData.items_count} items
                              </div>
                              <div>
                                <span className="font-medium">BOM Cost:</span> {formatRupiah(bomData.total_cost || 0)}
                              </div>
                            </div>
                          </div>
                        ) : (
                          <div className="p-3 bg-yellow-50 border border-yellow-200 rounded-lg dark:bg-yellow-900/20 dark:border-yellow-800">
                            <div className="flex items-center gap-2">
                              <ExclamationTriangleIcon className="h-5 w-5 text-yellow-600 dark:text-yellow-400" />
                              <span className="text-sm font-medium text-yellow-900 dark:text-yellow-200">
                                No BOM - Manual production planning required
                              </span>
                            </div>
                          </div>
                        )
                      })()}
                    </div>
                  )}
                </div>
              )
            })}
          </div>

          {/* MRP Material Requirements Panel - Inside Order Items Card */}
          {(materialRequirements.length > 0 || loadingMRP || showMRPPanel) && (
            <div className="mt-6 pt-4 border-t border-orange-200 bg-orange-50 -mx-6 px-6 pb-4 dark:bg-orange-900/20 dark:border-orange-800">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white flex items-center gap-2">
                <svg className="h-5 w-5 text-orange-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z" />
                </svg>
                MRP - Material Requirements Check
              </h3>
              <button
                type="button"
                onClick={() => setShowMRPPanel(!showMRPPanel)}
                className="text-sm text-blue-600 hover:text-blue-800 dark:text-blue-400"
              >
                {showMRPPanel ? 'Hide Details' : 'Show Details'}
              </button>
            </div>

            {loadingMRP ? (
              <div className="flex items-center gap-2 text-gray-600 dark:text-gray-300">
                <div className="animate-spin rounded-full h-5 w-5 border-b-2 border-blue-600"></div>
                Checking material availability...
              </div>
            ) : (
              <>
                {/* Summary */}
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 mb-4">
                  <div className={`p-4 rounded-lg ${
                    materialRequirements.every(r => r.has_sufficient_stock) 
                      ? 'bg-green-50 border border-green-200 dark:bg-green-900/20 dark:border-green-800' 
                      : 'bg-red-50 border border-red-200 dark:bg-red-900/20 dark:border-red-800'
                  }`}>
                    <p className="text-sm text-gray-600 dark:text-gray-300">Material Status</p>
                    <p className={`text-lg font-bold ${
                      materialRequirements.every(r => r.has_sufficient_stock) 
                        ? 'text-green-700 dark:text-green-300' 
                        : 'text-red-700 dark:text-red-300'
                    }`}>
                      {materialRequirements.every(r => r.has_sufficient_stock) 
                        ? '✓ All Available' 
                        : '⚠ Shortage Detected'}
                    </p>
                  </div>
                  <div className="p-4 bg-orange-50 border border-orange-200 rounded-lg dark:bg-orange-900/20 dark:border-orange-800">
                    <p className="text-sm text-gray-600 dark:text-gray-300">Total Shortage Items</p>
                    <p className="text-lg font-bold text-orange-700 dark:text-orange-300">
                      {materialRequirements.reduce((sum, r) => sum + r.total_shortage_items, 0)} items
                    </p>
                  </div>
                  <div className="p-4 bg-blue-50 border border-blue-200 rounded-lg dark:bg-blue-900/20 dark:border-blue-800">
                    <p className="text-sm text-gray-600 dark:text-gray-300">Est. Shortage Cost</p>
                    <p className="text-lg font-bold text-blue-700 dark:text-blue-300">
                      {formatRupiah(materialRequirements.reduce((sum, r) => sum + r.total_shortage_cost, 0))}
                    </p>
                  </div>
                </div>

                {/* Detailed Requirements */}
                {showMRPPanel && materialRequirements.map((req, idx) => (
                  <div key={idx} className="mb-4 border rounded-lg overflow-hidden">
                    <div className={`px-4 py-3 flex items-center justify-between ${
                      req.has_sufficient_stock ? 'bg-green-100 dark:bg-green-900/30' : 'bg-red-100 dark:bg-red-900/30'
                    }`}>
                      <div className="flex items-center gap-2">
                        {req.has_sufficient_stock ? (
                          <CheckCircleIcon className="h-5 w-5 text-green-600 dark:text-green-400" />
                        ) : (
                          <ExclamationTriangleIcon className="h-5 w-5 text-red-600 dark:text-red-400" />
                        )}
                        <span className="font-medium">{req.product_name}</span>
                        <span className="text-sm text-gray-600 dark:text-gray-300">({req.quantity.toLocaleString()} pcs)</span>
                      </div>
                      <span className={`text-sm font-medium ${
                        req.has_sufficient_stock ? 'text-green-700 dark:text-green-300' : 'text-red-700 dark:text-red-300'
                      }`}>
                        {req.has_sufficient_stock ? 'Stock OK' : `${req.total_shortage_items} shortage`}
                      </span>
                    </div>
                    
                    {!req.has_sufficient_stock && req.shortage_items.length > 0 && (
                      <div className="p-4 bg-white dark:bg-gray-800">
                        <div className="overflow-x-auto">
                          <table className="w-full text-sm">
                            <thead>
                              <tr className="text-left text-gray-500 dark:text-gray-400 border-b">
                                <th className="pb-2">Material</th>
                                <th className="pb-2 text-right">Required</th>
                                <th className="pb-2 text-right">Available</th>
                                <th className="pb-2 text-right">Shortage</th>
                                <th className="pb-2">Supplier</th>
                              </tr>
                            </thead>
                            <tbody>
                              {req.shortage_items.map((item, i) => (
                                <ShortageRow key={i} item={item} depth={0} />
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}
                  </div>
                ))}

                {/* Action Info */}
                {!materialRequirements.every(r => r.has_sufficient_stock) && (
                  <div className="mt-4 p-4 bg-amber-50 border border-amber-200 rounded-lg dark:bg-amber-900/20 dark:border-amber-800">
                    <div className="flex items-start gap-3">
                      <ExclamationTriangleIcon className="h-6 w-6 text-amber-600 flex-shrink-0 mt-0.5 dark:text-amber-400" />
                      <div>
                        <p className="font-medium text-amber-800 dark:text-amber-300">Material Shortage Detected</p>
                        <p className="text-sm text-amber-700 mt-1 dark:text-amber-300">
                          When you submit this order, the system will automatically create a <strong>Purchase Requisition</strong> for 
                          the missing materials. The order will proceed to production once materials are received.
                        </p>
                        <p className="text-sm text-amber-600 mt-2 dark:text-amber-400">
                          Workflow: Sales Order → Purchase Requisition → PO → GRN → SPK → QC → Shipping
                        </p>
                      </div>
                    </div>
                  </div>
                )}
              </>
            )}
            </div>
          )}

          {/* Order Summary */}
          <div className="mt-6 pt-4 border-t">
            <div className="flex justify-end">
              <div className="w-full max-w-sm space-y-2">
                <PilihanPpn value={modePpn} onChange={(v) => setValue('tax_mode', v, { shouldDirty: true })} />
                <div className="flex justify-between text-sm text-gray-600 dark:text-gray-300">
                  <span>{modePpn === 'include' ? 'Subtotal (sebelum PPN)' : 'Subtotal'}</span>
                  <span className="tabular-nums">{formatRupiah(ringkasan.bruto)}</span>
                </div>
                {ringkasan.diskon > 0.004 && (
                  <div className="flex justify-between text-sm text-gray-600 dark:text-gray-300">
                    <span>Diskon</span>
                    <span className="tabular-nums">-{formatRupiah(ringkasan.diskon)}</span>
                  </div>
                )}
                <div className="flex justify-between items-center gap-3">
                  <label className="text-sm font-medium text-gray-700 dark:text-gray-200">
                    Biaya Kirim (Rp)
                  </label>
                  <NumberInput currency
                    step="0.01"
                    min="0"
                    {...register('shipping_cost')}
                    className="input w-32 text-right"
                    placeholder="0"
                  />
                </div>
                <div className={`justify-between items-center gap-3 ${modePpn === 'none' ? 'hidden' : 'flex'}`}>
                  <label className="text-sm font-medium text-gray-700 dark:text-gray-200">
                    Kode PPN Ongkir
                  </label>
                  <select {...register('shipping_ppn_code')} className="input w-32">
                    <option value="">Tidak ada</option>
                    <option value="Y">Y - 11%</option>
                    <option value="A">A - 1.1%</option>
                    <option value="B">B - 1.2%</option>
                    <option value="L">L - 12%</option>
                  </select>
                </div>
                <div className="flex justify-between text-sm text-gray-900 dark:text-white border-t pt-2">
                  <span>DPP</span>
                  <span className="tabular-nums">{formatRupiah(ringkasan.dpp)}</span>
                </div>
                {modePpn !== 'none' && <div className="flex justify-between text-sm text-gray-900 dark:text-white">
                  <span>{modePpn === 'include' ? 'PPN (termasuk)' : 'PPN'}</span>
                  <span className="tabular-nums">{formatRupiah(ringkasan.ppn)}</span>
                </div>}
                <div className="flex justify-between items-center text-lg font-semibold">
                  <span>Total</span>
                  <span className="tabular-nums">{formatRupiah(ringkasan.total)}</span>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Form Actions */}
        <div className="flex justify-end gap-4 flex-wrap">
          <button
            type="button"
            onClick={() => navigate('/app/sales/orders')}
            className="btn-secondary"
            disabled={isLoading}
          >{t('common.cancel')}</button>
          <button
            type="submit"
            className="btn-primary"
            disabled={isLoading}
          >
            {isLoading ? (isEdit ? 'Saving...' : 'Creating...') : (isEdit ? 'Save Changes' : 'Buat pesanan penjualan')}
          </button>
        </div>
      </form>

      {/* Sales Tips */}
      <div className="card p-4 bg-blue-50 border border-blue-200 dark:bg-blue-900/20 dark:border-blue-800">
        <h4 className="font-medium text-blue-900 mb-2 dark:text-blue-200">💡 Sales Tips</h4>
        <ul className="text-sm text-blue-800 space-y-1 dark:text-blue-300">
          <li>• Verify customer credit limit before processing large orders</li>
          <li>• Check product availability in inventory before confirming orders</li>
          <li>• Set realistic delivery dates considering production schedules</li>
          <li>• Apply appropriate discounts based on customer type and volume</li>
        </ul>
      </div>
    </div>
  )
}
