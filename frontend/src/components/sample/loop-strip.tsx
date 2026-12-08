'use client'
import { RotateCcw } from 'lucide-react'
import { motion, useReducedMotion } from 'motion/react'
import { useState } from 'react'

const steps = [ ['Understand','0.4 ms'], ['Plan','18 ms'], ['Construct','2 ms'], ['Verify','6 ms'], ['Semantic','1.2 s'], ['Render','skipped'] ]
export function LoopStrip({ static: isStatic = false }: { static?: boolean }) {
  const [replay, setReplay] = useState(0)
  const reduced = useReducedMotion()
  return <div className="loop-body">
    <div className="loop-heading"><div><strong>The living loop</strong><span className="loop-caption">One plan, refined until verified.</span></div>{!isStatic && <button className="quiet-btn" onClick={() => setReplay(v => v + 1)}><RotateCcw size={12}/> Replay</button>}</div>
    <div className="loop-track" aria-label="Understand, plan, construct, verify, replan, semantic, render">
      <div className="loop-line"/><div className="loop-nodes">{steps.map(([name, time], index) => <div key={name} className="loop-node" title={`${name}: ${time}`}><motion.span className="node-dot" initial={false} animate={isStatic || reduced ? {} : { scale: [1, 1.35, 1] }} transition={{ delay: replay ? index * .35 : 0, duration: .35 }} key={`${replay}-${name}`}/><span>{name}</span></div>)}</div>
      <svg className="loop-arc" viewBox="0 0 200 40" preserveAspectRatio="none" aria-hidden="true"><path d="M190 0 C190 36 10 36 10 0"/></svg><span className="arc-label">Replan</span><div className="loop-spacer"/>
      {!isStatic && !reduced && replay > 0 && <motion.div key={replay} aria-hidden="true" style={{position:'absolute',top:27,left:'8%',width:7,height:7,borderRadius:'50%',background:'var(--accent)'}} animate={{left:['8%','58%','58%','25%','58%','92%'],top:[27,27,27,53,27,27],background:['var(--accent)','var(--accent)','var(--violation)','var(--violation)','var(--accent)','var(--accent)']}} transition={{duration:3.5,ease:'easeInOut',times:[0,.36,.4,.55,.7,1]}}/>}
    </div>
  </div>
}
