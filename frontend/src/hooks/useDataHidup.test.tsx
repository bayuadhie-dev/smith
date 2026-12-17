import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { TabActiveContext } from '../components/ui/BreadcrumbTrail'
import axiosInstance from '../utils/axiosConfig'
import { useDataHidup } from './useDataHidup'

const maju = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

describe('useDataHidup', () => {
  let get: any
  beforeEach(() => { vi.useFakeTimers(); get = vi.spyOn(axiosInstance, 'get') })
  afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks() })

  it('menyegarkan sendiri, dan hanya pemuatan pertama yang menyalakan bilah kemajuan', async () => {
    let n = 0
    get.mockImplementation(async () => ({ status: 200, data: ++n }))
    const { result } = renderHook(() => useDataHidup<number>('/x', {}, 10))
    await maju(0)
    expect(result.current.data).toBe(1)
    await maju(10_000)
    expect(result.current.data).toBe(2)
    expect(get.mock.calls.map((c: any) => c[1].diam)).toEqual([false, true])
  })

  it('putus: data lama tetap ada tapi ditandai gagal, lalu pulih sendiri', async () => {
    get.mockResolvedValueOnce({ status: 200, data: 'lama' }).mockRejectedValueOnce(new Error('putus')).mockResolvedValue({ status: 200, data: 'baru' })
    const { result } = renderHook(() => useDataHidup<string>('/x', {}, 10))
    await maju(0)
    const terakhir = result.current.terakhir
    await maju(10_000)
    expect(result.current).toMatchObject({ data: 'lama', gagal: true, terakhir })
    await maju(10_000)
    expect(result.current).toMatchObject({ data: 'baru', gagal: false })
  })

  it('ditolak tidak dicoba terus', async () => {
    get.mockRejectedValue({ response: { status: 403 } })
    const { result } = renderHook(() => useDataHidup('/x', {}, 10))
    await maju(60_000)
    expect(result.current.status).toBe(403)
    expect(get).toHaveBeenCalledTimes(1)
  })

  it('berhenti di tab aplikasi yang tidak dilihat dan langsung segar saat dibuka lagi', async () => {
    get.mockResolvedValue({ status: 200, data: 1 })
    let active = true
    const wrapper = ({ children }: any) => <TabActiveContext.Provider value={{ tabId: 't', active }}>{children}</TabActiveContext.Provider>
    const { rerender } = renderHook(() => useDataHidup('/x', {}, 10), { wrapper })
    await maju(0)
    active = false; rerender()
    await maju(60_000)
    expect(get).toHaveBeenCalledTimes(1)
    active = true; rerender()
    await maju(0)
    expect(get).toHaveBeenCalledTimes(2)
  })

  it('jawaban untuk rentang lama tidak menimpa yang baru', async () => {
    const jawab: Record<number, (v: any) => void> = {}
    get.mockImplementation((_: string, c: any) => new Promise((r) => { jawab[c.params.hari] = r }))
    const { result, rerender } = renderHook(({ hari }) => useDataHidup<string>('/x', { hari }, 10), { initialProps: { hari: 7 } })
    rerender({ hari: 30 })
    await act(async () => { jawab[30]({ status: 200, data: 'tiga puluh' }) })
    await act(async () => { jawab[7]({ status: 200, data: 'tujuh' }) })
    expect(result.current.data).toBe('tiga puluh')
  })
})
