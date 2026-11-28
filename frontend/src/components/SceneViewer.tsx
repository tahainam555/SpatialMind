import React, { useState } from 'react';
import { styleFor } from '../colors';
import type { Opening, PlacedObject, Room, Violation } from '../types';

interface SceneViewerProps {
  room: Room;
  objects: PlacedObject[];
  violations?: Violation[];
  /** Required front clearance per object id (metres), from the scene payload. */
  clearances?: Record<string, number>;
}

const SVG_W = 600;
const SVG_H = 520;
const PADDING = 50;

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
        return {
          p1: [toSvgX(lo), offsetY + roomSvgH],
          p2: [toSvgX(hi), offsetY + roomSvgH],
          n: [0, -1],
        };
      case 'east':
        return {
          p1: [offsetX + roomSvgW, toSvgY(lo)],
          p2: [offsetX + roomSvgW, toSvgY(hi)],
          n: [-1, 0],
        };
      default:
        return { p1: [offsetX, toSvgY(lo)], p2: [offsetX, toSvgY(hi)], n: [1, 0] };
    }
  };

  // Floor objects first, items resting on furniture (lamps) on top.
  const ordered = [...objects].sort((a, b) => (a.elevation ?? 0) - (b.elevation ?? 0));
  const hovered = objects.find((o) => o.id === hoveredId);

  return (
    <div className="scene-viewer-card">
      <div className="scene-viewer-header">
        <div className="scene-title-group">
          <span className="live-dot" />
          <h3 className="scene-title">2D Top-Down Spatial Layout</h3>
          <span className="room-dim-pill">
            {room.width.toFixed(1)}m × {room.depth.toFixed(1)}m ({room.height.toFixed(1)}m H)
          </span>
        </div>
        <div className="scene-controls">
          <label className="toggle-label">
            <input
              type="checkbox"
              checked={showClearance}
              onChange={(e) => setShowClearance(e.target.checked)}
            />
            Show Clearance Zones
          </label>
        </div>
      </div>

      <div className="canvas-wrapper">
        <svg viewBox={`0 0 ${SVG_W} ${SVG_H}`} className="room-svg" preserveAspectRatio="xMidYMid meet">
          <defs>
            <pattern id="grid-pattern" width={scale * 0.5} height={scale * 0.5} patternUnits="userSpaceOnUse">
              <path
                d={`M ${scale * 0.5} 0 L 0 0 0 ${scale * 0.5}`}
                fill="none"
                stroke="rgba(255, 255, 255, 0.04)"
                strokeWidth="1"
              />
            </pattern>
            <pattern id="major-grid" width={scale} height={scale} patternUnits="userSpaceOnUse">
              <path
                d={`M ${scale} 0 L 0 0 0 ${scale}`}
                fill="none"
                stroke="rgba(255, 255, 255, 0.08)"
                strokeWidth="1.2"
              />
            </pattern>
            <marker
              id="arrow-front"
              viewBox="0 0 10 10"
              refX="6"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#38bdf8" />
            </marker>
          </defs>

          <rect width={SVG_W} height={SVG_H} fill="#0d1117" />

          <g>
            <rect x={offsetX} y={offsetY} width={roomSvgW} height={roomSvgH} fill="#161b22" stroke="#30363d" strokeWidth="2" />
            <rect x={offsetX} y={offsetY} width={roomSvgW} height={roomSvgH} fill="url(#grid-pattern)" />
            <rect x={offsetX} y={offsetY} width={roomSvgW} height={roomSvgH} fill="url(#major-grid)" />
          </g>

          {/* Cardinal labels */}
          <text x={offsetX + roomSvgW / 2} y={offsetY - 12} className="cardinal-label" textAnchor="middle">
            NORTH
          </text>
          <text x={offsetX + roomSvgW / 2} y={offsetY + roomSvgH + 24} className="cardinal-label" textAnchor="middle">
            SOUTH
          </text>
          <text
            x={offsetX - 14}
            y={offsetY + roomSvgH / 2}
            className="cardinal-label"
            textAnchor="middle"
            transform={`rotate(-90 ${offsetX - 14} ${offsetY + roomSvgH / 2})`}
          >
            WEST
          </text>
          <text
            x={offsetX + roomSvgW + 16}
            y={offsetY + roomSvgH / 2}
            className="cardinal-label"
            textAnchor="middle"
            transform={`rotate(90 ${offsetX + roomSvgW + 16} ${offsetY + roomSvgH / 2})`}
          >
            EAST
          </text>

          {/* Doors and windows */}
          {room.openings.map((op, idx) => {
            const { p1, p2, n } = openingGeometry(op);
            const isWindow = op.kind === 'window';
            const color = isWindow ? '#38bdf8' : '#f59e0b';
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
            const labelX = (p1[0] + p2[0]) / 2 - n[0] * 14;
            const labelY = (p1[1] + p2[1]) / 2 - n[1] * 10 + (n[1] === 0 ? 0 : 4);
            return (
              <g key={`opening-${idx}`}>
                {!isWindow && (
                  <>
                    <rect x={zoneX} y={zoneY} width={zoneW} height={zoneH} fill="rgba(245, 158, 11, 0.06)" />
                    <line x1={p1[0]} y1={p1[1]} x2={leaf[0]} y2={leaf[1]} stroke="rgba(245, 158, 11, 0.6)" strokeWidth="1.5" />
                    <path
                      d={`M ${p2[0]} ${p2[1]} A ${reach} ${reach} 0 0 ${sweep} ${leaf[0]} ${leaf[1]}`}
                      fill="none"
                      stroke="rgba(245, 158, 11, 0.45)"
                      strokeWidth="1.5"
                      strokeDasharray="4 3"
                    />
                  </>
                )}
                <line x1={p1[0]} y1={p1[1]} x2={p2[0]} y2={p2[1]} stroke={color} strokeWidth="6" strokeLinecap="round" />
                <text x={labelX} y={labelY} className="opening-tag" textAnchor="middle" fill={color}>
                  {isWindow ? `Window ${op.width.toFixed(1)}m` : `Door ${op.width.toFixed(1)}m`}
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
            const arrowLen = (fx !== 0 ? effW : effH) / 2 + 14;

            const clearance = (clearances[obj.id] ?? 0) * scale;
            let zone: { x: number; y: number; w: number; h: number } | null = null;
            if (clearance > 0) {
              if (fx === 1) zone = { x: left + effW, y: top, w: clearance, h: effH };
              else if (fx === -1) zone = { x: left - clearance, y: top, w: clearance, h: effH };
              else if (fy === 1) zone = { x: left, y: top + effH, w: effW, h: clearance };
              else zone = { x: left, y: top - clearance, w: effW, h: clearance };
            }

            return (
              <g
                key={obj.id}
                onMouseEnter={() => setHoveredId(obj.id)}
                onMouseLeave={() => setHoveredId(null)}
                className="furniture-group"
                style={{ cursor: 'pointer' }}
              >
                {showClearance && isHovered && zone && (
                  <rect
                    x={zone.x}
                    y={zone.y}
                    width={zone.w}
                    height={zone.h}
                    fill="rgba(56, 189, 248, 0.12)"
                    stroke="rgba(56, 189, 248, 0.4)"
                    strokeDasharray="3 3"
                    rx="3"
                  />
                )}

                <rect
                  x={left}
                  y={top}
                  width={effW}
                  height={effH}
                  fill={isViolating ? 'rgba(239, 68, 68, 0.35)' : styleInfo.fill}
                  stroke={isViolating ? '#ef4444' : isHovered ? '#60a5fa' : styleInfo.stroke}
                  strokeWidth={isViolating || isHovered ? 2.5 : 1.5}
                  strokeDasharray={isSupported ? '3 2' : undefined}
                  rx={isSupported ? effW / 2 : 4}
                  className="furniture-box"
                />

                {!isSupported && (
                  <line
                    x1={cx}
                    y1={cy}
                    x2={cx + fx * arrowLen * 0.75}
                    y2={cy + fy * arrowLen * 0.75}
                    stroke={isViolating ? '#ef4444' : '#38bdf8'}
                    strokeWidth="2"
                    markerEnd="url(#arrow-front)"
                  />
                )}

                {isSupported ? (
                  <text x={cx} y={cy} textAnchor="middle" dominantBaseline="central" className="furniture-sublabel" fill="#fef9c3">
                    lamp
                  </text>
                ) : (
                  <text x={cx} y={cy} textAnchor="middle" dominantBaseline="central" className="furniture-label" fill="#f1f5f9">
                    {obj.category.replace('_', ' ')}
                  </text>
                )}

                {!isSupported && effH > 35 && (
                  <text x={cx} y={cy + 13} textAnchor="middle" className="furniture-sublabel" fill="rgba(255, 255, 255, 0.55)">
                    {obj.width.toFixed(1)}×{obj.depth.toFixed(1)}m
                  </text>
                )}
              </g>
            );
          })}

          {/* Scale legend */}
          <g transform={`translate(${SVG_W - 110}, ${SVG_H - 24})`}>
            <line x1="0" y1="0" x2={scale} y2="0" stroke="#94a3b8" strokeWidth="2.5" />
            <line x1="0" y1="-4" x2="0" y2="4" stroke="#94a3b8" strokeWidth="1.5" />
            <line x1={scale} y1="-4" x2={scale} y2="4" stroke="#94a3b8" strokeWidth="1.5" />
            <text x={scale / 2} y="-6" textAnchor="middle" fill="#94a3b8" fontSize="10">
              1.0 metre
            </text>
          </g>
        </svg>
      </div>

      {hovered && (
        <div className="hover-inspector">
          <span className="inspector-id">📦 {hovered.id}</span>
          <span className="inspector-badge">
            Pos: ({hovered.x.toFixed(2)}m, {hovered.y.toFixed(2)}m)
          </span>
          <span className="inspector-badge">
            Dim: {hovered.width}m W × {hovered.depth}m D × {hovered.height}m H
          </span>
          <span className="inspector-badge">Rot: {hovered.rotation}° CCW</span>
          {hovered.supported_by && (
            <span className="inspector-badge">
              On: {hovered.supported_by} (z = {hovered.elevation.toFixed(2)}m)
            </span>
          )}
          {(clearances[hovered.id] ?? 0) > 0 && (
            <span className="inspector-badge">Clearance: {clearances[hovered.id].toFixed(1)}m</span>
          )}
        </div>
      )}
    </div>
  );
};
