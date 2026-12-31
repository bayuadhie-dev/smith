import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { flattenMenu } from '../../utils/menuIndex'

// Judul lipatan, bukan halaman.
const INDUK = ['/app/sales', '/app/accounting', '/app/hr', '/app/dcc']
const akar = resolve(__dirname, '../../../..')

describe('katalog Akses Grup', () => {
  it('memuat setiap submenu Sidebar yang bukan khusus admin', () => {
    const sumber = readFileSync(resolve(akar, 'frontend/src/components/Layout/Sidebar.tsx'), 'utf8')
    const katalog = new Set(JSON.parse(readFileSync(resolve(akar, 'backend/utils/akses_katalog.json'), 'utf8')).map((x: any) => x.href))
    const menu = sumber.slice(sumber.indexOf('const allMenuGroups'), sumber.indexOf('const itemAllowed')).replace(/subItems: \[[^\]]*\]/g, '')
    const kurang = menu.split('\n')
      .filter((b) => !/superAdminOnly|adminOnly|pemilikOnly/.test(b))
      .flatMap((b) => [...b.matchAll(/href: '([^']+)'/g)].map((m) => m[1]))
      .filter((h) => !katalog.has(h) && !INDUK.includes(h))
    // Kurang? Tambahkan ke scripts/akses/peta.txt lalu jalankan scripts/akses/buat_katalog.py.
    expect([...new Set(kurang)]).toEqual([])
  })

  it('tidak memasukkan induk yang halamannya sendiri tertutup ke pencarian', () => {
    const grup = [{ items: [{ name: 'Induk', href: '/a', children: [{ name: 'Isi', href: '/a/b' }] }] }]
    expect(flattenMenu(grup, () => true, (i) => i.href !== '/a').map((e) => e.href)).toEqual(['/a/b'])
  })
})
