import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import axiosInstance from '../../utils/axiosConfig'
import InvoiceList, { catatanFaktur } from './InvoiceList'

// The screen filters by the local month; toISOString() is UTC and falls in last month before 07.00 WIB on the 1st.
const tglLokal = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}` }
afterEach(() => vi.restoreAllMocks())

it('kalimat otomatis tidak ikut tampil, catatan aslinya utuh', () => {
  expect(catatanFaktur('DARI PT. A\nDisetujui otomatis - persetujuan QC penerimaan sedang dinonaktifkan.')).toBe('DARI PT. A')
  expect(catatanFaktur('BARIS 1\nBARIS 2')).toBe('BARIS 1\nBARIS 2')
  expect(catatanFaktur(null)).toBe('')
})

it('catatan tampil di sebelah pemasok dan bisa dicari', async () => {
  const dasar = { supplier_name: 'CAMPURAN', invoice_date: tglLokal(), total_amount: 1000, status: 'sent', payment_status: 'unpaid', grn_count: 1 }
  vi.spyOn(axiosInstance, 'get').mockResolvedValue({ data: { invoices: [
    { ...dasar, id: 1, invoice_number: 'PI-1', notes: 'TK. JAYA KIMIA' },
    { ...dasar, id: 2, invoice_number: 'PI-2', notes: 'KHAE ARCHITECTURE' },
  ] } } as any)
  render(<MemoryRouter><InvoiceList /></MemoryRouter>)
  expect(await screen.findByText('TK. JAYA KIMIA')).toBeInTheDocument()
  const judul = screen.getAllByRole('columnheader').map((h) => h.textContent || '')
  const pemasok = judul.findIndex((j) => j.includes('Pemasok'))
  expect(judul[pemasok + 1]).toContain('Catatan')
  fireEvent.change(screen.getByPlaceholderText(/atau catatan/), { target: { value: 'jaya kimia' } })
  await waitFor(() => expect(screen.queryByText('PI-2')).not.toBeInTheDocument())
  expect(screen.getByText('PI-1')).toBeInTheDocument()
})
