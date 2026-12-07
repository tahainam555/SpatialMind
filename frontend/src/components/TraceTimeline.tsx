import React from 'react';
import type { GenerationResult, TraceStep } from '../types';
import { Icon, type IconName } from './Icon';

const STAGES: Record<string, { label: string; agent: string; icon: IconName }> = {
  understand: { label: 'Understand', agent: 'Agent 1', icon: 'brain' },
  plan: { label: 'Plan with spatial memory', agent: 'Agent 2', icon: 'layout' },
  inject_fault: { label: 'Fault injected', agent: 'Evaluation', icon: 'alert' },
  construct: { label: 'Construct scene', agent: 'Agent 3', icon: 'cube' },
  verify: { label: 'Verify geometry', agent: 'Agent 4', icon: 'shield' },
  replan: { label: 'Re-plan from memory', agent: 'Refinement loop', icon: 'loop' },
  semantic_verify: { label: 'Semantic check', agent: 'Agent 4', icon: 'eye' },
  render: { label: 'Blender build & render', agent: 'Agent 3', icon: 'film' },
  done: { label: 'Final scene', agent: 'Controller', icon: 'sparkle' },
};

/** Compact five-step summary of the closed loop, shown above the results. */
export const PipelineStepper: React.FC<{ result: GenerationResult }> = ({ result }) => {
  const last = (stage: string): TraceStep | undefined => [...result.trace].reverse().find((s) => s.stage === stage);
  const replans = result.trace.filter((s) => s.stage === 'replan').length;
  const verify = last('verify');
  const steps: Array<{ icon: IconName; agent: string; title: string; detail: string; state: 'ok' | 'bad' | 'idle' }> = [
    { icon: 'brain', agent: 'Agent 1', title: 'Understand', detail: last('understand')?.summary ?? '', state: 'ok' },
    { icon: 'layout', agent: 'Agent 2', title: 'Plan', detail: last('plan')?.summary ?? '', state: 'ok' },
    { icon: 'cube', agent: 'Agent 3', title: 'Construct', detail: last('construct')?.summary ?? '', state: 'ok' },
    {
      icon: 'shield',
      agent: 'Agent 4',
      title: 'Verify',
      detail: verify?.summary ?? '',
      state: verify?.passed === false ? 'bad' : 'ok',
    },
    {
      icon: 'loop',
      agent: 'Loop',
      title: 'Refine',
      detail: replans === 0 ? 'not needed' : `${replans} re-plan${replans === 1 ? '' : 's'} from memory`,
      state: replans === 0 ? 'idle' : result.passed ? 'ok' : 'bad',
    },
  ];
  return (
    <ol className="stepper">
      {steps.map((s, i) => (
        <li key={s.title} className={`step ${s.state}`}>
          <span className="step-icon">
            <Icon name={s.icon} size={18} />
          </span>
          <span className="step-text">
            <span className="step-agent">{s.agent}</span>
            <span className="step-title">{s.title}</span>
            <span className="step-detail" title={s.detail}>
              {s.detail}
            </span>
          </span>
          {i < steps.length - 1 && <span className="step-link" aria-hidden="true" />}
        </li>
      ))}
    </ol>
  );
};

interface TraceTimelineProps {
  result: GenerationResult;
}

export const TraceTimeline: React.FC<TraceTimelineProps> = ({ result }) => {
  const { trace, total_ms: totalMs, refined, fault_injected: faultInjected, memory } = result;
  return (
    <div className="trace-grid">
      <div className="card">
        <div className="card-head">
          <div>
            <h3 className="card-title">Controller trace</h3>
            <p className="card-sub">Every state-machine transition, in order</p>
          </div>
          <div className="chip-row">
            {faultInjected && <span className="chip warn">fault injected</span>}
            {refined && <span className="chip info">self-repaired</span>}
            <span className="chip muted">
              <Icon name="clock" size={13} /> {totalMs.toFixed(0)} ms
            </span>
          </div>
        </div>
        <ol className="timeline">
          {trace.map((step, idx) => {
            const info = STAGES[step.stage] ?? { label: step.stage, agent: '', icon: 'sparkle' as IconName };
            const state = step.passed === false ? 'bad' : step.passed === true ? 'ok' : '';
            return (
              <li key={`step-${idx}`} className={`tl-item ${state}`}>
                <span className="tl-marker">
                  <Icon name={info.icon} size={15} />
                </span>
                <div className="tl-body">
                  <div className="tl-head">
                    <span className="tl-title">{info.label}</span>
                    <span className="tl-agent">{info.agent}</span>
                    {step.iteration > 0 && <span className="chip muted">iteration {step.iteration}</span>}
                    <span className="tl-time">{step.duration_ms.toFixed(1)} ms</span>
                  </div>
                  <div className="tl-summary">
                    {step.summary}
                    {step.passed === true && <span className="chip ok">passed</span>}
                    {step.passed === false && <span className="chip bad">violations</span>}
                  </div>
                </div>
              </li>
            );
          })}
        </ol>
      </div>

      <div className="card">
        <div className="card-head">
          <div>
            <h3 className="card-title">Spatial memory log</h3>
            <p className="card-sub">
              {memory.events.length} events · {Object.keys(memory.objects).length} objects · iteration {memory.iteration}
            </p>
          </div>
          <Icon name="database" size={18} className="muted-icon" />
        </div>
        <ol className="events">
          {memory.events.map((e, idx) => (
            <li key={`ev-${idx}`} className={`event ev-${e.action}`}>
              <span className="event-iter">#{e.iteration}</span>
              <span className="event-action">{e.action.replace(/_/g, ' ')}</span>
              <span className="event-detail">{e.detail}</span>
            </li>
          ))}
        </ol>
      </div>
    </div>
  );
};
