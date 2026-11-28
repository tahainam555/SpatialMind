export interface CategoryStyle {
  fill: string;
  stroke: string;
  hex: number;
}

export const CATEGORY_COLORS: Record<string, CategoryStyle> = {
  bed: { fill: 'rgba(99, 102, 241, 0.25)', stroke: '#818cf8', hex: 0x818cf8 },
  nightstand: { fill: 'rgba(168, 85, 247, 0.25)', stroke: '#c084fc', hex: 0xc084fc },
  desk: { fill: 'rgba(16, 185, 129, 0.25)', stroke: '#34d399', hex: 0x34d399 },
  chair: { fill: 'rgba(245, 158, 11, 0.25)', stroke: '#fbbf24', hex: 0xfbbf24 },
  wardrobe: { fill: 'rgba(139, 92, 246, 0.25)', stroke: '#a78bfa', hex: 0xa78bfa },
  dresser: { fill: 'rgba(236, 72, 153, 0.25)', stroke: '#f472b6', hex: 0xf472b6 },
  bookshelf: { fill: 'rgba(20, 184, 166, 0.25)', stroke: '#2dd4bf', hex: 0x2dd4bf },
  sofa: { fill: 'rgba(56, 189, 248, 0.25)', stroke: '#38bdf8', hex: 0x38bdf8 },
  armchair: { fill: 'rgba(14, 165, 233, 0.25)', stroke: '#0284c7', hex: 0x0284c7 },
  coffee_table: { fill: 'rgba(217, 119, 6, 0.25)', stroke: '#f59e0b', hex: 0xf59e0b },
  tv_stand: { fill: 'rgba(244, 63, 94, 0.25)', stroke: '#fb7185', hex: 0xfb7185 },
  filing_cabinet: { fill: 'rgba(100, 116, 139, 0.25)', stroke: '#94a3b8', hex: 0x94a3b8 },
  table_lamp: { fill: 'rgba(250, 204, 21, 0.35)', stroke: '#facc15', hex: 0xfacc15 },
};

export const FALLBACK_STYLE: CategoryStyle = {
  fill: 'rgba(148, 163, 184, 0.25)',
  stroke: '#94a3b8',
  hex: 0x94a3b8,
};

export const styleFor = (category: string): CategoryStyle =>
  CATEGORY_COLORS[category] ?? FALLBACK_STYLE;
