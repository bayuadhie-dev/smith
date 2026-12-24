import { readdirSync, readFileSync, statSync } from 'fs'
import { join } from 'path'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import BOMForm from '../pages/Products/BOMForm'
import { api } from '../store/api'
import { store } from '../store'
import '../services/api'
import axiosInstance from './axiosConfig'
import { ITEMS_CHANGED_EVENT, useItemsWatch } from './itemsChanged'

vi.mock('../contexts/PermissionContext', () => ({ usePermissions: () => ({ hasPermission: () => true, isSuperAdmin: true, permissions: [] }) }))

const heard = vi.fn()
const json = (body: any) => new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
const send = (method: string, url: string) =>
  axiosInstance.request({ method, url, adapter: async (config: any) => ({ data: {}, status: 201, statusText: '', headers: {}, config }) })

beforeEach(() => { window.addEventListener(ITEMS_CHANGED_EVENT, heard) })
afterEach(() => { window.removeEventListener(ITEMS_CHANGED_EVENT, heard); heard.mockReset(); vi.restoreAllMocks(); vi.useRealTimers() })

describe('a new item reaches the screens that are already open', () => {
  it('is announced for a create, edit or delete, not for reads or other endpoints', async () => {
    for (const [m, u] of [['get', '/api/materials/'], ['post', '/api/materials/stock/add'], ['post', '/api/rd/products']]) await send(m, u)
    expect(heard).not.toHaveBeenCalled()
    for (const [m, u] of [['post', '/api/materials/'], ['put', '/api/materials/562'], ['delete', '/api/products/9'],
      ['post', 'http://localhost:5000/api/products-new']]) await send(m, u)
    expect(heard).toHaveBeenCalledTimes(4)
  })

  it('reloads the shared lists (Master Data, purchase order) after a save through either client', async () => {
    let materials = [{ id: 1 }]
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => json({ materials }))
    const list = (api as any).endpoints.getMaterialsList
    const open = store.dispatch(list.initiate({ per_page: 2000 }))
    const count = () => (list.select({ per_page: 2000 })(store.getState()) as any).data?.materials.length
    await open
    materials = [{ id: 1 }, { id: 562 }]
    await send('post', '/api/materials/')
    await vi.waitFor(() => expect(count()).toBe(2))
    heard.mockReset()
    await store.dispatch((api as any).endpoints.createMaterial.initiate({ code: 'X' }))
    expect(heard).toHaveBeenCalledTimes(1)
    ;(open as any).unsubscribe()
  })

  it('can be picked in a BOM that is being written, and keeps what was typed', async () => {
    let materials = [{ id: 1, code: 'A1', name: 'LAMA', unit_of_measure: 'KG' }]
    const asked = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url: any) =>
      json(String(url).includes('/api/materials') ? { materials } : { products: [] }))
    render(<MemoryRouter><BOMForm /></MemoryRouter>)
    const calls = () => asked.mock.calls.filter(([u]) => String(u).includes('/api/materials')).length
    await vi.waitFor(() => expect(calls()).toBe(1))
    const typed = screen.getByDisplayValue('1.0')
    fireEvent.change(typed, { target: { value: '7.3' } })
    materials = [...materials, { id: 562, code: '2010106011', name: 'PACKAGING TISU HIJAB', unit_of_measure: 'PCS' }]
    await send('post', '/api/materials/')
    await vi.waitFor(() => expect(calls()).toBe(2))
    expect(screen.getByDisplayValue('7.3')).toBeTruthy()
  })

  it('notices items saved on another computer', async () => {
    vi.useFakeTimers()
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)      // jsdom reports a hidden page
    vi.mocked(localStorage.getItem).mockReturnValue('token')               // the test setup stubs storage
    let version = 'a'
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => ({ ok: true, json: async () => ({ version }) }) as any)
    const Watch = () => { useItemsWatch(60000); return null }
    render(<Watch />)
    await vi.advanceTimersByTimeAsync(60000)
    expect(heard).not.toHaveBeenCalled()
    version = 'b'
    await vi.advanceTimersByTimeAsync(60000)
    expect(heard).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(120000)
    expect(heard).toHaveBeenCalledTimes(1)
    vi.mocked(localStorage.getItem).mockReset()
  })

  it('is wired into every screen that keeps its own item list', () => {
    const list = /['"`]\/api\/(materials|products|products-new|products-excel)\/?(\?[^'"`]*per_page=|['"`], \{ params: \{ (per_page|all))/
    const files = (dir: string): string[] => readdirSync(dir).flatMap((n) => {
      const p = join(dir, n)
      return statSync(p).isDirectory() ? files(p) : /\.tsx$/.test(n) && !/\.test\./.test(n) ? [p] : []
    })
    const missing = files(join(__dirname, '..')).filter((f) => {
      const s = readFileSync(f, 'utf8')
      return list.test(s) && !s.includes('useItemsChanged(')
    })
    expect(missing).toEqual([])
  })
})
