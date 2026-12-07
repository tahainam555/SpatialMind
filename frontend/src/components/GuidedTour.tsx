import { useEffect, useState } from 'react';

const steps=[['spatial-lab','See spatial reasoning in action','Move the desk into the bed or select Create collision. Repair position remembers the rejected pose and moves the desk. This simplified example illustrates the real refinement loop.'],['prompt-panel','Describe the room','Use the composer below the scene to enter furniture and relationships, such as a desk near a window. Agent 1 creates a structured specification. Optional reference photos provide semantic cues.'],['fault-control','Challenge the planner','In Scene settings, enable Inject Fault to deliberately create a collision in the real pipeline. Keep at least one refinement loop to allow verification to trigger repair.'],['generate-control','Generate and verify','Run understanding, planning, construction, verification and refinement. Geometry determines pass/fail; the optional vision check reports semantic agreement.'],['result-tabs','Inspect the evidence','Use the tabs on this page to review verification, retrieved assets, scene spec, spatial memory, traces, payload, and evaluation. Generate a scene to see your own results.'],['appearance-controls','Change spatial presentation','Switch theme, layout, typography, and playground materials to see how visual organization affects attention and readability. These settings do not change the AI scene geometry.']];

interface GuidedTourProps {
  step: number;
  onStep: (step: number) => void;
  onClose: () => void;
  inline?: boolean;
}

export function GuidedTour({ step, onStep, onClose, inline = false }: GuidedTourProps) {
  const [rect, setRect] = useState({ top: 0, left: 0, width: 0, height: 0 });

  useEffect(() => {
    if (inline || step < 0) return;
    const target = document.getElementById(steps[step][0]);
    if (!target) return;
    target.scrollIntoView({ block: 'nearest' });
    const update = () => {
      const { top, left, width, height } = target.getBoundingClientRect();
      setRect({ top, left, width, height });
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(target);
    window.addEventListener('resize', update);
    window.addEventListener('scroll', update, true);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', update);
      window.removeEventListener('scroll', update, true);
    };
  }, [inline, step]);

  if (step < 0) return null;
  const [, title, description] = steps[step];
  const lastStep = step === steps.length - 1;

  return <>
    {!inline && <div className="tour-highlight" style={rect} />}
    <aside className={inline ? 'workspace-inline-guide' : 'tour-popover'} aria-label="SpatialMind guided tour"
      style={inline ? undefined : {
        left: Math.max(12, Math.min(rect.left, window.innerWidth - 340)),
        top: Math.max(12, Math.min(rect.top + Math.min(rect.height, 65) + 12, window.innerHeight - 290)),
      }}>
      <div>
        <div className="eyebrow">Guided tour / {step + 1} of {steps.length}</div>
        <h3>{title}</h3>
        <p>{description}</p>
      </div>
      <div className="tour-actions">
        <button onClick={onClose}>Skip</button>
        <button disabled={!step} onClick={() => onStep(step - 1)}>Back</button>
        <button className="lab-primary" onClick={() => lastStep ? onClose() : onStep(step + 1)}>
          {lastStep ? 'Finish' : 'Next →'}
        </button>
      </div>
    </aside>
  </>;
}
