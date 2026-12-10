/**
 * Satu kosakata status pemindahan, dipakai daftar dan halaman detailnya.
 *
 * Katanya mengikuti Accurate ("Diterima Seluruhnya" di kolom Status
 * Pengiriman). Dulu konstanta ini tinggal di dalam komponen daftar yang lama;
 * begitu daftarnya diganti, halaman yang masih mengimpornya akan menyeret
 * komponen mati itu ikut termuat - dan siapa pun yang membetulkan daftar lama
 * itu nanti tidak akan melihat perubahannya di layar mana pun.
 */
export const TRANSFER_STATUS: Record<string, { label: string; cls: string }> = {
  draft: { label: 'Belum dikirim', cls: 'bg-amber-50 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300' },
  shipped: { label: 'Menunggu diterima', cls: 'bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300' },
  partial: { label: 'Diterima Sebagian', cls: 'bg-purple-50 text-purple-700 dark:bg-purple-900/30 dark:text-purple-300' },
  received: { label: 'Diterima Seluruhnya', cls: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300' },
  cancelled: { label: 'Dibatalkan', cls: 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300' },
  returned: { label: 'Dikembalikan ke asal', cls: 'bg-rose-50 text-rose-700 dark:bg-rose-900/30 dark:text-rose-300' },
}
