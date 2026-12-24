import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import MasterDataBarangTab from './MasterDataBarangTab'

const h = vi.hoisted(() => ({ save: vi.fn(), usage: vi.fn(), confirm: vi.fn() }))
const product = { id: 216, code: '4010129001', name: 'WETKINS 45S', description: '', material_type: 'finished_goods', primary_uom: 'PCK', is_active: true, cost: 1250.5, price: 2000 }

vi.mock('../../contexts/PermissionContext', () => ({ usePermissions: () => ({ hasPermission: () => true, isSuperAdmin: true }) }))
vi.mock('../../hooks/useBolehLihatHarga', () => ({ useBolehLihatHarga: () => true }))
vi.mock('../../components/ui/ConfirmDialog', () => ({ confirmDialog: h.confirm }))
vi.mock('../../services/api', async (original) => {
  const real: any = await original()
  const lazy = (fn: any) => () => [(...a: any[]) => ({ unwrap: async () => fn(...a) }), {}]
  const out: any = { ...real }
  for (const k of Object.keys(real)) {
    if (/^use.*Query$/.test(k)) out[k] = () => ({ data: undefined, isLoading: false, refetch: vi.fn() })
    if (/^use.*Mutation$/.test(k)) out[k] = lazy(vi.fn())
  }
  out.useGetProductsQuery = () => ({ data: { products: [product] }, isLoading: false, refetch: vi.fn() })
  out.useLazyGetProductQuery = lazy(async () => product)
  out.useLazyGetProductUsageQuery = lazy(h.usage)
  out.useLazyGetMaterialUsageQuery = lazy(h.usage)
  out.useLazyGetMaterialDetailQuery = lazy(vi.fn())
  out.useUpdateProductMutation = lazy(h.save)
  return out
})

async function openForm() {
  render(<MemoryRouter><MasterDataBarangTab /></MemoryRouter>)
  const row = (await screen.findByText('WETKINS 45S')).closest('tr')!
  fireEvent.click(row.querySelector('button')!)
  return (await screen.findByLabelText('Nama barang *')) as HTMLInputElement
}

describe('Edit barang di Master Data', () => {
  beforeEach(() => { h.save.mockReset(); h.usage.mockReset(); h.confirm.mockReset() })

  it('saves the new name and description', async () => {
    h.usage.mockResolvedValue({ usage: [] })
    fireEvent.change(await openForm(), { target: { value: ' HIJAB A ' } })
    fireEvent.change(screen.getByLabelText('Deskripsi'), { target: { value: 'Hijab hitam' } })
    fireEvent.click(screen.getByText('Simpan'))
    await waitFor(() => expect(h.save).toHaveBeenCalledWith(expect.objectContaining({ id: 216, name: 'HIJAB A', description: 'Hijab hitam' })))
    expect(h.confirm).not.toHaveBeenCalled()
  })

  it('asks first when the item is already used, and saves nothing if declined', async () => {
    h.usage.mockResolvedValue({ usage: [{ table: 'invoice_items', column: 'product_id', count: 3, sample_ids: [1] }] })
    h.confirm.mockResolvedValue(false)
    fireEvent.change(await openForm(), { target: { value: 'HIJAB A' } })
    fireEvent.click(screen.getByText('Simpan'))
    await waitFor(() => expect(h.confirm).toHaveBeenCalled())
    expect(h.save).not.toHaveBeenCalled()
  })

  it('shows the product cost in the list and saves a new one', async () => {
    h.usage.mockResolvedValue({ usage: [] })
    await openForm()
    expect(screen.getByText(/1\.250,50? \/ PCK/)).toBeTruthy()
    expect(screen.getByText(/2\.000/)).toBeTruthy()
    fireEvent.change(screen.getByLabelText(/Harga pokok per PCK/), { target: { value: '1300' } })
    fireEvent.click(screen.getByText('Simpan'))
    await waitFor(() => expect(h.save).toHaveBeenCalledWith(expect.objectContaining({ id: 216, cost: 1300 })))
    expect(h.save.mock.calls[0][0]).not.toHaveProperty('price')
  })

  it('refuses an empty name', async () => {
    fireEvent.change(await openForm(), { target: { value: ' ' } })
    fireEvent.click(screen.getByText('Simpan'))
    expect(h.save).not.toHaveBeenCalled()
  })
})
