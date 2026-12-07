'use client'

import { Canvas } from '@react-three/fiber'
import { Line, OrbitControls } from '@react-three/drei'
import { useState } from 'react'
import { PlanCanvas } from './plan-canvas'

const furniture = [
  { id: 'bed', name: 'Bed', x: 1, y: 2.9 },
  { id: 'desk', name: 'Desk', x: 2.9, y: 3.65 },
  { id: 'wardrobe', name: 'Wardrobe', x: 3.7, y: 1.9 },
  { id: 'chair', name: 'Chair', x: 2.9, y: 3.05 },
  { id: 'nightstand', name: 'Nightstand', x: 2.05, y: 3.7 },
]

type BoxProps = { position: [number, number, number]; size: [number, number, number]; color: string }
function Box({ position, size, color }: BoxProps) {
  return <mesh position={position} castShadow receiveShadow><boxGeometry args={size} /><meshStandardMaterial color={color} roughness={0.85} /></mesh>
}

function Furniture({ id, color }: { id: string; color: string }) {
  const light = '#f5f1e4'
  const wood = color
  if (id === 'bed') return <>
    <Box position={[0,.16,0]} size={[1.6,.25,2]} color={wood}/>
    <Box position={[0,.32,0]} size={[1.48,.17,1.86]} color={light}/>
    <Box position={[0,.43,.24]} size={[1.47,.08,1.05]} color={color}/>
    <Box position={[-.37,.45,-.62]} size={[.61,.12,.37]} color={light}/><Box position={[.37,.45,-.62]} size={[.61,.12,.37]} color={light}/>
    <Box position={[0,.52,-.96]} size={[1.62,.9,.1]} color={wood}/>
  </>
  if (id === 'desk') return <>
    <Box position={[0,.72,0]} size={[1.2,.1,.6]} color={wood}/>
    {[-.49,.49].flatMap(x => [-.22,.22].map(z => <Box key={`${x}-${z}`} position={[x,.35,z]} size={[.07,.7,.07]} color={wood}/>))}
    <Box position={[0,.8,-.05]} size={[.45,.035,.29]} color="#e7e7db"/><Box position={[0,.96,-.19]} size={[.45,.3,.035]} color="#465a58"/>
  </>
  if (id === 'wardrobe') return <>
    <Box position={[0,.77,0]} size={[.6,1.54,1.2]} color={wood}/>
    <Box position={[-.307,.8,-.31]} size={[.025,1.43,.56]} color="#d9dfd0"/><Box position={[-.307,.8,.31]} size={[.025,1.43,.56]} color="#d9dfd0"/>
    <Box position={[-.328,.8,-.045]} size={[.025,.16,.025]} color="#58695d"/><Box position={[-.328,.8,.045]} size={[.025,.16,.025]} color="#58695d"/>
  </>
  if (id === 'chair') return <>
    <Box position={[0,.45,0]} size={[.5,.1,.5]} color={wood}/><Box position={[0,.75,.2]} size={[.5,.55,.09]} color={wood}/>
    {[-.19,.19].flatMap(x => [-.18,.18].map(z => <Box key={`${x}-${z}`} position={[x,.22,z]} size={[.055,.44,.055]} color={wood}/>))}
  </>
  return <><Box position={[0,.24,0]} size={[.45,.48,.4]} color={wood}/><Box position={[0,.31,-.206]} size={[.37,.18,.015]} color="#d9dfd0"/><Box position={[0,.31,-.22]} size={[.08,.025,.02]} color="#58695d"/><mesh position={[0,.57,0]} castShadow><cylinderGeometry args={[.018,.018,.2,12]}/><meshStandardMaterial color="#58695d"/></mesh><mesh position={[0,.71,0]} castShadow><coneGeometry args={[.14,.19,16]}/><meshStandardMaterial color={light}/></mesh></>
}

function Room({ failed, relations, selected, onSelect, explode, materials }: { failed: boolean; relations: boolean; selected: string | null; onSelect: (id: string) => void; explode: number; materials: string }) {
  return <>
    <ambientLight intensity={1.5} /><directionalLight position={[3, 8, 5]} intensity={2.1} castShadow shadow-mapSize={[1024,1024]} />
    <Box position={[0,-.08,0]} size={[4.15,.16,4.15]} color="#c7d0c4"/>
    {Array.from({length: 8}, (_, i) => <Box key={i} position={[-1.75 + i * .5,.005,0]} size={[.008,.01,4]} color="#b3c0b4"/>)}
    <Box position={[0,.72,-2.06]} size={[4.15,1.45,.12]} color="#e9eee5"/><Box position={[-2.06,.72,0]} size={[.12,1.45,4.15]} color="#e9eee5"/>
    <Box position={[0,.83,-1.99]} size={[1.52,.72,.03]} color="#9ab9b5"/><Box position={[0,.83,-1.96]} size={[.04,.77,.04]} color="#f7f7ed"/><Box position={[0,1.2,-1.96]} size={[1.58,.04,.04]} color="#f7f7ed"/><Box position={[0,.47,-1.96]} size={[1.58,.04,.04]} color="#f7f7ed"/>
    {furniture.map((item, index) => {
      const x = failed && item.id === 'desk' ? 1.3 : item.x
      const y = failed && item.id === 'desk' ? 2.9 : item.y
      const isCollision = failed && (item.id === 'bed' || item.id === 'desk')
      const palette = materials === 'clay' ? ['#bc755f', '#dfbb84', '#c9a78a'] :
        materials === 'cool' ? ['#818bc9', '#82bdcc', '#a0b4ce'] : ['#a6b7a4', '#a7aa89', '#b8c8b3']
      const color = isCollision ? '#cc715e' : selected === item.id ? '#d7a958' : palette[item.id === 'bed' ? 0 : item.id === 'wardrobe' ? 2 : 1]
      return <group key={item.id} position={[x - 2, explode * .002 * (index + 1), 2 - y]} onClick={event => { event.stopPropagation(); onSelect(item.id) }}><Furniture id={item.id} color={color}/></group>
    })}
    {relations && <><Line points={[[failed ? -.7 : .9, .15, failed ? -.9 : -1.65], [0, .15, -1.95]]} color={failed ? '#cf6957' : '#32866b'} lineWidth={2} dashed dashSize={.12} gapSize={.08} /><Line points={[[-1, .12, -.9], [.05, .12, -1.7]]} color="#32866b" lineWidth={2} dashed dashSize={.12} gapSize={.08} /></>}
    <OrbitControls enablePan={false} minDistance={4.5} maxDistance={10} minPolarAngle={.25} maxPolarAngle={Math.PI / 2.1} />
  </>
}

export function IsometricView({ failed, relations, selected, onSelect, materials }: { failed: boolean; relations: boolean; selected: string | null; onSelect: (id: string) => void; materials: string }) {
  const [explode, setExplode] = useState(0)
  return <>
    <div className="three-stage">
      <div className="three-stage-label"><span className="live-dot" /> 3D STUDY <span> / DRAG TO ORBIT</span></div>
      <div className="scene-render"><Canvas shadows dpr={[1, 1.5]} camera={{ position: [6, 6, 6], fov: 36 }} fallback={<PlanCanvas failed={failed} relations={relations} highlighted={selected} />}><Room failed={failed} relations={relations} selected={selected} onSelect={onSelect} explode={explode} materials={materials} /></Canvas></div>
      <div className={`scene-verdict ${failed ? 'is-failed' : ''}`}><span className="live-dot" /><div>{failed ? 'Collision detected' : 'Room to breathe'}<small>{failed ? 'The desk overlaps the bed' : 'Sample placement is clear'}</small></div></div>
      <div className="stage-scale">4M <span>×</span> 4M<br/><small>ROOM FOOTPRINT</small></div>
    </div>
    <div className="three-controls"><div className="object-picker" aria-label="Select a room object"><span>EXPLORE OBJECTS</span>{furniture.map(item => <button key={item.id} type="button" aria-pressed={selected === item.id} className={selected === item.id ? 'active' : ''} onClick={() => onSelect(item.id)}>{item.name}</button>)}</div><label className="explode-control">Explode layers <input aria-label="Explode layers" type="range" min="0" max="100" value={explode} onChange={event => setExplode(Number(event.target.value))} /><span className="mono">{explode}%</span></label></div>
  </>
}
