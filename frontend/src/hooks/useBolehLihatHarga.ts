import { usePermissions } from '../contexts/PermissionContext'

/**
 * Boleh melihat harga & nilai barang? (izin `harga.lihat`, Presdir 2026-12-14)
 *
 * Server sudah membuang kolom harganya untuk yang tidak berizin
 * (backend/utils/sembunyi_harga.py) - hook ini hanya supaya layar
 * MENYEMBUNYIKAN kolomnya, bukan menampilkan "—" berderet satu kolom penuh.
 *
 * Sengaja tidak memakai hasPermission(): itu meloloskan is_admin, sedangkan
 * server hanya meloloskan super admin. Kalau dua aturan beda, layar akan
 * menampilkan kolom yang isinya sudah dibuang server.
 */
export function useBolehLihatHarga(): boolean {
  const { isSuperAdmin, permissions } = usePermissions()
  return isSuperAdmin || permissions.includes('harga.lihat')
}
