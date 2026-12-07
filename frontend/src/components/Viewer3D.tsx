import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { OBJLoader } from 'three/examples/jsm/loaders/OBJLoader.js';
import { styleFor } from '../colors';
import type { RenderResult, ScenePayload, ScenePayloadObject } from '../types';
import { Icon } from './Icon';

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

type Piece = { wall: string; cx: number; cy: number; cz: number; sx: number; sy: number; sz: number };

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
      if (wall === 'north') out.push({ wall, cx: mid, cy: D + WALL_T / 2, cz, sx: along, sy: WALL_T, sz });
      else if (wall === 'south') out.push({ wall, cx: mid, cy: -WALL_T / 2, cz, sx: along, sy: WALL_T, sz });
      else if (wall === 'east') out.push({ wall, cx: W + WALL_T / 2, cy: mid, cz, sx: WALL_T, sy: along, sz });
      else out.push({ wall, cx: -WALL_T / 2, cy: mid, cz, sx: WALL_T, sy: along, sz });
    }
  }
  return out;
}

// Plan (x, y, z-up) -> three.js (x, y-up, z): x stays, plan z -> y, plan y -> -z.
const toThree = (x: number, y: number, z: number) => new THREE.Vector3(x, z, -y);

// Parsed meshes and textures are cached per asset for the whole session.
const meshCache = new Map<string, Promise<THREE.Group>>();
const textureCache = new Map<string, Promise<THREE.Texture | null>>();
const hasMesh = (o: ScenePayloadObject) => o.asset_source !== 'procedural' && Boolean(o.model_path);

function loadMesh(asset: string): Promise<THREE.Group> {
  let p = meshCache.get(asset);
  if (!p) {
    p = new OBJLoader().loadAsync(`/api/asset-files/model/${asset}`);
    meshCache.set(asset, p);
    p.catch(() => meshCache.delete(asset));
  }
  return p;
}

function loadTexture(asset: string): Promise<THREE.Texture | null> {
  let p = textureCache.get(asset);
  if (!p) {
    p = new THREE.TextureLoader()
      .loadAsync(`/api/asset-files/texture/${asset}`)
      .then((t) => {
        t.colorSpace = THREE.SRGBColorSpace;
        t.anisotropy = 4;
        return t;
      })
      .catch(() => null);
    textureCache.set(asset, p);
  }
  return p;
}

export const Viewer3D: React.FC<Viewer3DProps> = ({ scene, violatingIds, render }) => {
  const mountRef = useRef<HTMLDivElement>(null);
  const violatingKey = violatingIds.join(',');
  const meshCount = scene.objects.filter(hasMesh).length;
  const [useModels, setUseModels] = useState(true);
  const [loaded, setLoaded] = useState(0);

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return;
    let disposed = false;
    setLoaded(0);
    const violating = new Set(violatingKey ? violatingKey.split(',') : []);
    const { width: W, depth: D, height: H } = scene.room;

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.05;
    renderer.setSize(mount.clientWidth, mount.clientHeight);
    mount.appendChild(renderer.domElement);

    const world = new THREE.Scene();
    world.background = new THREE.Color(0xeef1f6);

    const camera = new THREE.PerspectiveCamera(40, mount.clientWidth / mount.clientHeight, 0.1, 100);
    const span = Math.max(W, D);
    camera.position.copy(toThree(W / 2 + span * 1.05, D / 2 - span * 1.35, H + span * 1.05));
    const centre = toThree(W / 2, D / 2, 0.4);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.copy(centre);
    controls.enableDamping = true;
    controls.maxPolarAngle = Math.PI / 2.05;
    controls.minDistance = 1.5;
    controls.maxDistance = span * 4;
    controls.update();

    world.add(new THREE.HemisphereLight(0xffffff, 0xc9c1b4, 1.35));
    const sun = new THREE.DirectionalLight(0xfff6e8, 2.1);
    sun.position.copy(toThree(W * 0.15, -D * 0.5, H + 5));
    sun.target.position.copy(centre);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.bias = -0.0004;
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

    // Ground and floor
    const groundMat = new THREE.ShadowMaterial({ opacity: 0.12 });
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(span * 6, span * 6), groundMat);
    ground.rotation.x = -Math.PI / 2;
    ground.position.copy(toThree(W / 2, D / 2, -0.021));
    ground.receiveShadow = true;
    disposables.push(ground.geometry, groundMat);
    world.add(ground);

    const floorMat = new THREE.MeshStandardMaterial({ color: 0xe9e1d4, roughness: 0.85 });
    const floor = box(W, D, 0.02, floorMat);
    floor.position.copy(toThree(W / 2, D / 2, -0.01));
    floor.receiveShadow = true;
    world.add(floor);
    const grid = new THREE.GridHelper(Math.ceil(span), Math.ceil(span), 0xcfc6b8, 0xdcd4c7);
    grid.scale.set(W / Math.ceil(span), 1, D / Math.ceil(span));
    grid.position.copy(toThree(W / 2, D / 2, 0.001));
    disposables.push(grid.geometry, grid.material as THREE.Material);
    world.add(grid);

    // Back walls read as walls; the two facing the camera stay see-through.
    const wallMat = new THREE.MeshStandardMaterial({ color: 0xffffff, transparent: true, opacity: 0.6, roughness: 0.9 });
    const nearWallMat = new THREE.MeshStandardMaterial({ color: 0xffffff, transparent: true, opacity: 0.12, depthWrite: false });
    const edgeMat = new THREE.LineBasicMaterial({ color: 0x94a3b8, transparent: true, opacity: 0.6 });
    for (const p of wallPieces(scene)) {
      const m = box(p.sx, p.sy, p.sz, p.wall === 'south' || p.wall === 'east' ? nearWallMat : wallMat);
      m.position.copy(toThree(p.cx, p.cy, p.cz));
      m.receiveShadow = true;
      const edges = new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry), edgeMat);
      disposables.push(edges.geometry);
      m.add(edges);
      world.add(m);
    }
    for (const op of scene.room.openings) {
      const color = op.kind === 'door' ? 0xd97706 : 0x0ea5e9;
      const mat = new THREE.MeshBasicMaterial({ color, transparent: true, opacity: op.kind === 'door' ? 0.35 : 0.22 });
      disposables.push(mat);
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
        roughness: 0.7,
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
      let marker: THREE.Mesh | null = null;
      if (!obj.supported_by) {
        const markerMat = new THREE.MeshBasicMaterial({ color: 0x4f46e5 });
        disposables.push(markerMat);
        marker = box(w * 0.8, 0.05, 0.03, markerMat);
        marker.position.set(0, h + 0.016, d / 2 - 0.03);
        group.add(marker);
      }
      group.position.copy(toThree(x, y, z));
      group.rotation.y = (obj.rotation_z_deg * Math.PI) / 180;
      world.add(group);

      if (useModels && hasMesh(obj)) {
        // Swap the box for the retrieved mesh, normalised to its base and scaled to the plan.
        Promise.all([loadMesh(obj.asset), obj.texture_path ? loadTexture(obj.asset) : Promise.resolve(null)])
          .then(([template, texture]) => {
            if (disposed) return;
            const model = template.clone(true);
            const meshMat = new THREE.MeshStandardMaterial({
              map: texture,
              color: texture ? 0xffffff : styleFor(obj.category).hex,
              roughness: 0.78,
              emissive: bad ? 0x991b1b : 0x000000,
              emissiveIntensity: bad ? 0.6 : 0,
            });
            disposables.push(meshMat);
            model.traverse((child) => {
              if (child instanceof THREE.Mesh) {
                child.material = meshMat;
                child.castShadow = true;
                child.receiveShadow = true;
              }
            });
            const bounds = new THREE.Box3().setFromObject(model);
            const size = bounds.getSize(new THREE.Vector3());
            const mid = bounds.getCenter(new THREE.Vector3());
            model.position.set(-mid.x, -bounds.min.y, -mid.z);
            const holder = new THREE.Group();
            holder.add(model);
            holder.scale.set(w / (size.x || 1), h / (size.y || 1), d / (size.z || 1));
            group.remove(body);
            if (marker) group.remove(marker);
            group.add(holder);
            setLoaded((n) => n + 1);
          })
          .catch(() => {
            /* keep the box: the plan is still shown faithfully */
          });
      }
    }
    disposables.push(floorMat, wallMat, nearWallMat, edgeMat);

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
      disposed = true;
      cancelAnimationFrame(frame);
      resize.disconnect();
      controls.dispose();
      disposables.forEach((d) => d.dispose());
      renderer.dispose();
      mount.removeChild(renderer.domElement);
    };
  }, [scene, violatingKey, useModels]);

  const rendered = render?.status === 'rendered' && render.run_id ? render : null;

  return (
    <div className="card viewer3d-card">
      <div className="card-head">
        <div>
          <h3 className="card-title">3D scene</h3>
          <p className="card-sub">Drag to orbit · scroll to zoom · right-drag to pan</p>
        </div>
        <div className="chip-row">
          {meshCount > 0 && useModels && (
            <span className="chip muted">
              {loaded}/{meshCount} meshes loaded
            </span>
          )}
          <div className="seg seg-sm" role="tablist" aria-label="3D display mode">
            <button type="button" className={useModels ? 'active' : ''} onClick={() => setUseModels(true)} disabled={meshCount === 0}>
              Models
            </button>
            <button type="button" className={!useModels ? 'active' : ''} onClick={() => setUseModels(false)}>
              Boxes
            </button>
          </div>
        </div>
      </div>
      <div ref={mountRef} className="viewer3d-canvas" />

      <div className="render-strip">
        {rendered ? (
          <>
            <div className="render-strip-head">
              <Icon name="film" size={16} />
              <strong>Blender {rendered.blender_version}</strong> · {rendered.message}
              {rendered.construction_issues.length === 0 ? (
                <span className="chip ok">built geometry matches the plan</span>
              ) : (
                <span className="chip bad">{rendered.construction_issues.join('; ')}</span>
              )}
            </div>
            <div className="render-images">
              {rendered.renders.map((name) => (
                <img key={name} src={`/api/renders/${rendered.run_id}/${name}`} alt={`Blender ${name}`} />
              ))}
            </div>
          </>
        ) : (
          <p className="note">
            {render?.status === 'failed'
              ? `Blender render failed: ${render.message}`
              : meshCount === 0
                ? 'Box preview of the verified scene payload. Index 3D-FUTURE or generate the demo pack to see furniture models.'
                : 'Browser preview of the verified payload with the retrieved meshes. Set BLENDER_PATH on the server to also build and render the scene in Blender.'}
          </p>
        )}
      </div>
    </div>
  );
};
