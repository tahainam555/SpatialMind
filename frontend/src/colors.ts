export interface CategoryStyle {
  /** Plan fill (light tint). */
  fill: string;
  /** Plan outline and 3D box colour. */
  stroke: string;
  hex: number;
}

const make = (hex: string): CategoryStyle => {
  const n = parseInt(hex.slice(1), 16);
  const r = (n >> 16) & 255;
  const g = (n >> 8) & 255;
  const b = n & 255;
  return { fill: `rgba(${r}, ${g}, ${b}, 0.16)`, stroke: hex, hex: n };
};

export const CATEGORY_COLORS: Record<string, CategoryStyle> = {
  bed: make('#6366f1'),
  nightstand: make('#a855f7'),
  desk: make('#059669'),
  chair: make('#d97706'),
  wardrobe: make('#7c3aed'),
  dresser: make('#db2777'),
  bookshelf: make('#0d9488'),
  sofa: make('#0284c7'),
  armchair: make('#0369a1'),
  coffee_table: make('#b45309'),
  tv_stand: make('#e11d48'),
  filing_cabinet: make('#475569'),
  table_lamp: make('#ca8a04'),
};

export const FALLBACK_STYLE: CategoryStyle = make('#64748b');

export const styleFor = (category: string): CategoryStyle =>
  CATEGORY_COLORS[category] ?? FALLBACK_STYLE;

export const prettyCategory = (category: string): string =>
  category.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase());
