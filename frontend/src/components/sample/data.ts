export const defaultPrompt = 'A bedroom with a bed, desk and wardrobe, desk near the window, enough space for movement.'
export const presets = [defaultPrompt, 'A calm bedroom with a desk by the window.', 'A compact room with space to work and rest.']
export const objects = [
  { id: 'bed_1', label: 'BED', x: 1, y: 2.9, rotation: 0, w: 1.6, h: 2, tint: 'var(--sleeping)' },
  { id: 'desk_1', label: 'DESK', x: 2.9, y: 3.65, rotation: 0, w: 1.2, h: .6, tint: 'var(--work)' },
  { id: 'wardrobe_1', label: 'WARDROBE', x: 3.7, y: 1.9, rotation: 90, w: 1.2, h: .6, tint: 'var(--storage)' },
  { id: 'chair_1', label: 'CHAIR', x: 2.9, y: 3.05, rotation: 180, w: .5, h: .5, tint: 'var(--living)' },
  { id: 'nightstand_1', label: 'NIGHTSTAND', x: 2.05, y: 3.7, rotation: 0, w: .45, h: .4, tint: 'var(--small)' },
  { id: 'table_lamp_1', label: 'LAMP', x: 2.05, y: 3.7, rotation: 0, w: .14, h: .14, tint: 'var(--small)', elevation: .55 },
]
export const relations = [
  { name: 'NEAR', detail: 'desk → window', geometry: true, semantic: true },
  { name: 'AWAY_FROM', detail: 'desk → bed', geometry: true, semantic: true },
  { name: 'BESIDE', detail: 'nightstand → bed', geometry: true, semantic: true },
  { name: 'FACING', detail: 'chair → desk', geometry: true, semantic: false },
  { name: 'ON', detail: 'lamp → nightstand', geometry: true, semantic: true },
]
export const trace = [ ['understand', '0.4 ms'], ['plan', '18 ms'], ['construct', '2 ms'], ['verify · FAIL', '2 violations · 6 ms'], ['replan', 'lifted desk_1 · 21 ms'], ['construct', '2 ms'], ['verify · PASS', '6 ms'], ['semantic_verify', '5/6 agree · 1.2 s'], ['render', 'skipped · Blender off'], ['done', 'score 1.0'] ]
export const sampleData = { room: { width: 4, depth: 4, height: 2.7, door: { wall: 'south', offset: 3.3, width: .9 }, window: { wall: 'north', offset: 2, width: 1.4 } }, failedLayout: objects.map(o => o.id === 'desk_1' ? { ...o, x: 1.3, y: 2.9 } : o).filter(o => o.id !== 'table_lamp_1'), repairedLayout: objects, violations: [{ severity: 'critical', type: 'collision', objects: ['bed_1','desk_1'], resolution: 'move the lowest-priority object' }, { severity: 'major', type: 'NEAR(desk, window)', satisfied: false }], relations, trace }
