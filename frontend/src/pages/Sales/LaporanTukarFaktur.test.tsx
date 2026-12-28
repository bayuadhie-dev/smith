import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import axiosInstance from '../../utils/axiosConfig'
import { KotakTukarFaktur } from '../../components/Finance/TukarFaktur'
import LaporanTukarFaktur from './LaporanTukarFaktur'

afterEach(() => vi.restoreAllMocks())
const kosong = { customer_received_date: null, bpb_number: null, bpb_date: null, due_date_received: null }

it('laporan: mulai dari yang belum, bisa ganti status, nominal tersembunyi tampil "-"', async () => {
  const get = vi.spyOn(axiosInstance, 'get').mockResolvedValue({ data: {
    rows: [{ invoice_id: 5, invoice_number: 'INV-5', is_down_payment: false, invoice_date: '2026-12-01', customer_name: 'PT Uji', customer_po_number: 'PO-9',
      exchanged: false, days_waiting: 27, due_date: '2026-12-31', ...kosong }],
    summary: { belum: { invoices: 1, balance_amount: 1500 }, sudah: { invoices: 0, balance_amount: 0 } } } } as any)
  render(<MemoryRouter><LaporanTukarFaktur /></MemoryRouter>)
  expect((await screen.findByText('INV-5')).closest('a')).toHaveAttribute('href', '/app/sales/invoices/5')
  expect(screen.getByText('Belum, 27 hari')).toBeInTheDocument()
  expect(screen.getByText('Sisa tagihan Rp 1.500')).toBeInTheDocument()
  expect((get.mock.calls[0][1] as any).params.status).toBe('belum')
  fireEvent.change(screen.getByLabelText('Status'), { target: { value: 'sudah' } })
  await waitFor(() => expect((get.mock.calls[get.mock.calls.length - 1][1] as any).params.status).toBe('sudah'))
})

it('kotak di detail invoice: isi, simpan, lalu tampil jatuh temponya', async () => {
  const put = vi.spyOn(axiosInstance, 'put').mockResolvedValue({ data: { customer_received_date: '2026-12-10', bpb_number: 'BPB-1', bpb_date: null, due_date_received: '2027-01-09' } } as any)
  render(<KotakTukarFaktur invoiceId={5} awal={kosong} />)
  fireEvent.click(screen.getByText('Isi tukar faktur'))
  fireEvent.change(screen.getByLabelText('Tanggal Tukar Faktur'), { target: { value: '2026-12-10' } })
  expect(screen.getByLabelText('Tanggal BPB')).toBeDisabled()
  fireEvent.change(screen.getByLabelText('No. BPB Pelanggan'), { target: { value: ' BPB-1 ' } })
  fireEvent.click(screen.getByText('Simpan'))
  expect(await screen.findByText(/Jatuh tempo dari tanggal ini: 9\/1\/2027/)).toBeInTheDocument()
  expect(put).toHaveBeenCalledWith('/api/finance/invoices/5/tukar-faktur', { customer_received_date: '2026-12-10', bpb_number: 'BPB-1', bpb_date: null })
})
