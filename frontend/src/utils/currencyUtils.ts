/**
 * Currency formatting utilities for Indonesian Rupiah (IDR)
 */

/**
 * Format number as Indonesian Rupiah currency
 * @param amount - The amount to format
 * @param options - Formatting options
 * @returns Formatted currency string
 */
export const formatRupiah = (
  amount: number | null | undefined,
  options: {
    showSymbol?: boolean;
    showDecimals?: boolean;
    compact?: boolean;
  } = {}
): string => {
  const {
    showSymbol = true,
    showDecimals = false,
    compact = false
  } = options;

  // Tidak ada nilainya = tidak tahu, BUKAN nol. Dulu tampil "Rp 0" - dan sejak
  // harga disembunyikan untuk akun tanpa izin harga.lihat (2026-12-14), kolom
  // yang dibuang server akan terbaca "harganya nol" di seluruh layar.
  if (amount === null || amount === undefined || isNaN(amount)) {
    return '—';
  }

  // For compact format (e.g., 1.2M, 500K)
  if (compact && Math.abs(amount) >= 1000) {
    if (Math.abs(amount) >= 1000000000) {
      const formatted = (amount / 1000000000).toFixed(1);
      return showSymbol ? `Rp ${formatted}M` : `${formatted}M`;
    } else if (Math.abs(amount) >= 1000000) {
      const formatted = (amount / 1000000).toFixed(1);
      return showSymbol ? `Rp ${formatted}Jt` : `${formatted}Jt`;
    } else if (Math.abs(amount) >= 1000) {
      const formatted = (amount / 1000).toFixed(1);
      return showSymbol ? `Rp ${formatted}K` : `${formatted}K`;
    }
  }

  // Angka yang PUNYA sen selalu ditampilkan lengkap, meski penelepon tidak
  // memintanya. Sebelumnya bawaannya 0 desimal, jadi harga satuan PO
  // Rp 337.125,50 tampil "Rp 337.126" - Finance membaca itu sebagai harga yang
  // tersimpan, menyusun ulang totalnya dari angka bulat itu, lalu selisih
  // Rp 38,85 dengan ERP (dilaporkan 2026-11-24). Datanya sendiri selalu benar;
  // yang menyesatkan tampilannya.
  //
  // Yang bulat tetap tampil bulat supaya layar tidak penuh ",00" di mana-mana.
  // Ambangnya setengah sen: sisa pembagian sekecil 0,000001 dari hitungan
  // floating point bukan sen sungguhan dan tidak boleh memunculkan desimal.
  const punyaSen = Math.abs(amount - Math.round(amount)) >= 0.005;
  const pakaiDesimal = showDecimals || punyaSen;

  const formatter = new Intl.NumberFormat('id-ID', {
    style: 'currency',
    currency: 'IDR',
    minimumFractionDigits: pakaiDesimal ? 2 : 0,
    maximumFractionDigits: pakaiDesimal ? 2 : 0,
  });

  let formatted = formatter.format(amount);

  // Remove currency symbol if not wanted
  if (!showSymbol) {
    formatted = formatted.replace(/Rp\s?/, '').trim();
  }

  return formatted;
};

/**
 * Format number as Rupiah with thousands separator only (no currency symbol)
 * @param amount - The amount to format
 * @returns Formatted number string
 */
export const formatNumber = (amount: number | null | undefined): string => {
  return formatRupiah(amount, { showSymbol: false, showDecimals: false });
};

/**
 * Format number as compact Rupiah (e.g., 1.2Jt, 500K)
 * @param amount - The amount to format
 * @returns Formatted compact currency string
 */
export const formatRupiahCompact = (amount: number | null | undefined): string => {
  return formatRupiah(amount, { showSymbol: true, compact: true });
};

/**
 * Parse Rupiah string back to number
 * @param rupiahString - Rupiah formatted string
 * @returns Parsed number or null if invalid
 */
export const parseRupiah = (rupiahString: string): number | null => {
  if (!rupiahString || typeof rupiahString !== 'string') {
    return null;
  }

  // Remove currency symbols and spaces
  const cleanString = rupiahString
    .replace(/Rp\s?/g, '')
    .replace(/\./g, '') // Remove thousands separators
    .replace(/,/g, '.') // Convert decimal comma to dot
    .trim();

  const parsed = parseFloat(cleanString);
  return isNaN(parsed) ? null : parsed;
};

/**
 * Convert USD amount to IDR (approximate conversion)
 * @param usdAmount - Amount in USD
 * @param exchangeRate - USD to IDR exchange rate (default: 15000)
 * @returns Amount in IDR
 */
export const convertUSDToIDR = (
  usdAmount: number,
  exchangeRate: number = 15000
): number => {
  return usdAmount * exchangeRate;
};

/** @deprecated Use convertUSDToIDR instead */
export const convertIDRToIDR = convertUSDToIDR;

/**
 * Legacy function for backward compatibility
 * @deprecated Use formatRupiah instead
 */
export const formatCurrency = (amount: number | null | undefined): string => {
  return formatRupiah(amount);
};

export const PO_CURRENCIES = ['IDR', 'USD', 'CNY'] as const;

export const currencySymbol = (currency?: string | null): string => {
  const c = (currency || 'IDR').toUpperCase();
  if (c === 'USD') return 'US$';
  if (c === 'CNY') return '¥';
  return 'Rp';
};

export const formatCurrencyAmount = (
  amount: number | null | undefined,
  currency?: string | null
): string => {
  const c = (currency || 'IDR').toUpperCase();
  if (c === 'IDR') {
    return formatRupiah(amount);
  }
  // Sama seperti formatRupiah: tidak ada nilai = "—", bukan "US$ 0.00".
  if (amount === null || amount === undefined || isNaN(Number(amount))) return '—';
  const num = Number(amount);
  const sym = currencySymbol(c);
  return `${sym} ${num.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};

// Export default as formatRupiah for convenience
export default formatRupiah;
