import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import UpdateNotice from './UpdateNotice'

const html = (hash: string) => ({ ok: true, text: async () => `<script type="module" crossorigin src="/assets/index-${hash}.js"></script>` })
const pasang = (src: string) => {
  const s = document.createElement('script')
  s.type = 'text/plain'      // never executed in the test
  s.setAttribute('src', src)
  document.head.appendChild(s)
}
const tunggu = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
let ambil: ReturnType<typeof vi.fn>

beforeEach(() => {
  vi.useFakeTimers()
  ambil = vi.fn().mockResolvedValue(html('lama_1-A'))
  vi.stubGlobal('fetch', ambil)
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  document.head.querySelectorAll('script').forEach((s) => s.remove())
})

it('diam selama versinya sama, muncul setelah rilis, dan "Nanti" hanya menunda', async () => {
  pasang('/assets/index-lama_1-A.js')
  render(<UpdateNotice />)
  await tunggu(0)
  expect(ambil).toHaveBeenCalledWith('/index.html', { cache: 'no-store' })
  expect(screen.queryByRole('status')).toBeNull()

  ambil.mockResolvedValue(html('baru-2'))
  await tunggu(5 * 60_000)
  expect(screen.getByText('Versi baru ERP tersedia')).toBeInTheDocument()
  fireEvent.click(screen.getByText('Nanti'))
  expect(screen.queryByRole('status')).toBeNull()
  await tunggu(30 * 60_000)
  expect(screen.getByRole('status')).toBeInTheDocument()
})

it('jaringan putus atau jawaban aneh tidak memunculkan apa pun', async () => {
  pasang('/assets/index-lama_1-A.js')
  ambil.mockRejectedValueOnce(new Error('offline')).mockResolvedValue({ ok: false, text: async () => '' })
  render(<UpdateNotice />)
  await tunggu(5 * 60_000)
  expect(screen.queryByRole('status')).toBeNull()
})

it('server pengembangan tidak diperiksa', async () => {
  pasang('/src/main.tsx')
  render(<UpdateNotice />)
  await tunggu(5 * 60_000)
  expect(ambil).not.toHaveBeenCalled()
})
