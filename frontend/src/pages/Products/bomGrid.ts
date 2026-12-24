/** Calculations and clipboard rules of the BOM component table. No React in here, so it can be tested on its own. */

export interface BomLine {
  id?: number;
  line_number: number;
  product_id: number | null;
  material_id: number | null;
  quantity: number;
  uom: string;
  conversion_factor: number;
  percentage: number;
  unit_cost: number;
  scrap_percent: number;
  is_critical: boolean;
  notes: string;
  /** What is typed in the item column. Without material_id/product_id it is a code that was not found. */
  item_code: string;
}

export interface CatalogItem {
  type: 'material' | 'product';
  id: number;
  code: string;
  name: string;
  uom: string;
  /** Price per stock UOM; 0 when unknown or hidden from this user. */
  cost: number;
}

export const COPY_COLUMNS = ['code', 'name', 'quantity', 'uom'] as const;

export interface CellRange { row1: number; row2: number; col1: number; col2: number }

export const emptyLine = (line_number: number): BomLine => ({
  line_number, product_id: null, material_id: null, quantity: 0, uom: '', conversion_factor: 1, percentage: 0,
  unit_cost: 0, scrap_percent: 0, is_critical: false, notes: '', item_code: '',
});

export const renumber = (lines: BomLine[]) => lines.map((l, i) => (l.line_number === i + 1 ? l : { ...l, line_number: i + 1 }));

export const hasItem = (l: BomLine) => Boolean(l.material_id || l.product_id);

export const isBlank = (l: BomLine) => !hasItem(l) && !l.item_code.trim() && !l.quantity;

export class Catalog {
  private byKey = new Map<string, CatalogItem>();
  private byCode = new Map<string, CatalogItem>();

  constructor(public items: CatalogItem[]) {
    items.forEach((i) => {
      this.byKey.set(`${i.type}-${i.id}`, i);
      this.byCode.set(i.code.trim().toUpperCase(), i);
    });
  }

  of(line: BomLine): CatalogItem | undefined {
    if (line.material_id) return this.byKey.get(`material-${line.material_id}`);
    if (line.product_id) return this.byKey.get(`product-${line.product_id}`);
    return undefined;
  }

  find(code: string): CatalogItem | undefined {
    return this.byCode.get(code.trim().toUpperCase());
  }

  search(text: string, limit = 50): CatalogItem[] {
    const words = text.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const hits: CatalogItem[] = [];
    for (const i of this.items) {
      const hay = `${i.code} ${i.name}`.toLowerCase();
      if (words.every((w) => hay.includes(w))) hits.push(i);
      if (hits.length >= limit) break;
    }
    return hits;
  }
}

export function setItem(line: BomLine, item: CatalogItem | undefined, typed = ''): BomLine {
  if (!item) return { ...line, material_id: null, product_id: null, item_code: typed.trim(), unit_cost: 0 };
  return {
    ...line,
    material_id: item.type === 'material' ? item.id : null,
    product_id: item.type === 'product' ? item.id : null,
    item_code: item.code, uom: item.uom, unit_cost: item.cost, conversion_factor: 1,
  };
}

/** Stored price, or today's master price for lines that never had one. */
export const priceOf = (line: BomLine, catalog: Catalog) => line.unit_cost || catalog.of(line)?.cost || 0;

/** (Qty + scrap) x conversion factor x price per stock UOM. */
export const costOf = (line: BomLine, catalog: Catalog) =>
  line.quantity * (1 + (line.scrap_percent || 0) / 100) * (line.conversion_factor || 1) * priceOf(line, catalog);

/** The line is in another unit than the stock while the factor is still 1. */
export function needsFactor(line: BomLine, catalog: Catalog): string | null {
  const stock = catalog.of(line)?.uom;
  if (!stock || !line.uom || (line.conversion_factor || 1) !== 1) return null;
  return stock.toUpperCase() === line.uom.trim().toUpperCase() ? null : stock;
}

/**
 * A number copied from Excel, in Indonesian (1.234,5) or English (1,234.5) notation.
 * With one separator only it is read as the decimal mark: BOM quantities are small fractions.
 * "1.000" can also mean one thousand, so that case is flagged for the user to check.
 */
export function parsePastedNumber(text: string): { value: number; doubtful: boolean } | null {
  let t = text.replace(/[\s\u00a0]/g, '');
  if (!/^[+-]?[\d.,]*\d[\d.,]*(e[+-]?\d+)?$/i.test(t)) return null;
  const doubtful = /^[+-]?[1-9]\d{0,2}[.,]\d{3}$/.test(t);
  const comma = t.lastIndexOf(',');
  const dot = t.lastIndexOf('.');
  if (comma >= 0 && dot >= 0) {
    const [group, decimal] = comma > dot ? ['.', ','] : [',', '.'];
    t = t.split(group).join('').replace(decimal, '.');
  } else {
    const mark = comma >= 0 ? ',' : '.';
    t = t.split(mark).length > 2 ? t.split(mark).join('') : t.replace(',', '.');
  }
  const value = Number(t);
  return Number.isFinite(value) ? { value, doubtful } : null;
}

export function clipboardCells(text: string): string[][] {
  const rows = text.replace(/\r\n?/g, '\n').split('\n');
  if (rows.length > 1 && rows[rows.length - 1] === '') rows.pop();
  return rows.map((r) => r.split('\t'));
}

export interface PasteResult { lines: BomLine[]; unknownCodes: string[]; badNumbers: string[]; doubtfulNumbers: string[] }

/** Fill cells downwards from (row, col), adding lines when the block is longer than the table. */
export function pasteCells(lines: BomLine[], catalog: Catalog, row: number, col: number, cells: string[][]): PasteResult {
  const next = [...lines];
  const result: PasteResult = { lines: next, unknownCodes: [], badNumbers: [], doubtfulNumbers: [] };
  cells.forEach((values, r) => {
    const at = row + r;
    while (next.length <= at) next.push(emptyLine(next.length + 1));
    let line = next[at];
    values.forEach((raw, c) => {
      const column = COPY_COLUMNS[col + c];
      const text = raw.trim();
      if (column === 'code') {
        const item = catalog.find(text);
        if (text && !item) result.unknownCodes.push(text);
        line = setItem(line, item, text);
      } else if (column === 'quantity' && text) {
        const n = parsePastedNumber(text);
        if (!n || n.value < 0) result.badNumbers.push(text);
        else {
          if (n.doubtful) result.doubtfulNumbers.push(text);
          line = { ...line, quantity: n.value };
        }
      } else if (column === 'uom' && text) {
        line = { ...line, uom: text };
      }
      // The description follows the item number, so pasted descriptions are ignored.
    });
    next[at] = line;
  });
  return result;
}

const plain = (n: number) => (Math.abs(n) < 1e-6 && n !== 0 ? n.toFixed(10).replace(/0+$/, '') : String(n)).replace('.', ',');

export function copyCells(lines: BomLine[], catalog: Catalog, range: CellRange): string {
  return lines.slice(range.row1, range.row2 + 1).map((line) =>
    [line.item_code, catalog.of(line)?.name || '', plain(line.quantity), line.uom].slice(range.col1, range.col2 + 1).join('\t'),
  ).join('\n');
}

/** Problems that block saving; blank lines are simply left out. */
export function lineErrors(lines: BomLine[]): string[] {
  return lines.filter((l) => !isBlank(l)).flatMap((l) => {
    if (!hasItem(l)) return [l.item_code ? `Baris ${l.line_number}: nomor item "${l.item_code}" tidak ditemukan.` : `Baris ${l.line_number}: nomor item belum diisi.`];
    if (!(l.quantity > 0)) return [`Baris ${l.line_number}: qty harus lebih dari 0.`];
    if (!l.uom.trim()) return [`Baris ${l.line_number}: satuan belum diisi.`];
    return [];
  });
}

/** Batch size of a BOM, in cartons or in packs, and the premix that goes with it. */
export interface BomBatch {
  batch_size: number;
  batch_uom: string;
  pack_per_carton?: number;
  premix_batch_size?: number | string | null;
  premix_batch_uom?: string | null;
}

export const isCarton = (uom?: string) => ['CARTON', 'KARTON', 'CTN', 'KRT', 'DUS'].includes((uom || '').trim().toUpperCase());

/** Same rule as BillOfMaterials.batch_packs on the server. */
export const batchPacks = (b: BomBatch) => (Number(b.batch_size) || 0) * (isCarton(b.batch_uom) ? Number(b.pack_per_carton) || 1 : 1);

const angka = (n: number | string) => Number(n).toLocaleString('id-ID', { maximumFractionDigits: 4 });

export const batchLabel = (b: BomBatch) => `${angka(b.batch_size)} ${isCarton(b.batch_uom) ? 'Karton' : b.batch_uom}`;

export const premixLabel = (b: BomBatch) =>
  Number(b.premix_batch_size) > 0 ? `${angka(b.premix_batch_size!)} ${b.premix_batch_uom === 'LTR' ? 'Liter' : 'KG'}` : 'Belum diisi';
