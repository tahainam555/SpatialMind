import React, { useState } from 'react';
import { prettyCategory, styleFor } from '../colors';
import type { Opening, PlacedObject, Room, Violation } from '../types';

interface SceneViewerProps {
  room: Room;
  objects: PlacedObject[];
  violations?: Violation[];
  /** Required front clearance per object id (metres), from the scene payload. */
  clearances?: Record<string, number>;
}

const SVG_W = 640;
const SVG_H = 540;
const PADDING = 56;
const INK = '#0f172a';
const MUTED = '#94a3b8';
const DOOR = '#d97706';
const WINDOW = '#0284c7';
const BAD = '#dc2626';
const ACCENT = '#4f46e5';

export const SceneViewer: React.FC<SceneViewerProps> = ({
  room,
  objects,
  violations = [],
  clearances = {},
}) => {
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [showClearance, setShowClearance] = useState<boolean>(true);

  // Plan coordinates: (0,0) is the south-west corner, x grows east, y grows north.
  // SVG coordinates: (0,0) is top-left and y grows down, so y is flipped.
  const scale = Math.min((SVG_W - PADDING * 2) / room.width, (SVG_H - PADDING * 2) / room.depth);
  const roomSvgW = room.width * scale;
  const roomSvgH = room.depth * scale;
  const offsetX = (SVG_W - roomSvgW) / 2;
  const offsetY = (SVG_H - roomSvgH) / 2;
  const toSvgX = (x: number) => offsetX + x * scale;
  const toSvgY = (y: number) => offsetY + (room.depth - y) * scale;

  const violatingIds = new Set<string>(violations.flatMap((v) => v.objects));

  // Wall segment endpoints in SVG space plus the inward unit normal (also in SVG space).
  const openingGeometry = (op: Opening) => {
    const lo = op.offset - op.width / 2;
    const hi = op.offset + op.width / 2;
    switch (op.wall) {
      case 'north':
        return { p1: [toSvgX(lo), offsetY], p2: [toSvgX(hi), offsetY], n: [0, 1] };
      case 'south':
        return { p1: [toSvgX(lo), offsetY + roomSvgH], p2: [toSvgX(hi), offsetY + roomSvgH], n: [0, -1] };
      case 'east':
        return { p1: [offsetX + roomSvgW, toSvgY(lo)], p2: [offsetX + roomSvgW, toSvgY(hi)], n: [-1, 0] };
      default:
        return { p1: [offsetX, toSvgY(lo)], p2: [offsetX, toSvgY(hi)], n: [1, 0] };
    }
  };

  // Floor objects first, items resting on furniture (lamps) on top.
  const ordered = [...objects].sort((a, b) => (a.elevation ?? 0) - (b.elevation ?? 0));
  const hovered = objects.find((o) => o.id === hoveredId);
  const categories = [...new Set(objects.map((o) => o.category))];

  return (
    <div className="card plan-card">
      <div className="card-head">
        <div>
          <h3 className="card-title">Floor plan</h3>
          <p className="card-sub">
            {room.width.toFixed(1)} × {room.depth.toFixed(1)} m · ceiling {room.height.toFixed(1)} m · hover an object to inspect it
          </p>
        </div>
        <label className="switch">
          <input type="checkbox" checked={showClearance} onChange={(e) => setShowClearance(e.target.checked)} />
          <span className="switch-track" />
          Clearance zones
        </label>
      </div>

      <div className="plan-canvas">
        <svg viewBox={`0 0 ${SVG_W} ${SVG_H}`} className="room-svg" preserveAspectRatio="xMidYMid meet">
          <defs>
            <pattern id="grid-minor" width={scale * 0.5} height={scale * 0.5} patternUnits="userSpaceOnUse">
              <path d={`M ${scale * 0.5} 0 L 0 0 0 ${scale * 0.5}`} fill="none" stroke="#eef0f4" strokeWidth="1" />
            </pattern>
            <pattern id="grid-major" width={scale} height={scale} patternUnits="userSpaceOnUse">
              <path d={`M ${scale} 0 L 0 0 0 ${scale}`} fill="none" stroke="#e2e6ec" strokeWidth="1.2" />
            </pattern>
            <marker id="arrow-front" viewBox="0 0 10 10" refX="6" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill={ACCENT} />
            </marker>
            <marker id="arrow-bad" viewBox="0 0 10 10" refX="6" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill={BAD} />
            </marker>
            <filter id="soft-shadow" x="-10%" y="-10%" width="120%" height="120%">
              <feDropShadow dx="0" dy="2" stdDeviation="4" floodColor="#0f172a" floodOpacity="0.08" />
            </filter>
          </defs>

          {/* Room shell */}
          <rect x={offsetX} y={offsetY} width={roomSvgW} height={roomSvgH} fill="#ffffff" filter="url(#soft-shadow)" />
          <rect x={offsetX} y={offsetY} width={roomSvgW} height={roomSvgH} fill="url(#grid-minor)" />
          <rect x={offsetX} y={offsetY} width={roomSvgW} height={roomSvgH} fill="url(#grid-major)" />
          <rect x={offsetX} y={offsetY} width={roomSvgW} height={roomSvgH} fill="none" stroke="#334155" strokeWidth="5" />

          {/* Compass */}
          <g transform={`translate(${SVG_W - 30}, 34)`}>
            <circle r="15" fill="#ffffff" stroke="#e2e6ec" />
            <path d="M 0 -10 L 5 4 L 0 1 L -5 4 Z" fill="#334155" />
            <text y="-19" className="plan-cardinal" textAnchor="middle">N</text>
          </g>

          {/* Doors and windows */}
          {room.openings.map((op, idx) => {
            const { p1, p2, n } = openingGeometry(op);
            const isWindow = op.kind === 'window';
            const color = isWindow ? WINDOW : DOOR;
            const reach = op.width * scale;
            // Door: hinge at p1, leaf swings into the room; the verifier keeps the
            // square (opening width x reach) in front of the door free.
            const leaf = [p1[0] + n[0] * reach, p1[1] + n[1] * reach];
            const ax = p2[0] - p1[0];
            const ay = p2[1] - p1[1];
            const sweep = ax * (leaf[1] - p1[1]) - ay * (leaf[0] - p1[0]) > 0 ? 1 : 0;
            const zoneX = Math.min(p1[0], p2[0], leaf[0], p2[0] + n[0] * reach);
            const zoneY = Math.min(p1[1], p2[1], leaf[1], p2[1] + n[1] * reach);
            const zoneW = Math.abs(ax) + Math.abs(n[0]) * reach;
            const zoneH = Math.abs(ay) + Math.abs(n[1]) * reach;
            const labelX = (p1[0] + p2[0]) / 2 - n[0] * 30;
            const labelY = (p1[1] + p2[1]) / 2 - n[1] * 14 + (n[1] === 0 ? 4 : n[1] > 0 ? 0 : 6);
            return (
              <g key={`opening-${idx}`}>
                {!isWindow && (
                  <>
                    <rect x={zoneX} y={zoneY} width={zoneW} height={zoneH} fill="rgba(217, 119, 6, 0.06)" />
                    <line x1={p1[0]} y1={p1[1]} x2={leaf[0]} y2={leaf[1]} stroke={DOOR} strokeWidth="1.5" />
                    <path
                      d={`M ${p2[0]} ${p2[1]} A ${reach} ${reach} 0 0 ${sweep} ${leaf[0]} ${leaf[1]}`}
                      fill="none"
                      stroke={DOOR}
                      strokeOpacity="0.6"
                      strokeWidth="1.25"
                      strokeDasharray="4 3"
                    />
                  </>
                )}
                <line x1={p1[0]} y1={p1[1]} x2={p2[0]} y2={p2[1]} stroke="#ffffff" strokeWidth="7" />
                <line
                  x1={p1[0]}
                  y1={p1[1]}
                  x2={p2[0]}
                  y2={p2[1]}
                  stroke={color}
                  strokeWidth={isWindow ? 4 : 5}
                  strokeDasharray={isWindow ? '10 3' : undefined}
                />
                <text x={labelX} y={labelY} className="plan-opening" textAnchor="middle" fill={color}>
                  {isWindow ? 'Window' : 'Door'}
                </text>
              </g>
            );
          })}

          {/* Furniture */}
          {ordered.map((obj) => {
            const isHovered = hoveredId === obj.id;
            const isViolating = violatingIds.has(obj.id);
            const isSupported = Boolean(obj.supported_by);
            const styleInfo = styleFor(obj.category);

            const quarter = obj.rotation === 90 || obj.rotation === 270;
            const effW = (quarter ? obj.depth : obj.width) * scale;
            const effH = (quarter ? obj.width : obj.depth) * scale;
            const cx = toSvgX(obj.x);
            const cy = toSvgY(obj.y);
            const left = cx - effW / 2;
            const top = cy - effH / 2;

            // Front direction: rot 0 -> south, 90 -> east, 180 -> north, 270 -> west.
            const front: Record<number, [number, number]> = { 0: [0, 1], 90: [1, 0], 180: [0, -1], 270: [-1, 0] };
            const [fx, fy] = front[obj.rotation] ?? [0, 1];
            const half = (fx !== 0 ? effW : effH) / 2;

            const clearance = (clearances[obj.id] ?? 0) * scale;
            let zone: { x: number; y: number; w: number; h: number } | null = null;
            if (clearance > 0) {
              if (fx === 1) zone = { x: left + effW, y: top, w: clearance, h: effH };
              else if (fx === -1) zone = { x: left - clearance, y: top, w: clearance, h: effH };
              else if (fy === 1) zone = { x: left, y: top + effH, w: effW, h: clearance };
              else zone = { x: left, y: top - clearance, w: effW, h: clearance };
            }
            const stroke = isViolating ? BAD : styleInfo.stroke;
            // Pick the largest label size that fits inside the footprint (hover shows the rest).
            const name = prettyCategory(obj.category);
            const labelSize = [12.5, 10.5, 9].find((px) => name.length * px * 0.62 + 8 < effW && px + 8 < effH);
            const showLabel = !isSupported && labelSize !== undefined;

            return (
              <g
                key={obj.id}
                onMouseEnter={() => setHoveredId(obj.id)}
                onMouseLeave={() => setHoveredId(null)}
                className="plan-object"
              >
                {showClearance && zone && (isHovered || isViolating) && (
                  <rect
                    x={zone.x}
                    y={zone.y}
                    width={zone.w}
                    height={zone.h}
                    fill={isViolating ? 'rgba(220, 38, 38, 0.08)' : 'rgba(79, 70, 229, 0.08)'}
                    stroke={isViolating ? BAD : ACCENT}
                    strokeOpacity="0.5"
                    strokeDasharray="4 3"
                    rx="3"
                  />
                )}

                {isSupported ? (
                  <circle
                    cx={cx}
                    cy={cy}
                    r={Math.max(7, Math.min(effW, effH) / 2)}
                    fill="#fef3c7"
                    stroke={isViolating ? BAD : '#ca8a04'}
                    strokeWidth={isHovered ? 2.5 : 1.75}
                  />
                ) : (
                  <rect
                    x={left}
                    y={top}
                    width={effW}
                    height={effH}
                    fill={isViolating ? 'rgba(220, 38, 38, 0.12)' : styleInfo.fill}
                    stroke={stroke}
                    strokeWidth={isViolating || isHovered ? 2.5 : 1.5}
                    rx={4}
                  />
                )}

                {!isSupported && (
                  <line
                    x1={cx + fx * (half - Math.min(20, half * 0.6))}
                    y1={cy + fy * (half - Math.min(20, half * 0.6))}
                    x2={cx + fx * (half - 3)}
                    y2={cy + fy * (half - 3)}
                    stroke={isViolating ? BAD : ACCENT}
                    strokeWidth="2"
                    markerEnd={isViolating ? 'url(#arrow-bad)' : 'url(#arrow-front)'}
                  />
                )}

                {showLabel && (
                  <>
                    <text x={cx} y={cy + (effH > 44 ? -2 : labelSize / 3)} textAnchor="middle" className="plan-label" fill={INK} fontSize={labelSize}>
                      {name}
                    </text>
                    {effH > 44 && labelSize === 12.5 && effW > 74 && (
                      <text x={cx} y={cy + 12} textAnchor="middle" className="plan-sublabel" fill={MUTED}>
                        {obj.width.toFixed(1)} × {obj.depth.toFixed(1)} m
                      </text>
                    )}
                  </>
                )}
              </g>
            );
          })}

          {/* Scale bar */}
          <g transform={`translate(${SVG_W - PADDING - scale}, ${SVG_H - 18})`}>
            <line x1="0" y1="0" x2={scale} y2="0" stroke="#64748b" strokeWidth="2" />
            <line x1="0" y1="-4" x2="0" y2="4" stroke="#64748b" strokeWidth="1.5" />
            <line x1={scale} y1="-4" x2={scale} y2="4" stroke="#64748b" strokeWidth="1.5" />
            <text x={scale / 2} y="-7" textAnchor="middle" className="plan-sublabel" fill="#64748b">
              1 m
            </text>
          </g>
        </svg>
      </div>

      <div className="plan-footer">
        {hovered ? (
          <div className="inspector">
            <strong>{hovered.id}</strong>
            <span>
              at ({hovered.x.toFixed(2)}, {hovered.y.toFixed(2)}) m
            </span>
            <span>
              {hovered.width} × {hovered.depth} × {hovered.height} m
            </span>
            <span>rotated {hovered.rotation}°</span>
            {hovered.supported_by && (
              <span>
                on {hovered.supported_by} (z = {hovered.elevation.toFixed(2)} m)
              </span>
            )}
            {(clearances[hovered.id] ?? 0) > 0 && <span>needs {clearances[hovered.id].toFixed(1)} m in front</span>}
          </div>
        ) : (
          <div className="legend">
            {categories.map((c) => (
              <span key={c} className="legend-item">
                <span className="legend-swatch" style={{ background: styleFor(c).fill, borderColor: styleFor(c).stroke }} />
                {prettyCategory(c)}
              </span>
            ))}
            <span className="legend-item">
              <span className="legend-line" style={{ background: DOOR }} /> Door
            </span>
            <span className="legend-item">
              <span className="legend-line dashed" style={{ color: WINDOW }} /> Window
            </span>
            <span className="legend-item">
              <span className="legend-arrow">→</span> Front
            </span>
          </div>
        )}
      </div>
    </div>
  );
};
