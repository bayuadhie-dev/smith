import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import axiosInstance from '../../utils/axiosConfig'
import ApprovalsGate from './ApprovalsGate'

vi.mock('../../utils/axiosConfig', () => ({ default: { get: vi.fn() } }))
const get = axiosInstance.get as unknown as ReturnType<typeof vi.fn>
const open = () => render(<MemoryRouter><ApprovalsGate><p>isi halaman</p></ApprovalsGate></MemoryRouter>)

describe('ApprovalsGate', () => {
  beforeEach(() => get.mockReset())

  it('closes the page while approvals are off', async () => {
    get.mockResolvedValue({ data: { aktif: false } })
    open()
    expect(await screen.findByText(/dinonaktifkan sementara/)).toBeTruthy()
    expect(screen.queryByText('isi halaman')).toBeNull()
  })

  it('shows the page when approvals are on, or when the switch cannot be read', async () => {
    get.mockResolvedValueOnce({ data: { aktif: true } })
    const first = open()
    expect(await screen.findByText('isi halaman')).toBeTruthy()
    first.unmount()
    get.mockRejectedValueOnce(new Error('x'))
    open()
    expect(await screen.findByText('isi halaman')).toBeTruthy()
  })
})
