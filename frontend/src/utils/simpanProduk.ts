import axiosInstance from './axiosConfig'
import { showError, showSuccess } from '../components/ui'

/** Simpan produk dari form Tambah/Edit Produk. Semua pemakai form lewat sini,
 *  supaya tidak ada lagi halaman yang menutup form tanpa menyimpan. `true` = tersimpan. */
export async function simpanProduk(isi: { id?: number; kode_produk?: string }): Promise<boolean> {
  try {
    if (isi.id) await axiosInstance.put(`/api/products-excel/${encodeURIComponent(isi.kode_produk || '')}`, isi)
    else await axiosInstance.post('/api/products-excel/', isi)
    showSuccess(isi.id ? 'Produk berhasil diperbarui' : 'Produk berhasil ditambahkan')
    return true
  } catch (e: any) {
    showError(e.response?.data?.error || 'Produk gagal disimpan. Isiannya masih ada, coba lagi')
    return false
  }
}
