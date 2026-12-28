import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import axiosInstance from '../utils/axiosConfig'
import { simpanProduk } from '../utils/simpanProduk'
import ProductFormNew from './ProductFormNew'

vi.mock('../contexts/LanguageContext', () => ({ useLanguage: () => ({ t: (k: string) => k }) }))
vi.mock('./Finance/AccountSlotSelector', () => ({ default: () => null }))

beforeEach(() => {
  vi.spyOn(axiosInstance, 'get').mockImplementation((url: string) => Promise.resolve({ data: url.includes('uom') ? { units: [{ code: 'PCK' }, { code: 'KG' }] } : { products: [], machines: [] } } as any))
})
afterEach(() => vi.restoreAllMocks())

it('Simpan mengirim isiannya, dan tidak jalan sebelum satuan dipilih', async () => {
  const onSave = vi.fn()
  render(<MemoryRouter><ProductFormNew onSave={onSave} onCancel={() => undefined} /></MemoryRouter>)
  await screen.findByRole('option', { name: 'PCK' })
  fireEvent.change(screen.getByPlaceholderText('Contoh: 4020701001'), { target: { value: '4010129002' } })
  fireEvent.change(screen.getByPlaceholderText('Contoh: ANDALAN 10S @72'), { target: { value: 'TISU HIJAB' } })
  fireEvent.click(screen.getByText('Simpan'))
  expect(await screen.findByText('Satuan harus dipilih')).toBeInTheDocument()
  expect(onSave).not.toHaveBeenCalled()
  fireEvent.change(screen.getByLabelText('Satuan *'), { target: { value: 'PCK' } })
  fireEvent.click(screen.getByText('Simpan'))
  await waitFor(() => expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ kode_produk: '4010129002', primary_uom: 'PCK', material_type: 'finished_goods' })))
})

it('tombol X dan Batal menutup form', () => {
  const onCancel = vi.fn()
  render(<MemoryRouter><ProductFormNew onSave={() => undefined} onCancel={onCancel} /></MemoryRouter>)
  fireEvent.click(screen.getByLabelText('Tutup'))
  fireEvent.click(screen.getByText('Batal'))
  expect(onCancel).toHaveBeenCalledTimes(2)
})

it('simpanProduk: tambah, ubah, dan gagal tidak dianggap tersimpan', async () => {
  const post = vi.spyOn(axiosInstance, 'post').mockResolvedValue({ data: {} } as any)
  const put = vi.spyOn(axiosInstance, 'put').mockRejectedValue({ response: { data: { error: 'Kode sudah dipakai' } } })
  expect(await simpanProduk({ kode_produk: 'A' })).toBe(true)
  expect(post).toHaveBeenCalledWith('/api/products-excel/', { kode_produk: 'A' })
  expect(await simpanProduk({ id: 3, kode_produk: 'A/1' })).toBe(false)
  expect(put.mock.calls[0][0]).toBe('/api/products-excel/A%2F1')
})
