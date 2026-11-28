import React, { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { styleFor } from '../colors';
import type { RenderResult, ScenePayload } from '../types';

interface Viewer3DProps {
  scene: ScenePayload;
  violatingIds: string[];
  render?: RenderResult | null;
}

// Must match spatialmind/blender/build_scene.py so the browser preview equals the Blender build.
const WALL_T = 0.1;
const DOOR_H = 2.1;
const SILL = 0.9;
const HEAD = 2.1;

type Piece = { cx: number; cy: number; cz: number; sx: number; sy: number; sz: number };

/** Wall boxes in plan coordinates (x east, y north, z up), with holes for doors/windows. */
function wallPieces(scene: ScenePayload): Piece[] {
  const { width: W, depth: D, height: H, openings } = scene.room;
  const out: Piece[] = [];
  for (const wall of ['north', 'south', 'east', 'west'] as const) {
    const length = wall === 'north' || wall === 'south' ? W : D;
    const ext = wall === 'north' || wall === 'south' ? WALL_T : 0;
    const holes = openings
      .filter((o) => o.wall === wall)
      .map((o) => ({ lo: o.offset - o.width / 2, hi: o.offset + o.width / 2, kind: o.kind }))
      .sort((a, b) => a.lo - b.lo);
    const spans: Array<[number, number, number, number]> = [];
    let cursor = -ext;
    for (const h of holes) {
      if (h.lo > cursor) spans.push([cursor, h.lo, 0, H]);
      if (h.kind === 'door') spans.push([h.lo, h.hi, DOOR_H, H]);
      else {
        spans.push([h.lo, h.hi, 0, SILL]);
        spans.push([h.lo, h.hi, HEAD, H]);
      }
      cursor = Math.max(cursor, h.hi);
    }
    if (length + ext > cursor) spans.push([cursor, length + ext, 0, H]);
    for (const [lo, hi, z0, z1] of spans) {
      const mid = (lo + hi) / 2;
      const along = hi - lo;
      const cz = (z0 + z1) / 2;
      const sz = z1 - z0;
      if (along <= 1e-6 || sz <= 1e-6) continue;
      if (wall === 'north') out.push({ cx: mid, cy: D + WALL_T / 2, cz, sx: along, sy: WALL_T, sz });
      else if (wall === 'south') out.push({ cx: mid, cy: -WALL_T / 2, cz, sx: along, sy: WALL_T, sz });
      else if (wall === 'east') out.push({ cx: W + WALL_T / 2, cy: mid, cz, sx: WALL_T, sy: along, sz });
      else out.push({ cx: -WALL_T / 2, cy: mid, cz, sx: WALL_T, sy: along, sz });
    }
  }
  return out;
}

// Plan (x, y, z-up) -> three.js (x, y-up, z): x stays, plan z -> y, plan y -> -z.
const toThree = (x: number, y: number, z: number) => new THREE.Vector3(x, z, -y);

export const Viewer3D: React.FC<Viewer3DProps> = ({ scene, violatingIds, render }) => {
  const mountRef = useRef<HTMLDivElement>(null);
  const violatingKey = violatingIds.join(',');

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return;
    const violating = new Set(violatingKey ? violatingKey.split(',') : []);
    const { width: W, depth: D, height: H } = scene.room;

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.shadowMap.enabled = true;
    renderer.setSize(mount.clientWidth, mount.clientHeight);
    mount.appendChild(renderer.domElement);

    const world = new THREE.Scene();
    world.background = new THREE.Color(0x0d1117);

    const camera = new THREE.PerspectiveCamera(45, mount.clientWidth / mount.clientHeight, 0.1, 100);
    const span = Math.max(W, D);
    camera.position.copy(toThree(W * 1.15, -D * 0.75, H + span * 0.9));
    const centre = toThree(W / 2, D / 2, 0.3);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.copy(centre);
    controls.enableDamping = true;
    controls.maxPolarAngle = Math.PI / 2.05;
    controls.update();

    world.add(new THREE.HemisphereLight(0xffffff, 0x334155, 1.4));
    const sun = new THREE.DirectionalLight(0xffffff, 1.6);
    sun.position.copy(toThree(W * 0.2, -D * 0.4, H + 6));
    sun.target.position.copy(centre);
    sun.castShadow = true;
    sun.shadow.mapSize.set(1024, 1024);
    const shadowCam = sun.shadow.camera;
    shadowCam.left = -span;
    shadowCam.right = span;
    shadowCam.top = span;
    shadowCam.bottom = -span;
    world.add(sun, sun.target);

    const disposables: Array<{ dispose: () => void }> = [];
    const box = (sx: number, sy: number, sz: number, mat: THREE.Material) => {
      const geo = new THREE.BoxGeometry(sx, sz, sy); // three: (x, y-up, z)
      disposables.push(geo);
      return new THREE.Mesh(geo, mat);
    };

    const floorMat = new THREE.MeshStandardMaterial({ color: 0x2b2f36, roughness: 0.9 });
    const floor = box(W, D, 0.02, floorMat);
    floor.position.copy(toThree(W / 2, D / 2, -0.01));
    floor.receiveShadow = true;
    world.add(floor);

    const wallMat = new THREE.MeshStandardMaterial({ color: 0xe2e8f0, transparent: true, opacity: 0.22 });
    for (const p of wallPieces(scene)) {
      const m = box(p.sx, p.sy, p.sz, wallMat);
      m.position.copy(toThree(p.cx, p.cy, p.cz));
      world.add(m);
    }
    for (const op of scene.room.openings) {
      const color = op.kind === 'door' ? 0xf59e0b : 0x38bdf8;
      const mat = new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.55 });
      const z0 = op.kind === 'door' ? 0 : SILL;
      const z1 = op.kind === 'door' ? DOOR_H : HEAD;
      const horizontal = op.wall === 'north' || op.wall === 'south';
      const m = box(horizontal ? op.width : 0.02, horizontal ? 0.02 : op.width, z1 - z0, mat);
      const along = op.offset;
      const pos =
        op.wall === 'north' ? [along, D] : op.wall === 'south' ? [along, 0] : op.wall === 'east' ? [W, along] : [0, along];
      m.position.copy(toThree(pos[0], pos[1], (z0 + z1) / 2));
      world.add(m);
    }

    for (const obj of scene.objects) {
      const [w, d, h] = obj.dimensions;
      const [x, y, z] = obj.location;
      const bad = violating.has(obj.id);
      const mat = new THREE.MeshStandardMaterial({
        color: bad ? 0xef4444 : styleFor(obj.category).hex,
        roughness: 0.6,
        emissive: bad ? 0x7f1d1d : 0x000000,
      });
      disposables.push(mat);
      const group = new THREE.Group();
      const body = box(w, d, h, mat);
      body.position.set(0, h / 2, 0);
      body.castShadow = true;
      body.receiveShadow = true;
      group.add(body);
      // Front edge marker: plan local -y (the object's front) is three local +z.
      if (!obj.supported_by) {
        const markerMat = new THREE.MeshBasicMaterial({ color: 0x38bdf8 });
        disposables.push(markerMat);
        const marker = box(w * 0.8, 0.05, 0.03, markerMat);
        marker.position.set(0, h + 0.016, d / 2 - 0.03);
        group.add(marker);
      }
      group.position.copy(toThree(x, y, z));
      group.rotation.y = (obj.rotation_z_deg * Math.PI) / 180;
      world.add(group);
    }
    disposables.push(floorMat, wallMat);

    let frame = 0;
    const animate = () => {
      frame = requestAnimationFrame(animate);
      controls.update();
      renderer.render(world, camera);
    };
    animate();

    const resize = new ResizeObserver(() => {
      const { clientWidth: cw, clientHeight: ch } = mount;
      if (cw === 0 || ch === 0) return;
      camera.aspect = cw / ch;
      camera.updateProjectionMatrix();
      renderer.setSize(cw, ch);
    });
    resize.observe(mount);

    return () => {
      cancelAnimationFrame(frame);
      resize.disconnect();
      controls.dispose();
      disposables.forEach((d) => d.dispose());
      renderer.dispose();
      mount.removeChild(renderer.domElement);
    };
  }, [scene, violatingKey]);

  const rendered = render?.status === 'rendered' && render.run_id ? render : null;

  return (
    <div className="viewer3d-card">
      <div className="scene-viewer-header">
        <div className="scene-title-group">
          <span className="live-dot" />
          <h3 className="scene-title">3D Scene Preview</h3>
          <span className="room-dim-pill">{scene.format}</span>
        </div>
        <span className="viewer3d-hint">Drag to orbit · scroll to zoom · right-drag to pan</span>
      </div>
      <div ref={mountRef} className="viewer3d-canvas" />

      <div className="render-strip">
        {rendered ? (
          <>
            <div className="render-strip-head">
              <strong>Blender {rendered.blender_version}</strong> · {rendered.message}
              {rendered.construction_issues.length === 0 ? (
                <span className="step-badge-pass"> ✓ built geometry matches the plan</span>
              ) : (
                <span className="step-badge-fail"> ✗ {rendered.construction_issues.join('; ')}</span>
              )}
            </div>
            <div className="render-images">
              {rendered.renders.map((name) => (
                <img key={name} src={`/api/renders/${rendered.run_id}/${name}`} alt={`Blender ${name}`} />
              ))}
            </div>
          </>
        ) : (
          <p className="payload-note">
            {render?.status === 'failed'
              ? `Blender render failed: ${render.message}`
              : 'Browser preview of the verified scene payload. Set BLENDER_PATH on the server to also build, render and save the scene in Blender (Agent 3).'}
          </p>
        )}
      </div>
    </div>
  );
};
