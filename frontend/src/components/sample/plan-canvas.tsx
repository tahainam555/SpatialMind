'use client'
import { useState } from 'react'
import { objects } from './data'

type Props = { failed?: boolean; relations?: boolean; highlighted?: string | null; static?: boolean }
export function PlanCanvas({ failed = false, relations = false, highlighted, static: isStatic = false }: Props) {
  const [hovered,setHovered] = useState<string | null>(null)
  const active = hovered || highlighted
  const visible = objects.filter(o => o.id !== 'table_lamp_1')
  return <div className="canvas-content">
    <div className="canvas-meta">PLAN VIEW<br/>4.0 × 4.0 M <span style={{color:'var(--line)'}}>/</span> 1:50</div><div className="north">N<br/>↑</div>
    <svg className="plan-svg" viewBox="0 0 600 600" role="img" aria-label={`Architectural floor plan showing the ${failed ? 'failed' : 'repaired'} bedroom layout`}>
      <defs><pattern id="hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="7" stroke="var(--warn)" strokeWidth="1" opacity=".4"/></pattern></defs>
      <g className="draft-line"><path d="M100 55V40 M500 55V40 M100 48H500 M94 43l12 10 M494 43l12 10 M75 80H60 M75 480H60 M68 80V480 M63 74l10 12 M63 474l10 12"/><path d="M100 480H410 M500 480V80H370 M230 80H100V480"/></g>
      <text x="300" y="39" textAnchor="middle">4 000</text><text x="53" y="282" textAnchor="middle" transform="rotate(-90 53 282)">4 000</text>
      <path className={`room-wall ${isStatic ? 'static-wall' : ''}`} d="M100 480H410 M500 480V80H370 M230 80H100V480"/><path d="M230 80H370 M230 76H370 M230 84H370" stroke="var(--glass)" strokeWidth="2"/><text x="300" y="70" textAnchor="middle">WINDOW 1.4 M</text>
      <path d="M410 480 A90 90 0 0 1 500 390 L500 480Z" fill="url(#hatch)" opacity=".7"/><path d="M410 480 A90 90 0 0 1 500 390 M410 480H500" fill="none" stroke="var(--warn)" strokeWidth="1"/><text x="451" y="504" textAnchor="middle">DOOR</text>
      {visible.map((o,i) => { const x = 100 + (failed && o.id === 'desk_1' ? 1.3 : o.x)*100; const y = 480 - (failed && o.id === 'desk_1' ? 2.9 : o.y)*100; const w=(o.rotation===90?o.h:o.w)*100; const h=(o.rotation===90?o.w:o.h)*100; return <g key={o.id} className={active && o.id.includes(active.replace('_1','')) ? 'highlight' : ''} onMouseEnter={() => setHovered(o.id)} onMouseLeave={() => setHovered(null)} onFocus={() => setHovered(o.id)} onBlur={() => setHovered(null)} tabIndex={isStatic ? undefined : 0} aria-label={`${o.id}, position ${failed && o.id === 'desk_1' ? '1.3, 2.9' : `${o.x}, ${o.y}`} metres`} style={{cursor:'pointer',animation: isStatic ? undefined : `object-in .45s ease-out ${i*.08}s both`}}>
        <rect className="furniture" x={x-w/2} y={y-h/2} width={w} height={h} rx="2" fill={o.tint} fillOpacity=".14"/>
        {o.id === 'bed_1' && <><rect x={x-w/2+8} y={y-h/2+8} width={w/2-12} height="28" rx="3" fill="none" stroke="var(--text)" strokeWidth=".7"/><rect x={x+4} y={y-h/2+8} width={w/2-12} height="28" rx="3" fill="none" stroke="var(--text)" strokeWidth=".7"/><line x1={x-w/2} y1={y-h/2+45} x2={x+w/2} y2={y-h/2+45} stroke="var(--text)" strokeWidth=".7"/></>}
        {o.id === 'wardrobe_1' && <line x1={x} y1={y-h/2} x2={x} y2={y+h/2} stroke="var(--text)" strokeWidth=".7"/>}
        <line x1={x-5} y1={y+h/2-5} x2={x+5} y2={y+h/2-5} stroke="var(--text)" strokeWidth="1"/>
        {o.id !== 'nightstand_1' && <text className="object-name" x={x} y={y+2} textAnchor="middle">{o.label}</text>}
      </g> })}
      {!failed && <circle cx="305" cy="110" r="7" fill="var(--small)" fillOpacity=".3" stroke="var(--text)" strokeWidth="1" aria-label="table lamp on nightstand"/>}
      {!failed && <g><rect x="170" y="160" width="120" height="60" fill="none" stroke="var(--text)" strokeDasharray="5 4" opacity=".45"/><path d="M295 190 C335 210 354 163 382 135" fill="none" stroke="var(--text)" strokeDasharray="3 4" opacity=".45"/><path d="M168 157l7 7m0-7l-7 7" stroke="var(--text)" opacity=".55"/><circle cx="463" cy="440" r="13" fill="var(--surface)" stroke="var(--accent)"/><path d="M457 440l4 4 8-9" fill="none" stroke="var(--accent)" strokeWidth="1.5"/></g>}
      {failed && <g fill="none" stroke="var(--violation)" strokeWidth="1.3"><path d="M130 150 q-12 -9 0 -19 q-4 -13 12 -13 q4 -13 18 -9 q8 -12 19 -5 q11 -9 20 -1 q15 -5 20 5 q16 -4 19 9 q13 0 13 13 q11 9 3 18 q7 12 -3 19 q4 13 -9 17 q-2 14 -17 12 q-8 10 -19 3 q-12 8 -21 1 q-14 6 -19 -4 q-14 3 -17 -9 q-14 -1 -13 -14 q-9 -8 -1 -17Z"/><path d="M250 130 L300 105 L350 105"/><text x="354" y="108" style={{fill:'var(--violation)',fontSize:9}}>Collision: desk / bed</text></g>}
      {relations && <g fill="none" stroke="var(--accent)" strokeWidth="1" strokeDasharray="3 3"><path d={failed ? 'M230 190 L300 80' : 'M390 115 L300 80'} stroke={failed?'var(--violation)':'var(--accent)'}/><path d="M305 110 L200 190"/><path d="M390 175 L390 115"/><text x="335" y="95" style={{fill:failed?'var(--violation)':'var(--accent)',fontSize:8}}>NEAR</text><text x="213" y="145" style={{fill:'var(--accent)',fontSize:8}}>BESIDE</text><text x="396" y="150" style={{fill:'var(--accent)',fontSize:8}}>FACING</text></g>}
      <text x="100" y="531">FLOOR PLAN / ITERATION {failed ? '00' : '01'}</text><text x="500" y="531" textAnchor="end">SPATIALMIND</text>
    </svg>
    {active && !isStatic && (() => {const o=objects.find(x=>x.id.includes(active.replace('_1','')));return o && <div className="hover-card"><strong>{o.id}</strong><span>pose {failed && o.id === 'desk_1' ? '1.3, 2.9' : `${o.x}, ${o.y}`} · {o.rotation}°<br/>size {o.w} × {o.h} m<br/>clearance {failed && o.id === 'desk_1' ? 'collision' : 'checked'}</span></div>})()}
  </div>
}
