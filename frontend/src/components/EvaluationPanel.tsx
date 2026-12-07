import React, { useState } from 'react';
import type { EvaluationReport, SystemSummary } from '../types';
import { Icon } from './Icon';

const SYSTEM_LABELS: Record<string, { label: string; note: string }> = {
  baseline: { label: 'Baseline', note: 'single pass · no memory · no verification' },
  single_pass: { label: 'Single pass', note: 'memory + verification · no refinement' },
  full: { label: 'Full system', note: 'memory + verification + refinement' },
  'single_pass+fault': { label: 'Fault, no loop', note: 'corrupted layout · refinement off' },
  'full+fault': { label: 'Fault + loop', note: 'corrupted layout · refinement on' },
};

const pct = (v: number) => `${Math.round(v * 100)}%`;
const isOurs = (s: string) => s === 'full' || s === 'full+fault';

const Bar: React.FC<{ value: number; tone: 'ok' | 'bad' | 'accent' }> = ({ value, tone }) => (
  <span className="bar">
    <span className={`bar-fill ${tone}`} style={{ width: `${Math.max(2, Math.round(value * 100))}%` }} />
  </span>
);

const Comparison: React.FC<{ summaries: SystemSummary[] }> = ({ summaries }) => {
  const maxCollisions = Math.max(1, ...summaries.map((s) => s.collisions));
  return (
    <div className="compare">
      <div className="compare-row compare-head">
        <span />
        <span>Valid scenes</span>
        <span>Relations satisfied</span>
        <span>Collisions</span>
      </div>
      {summaries.map((s) => (
        <div key={s.system} className={`compare-row ${isOurs(s.system) ? 'ours' : ''}`}>
          <span className="compare-name">
            <strong>{SYSTEM_LABELS[s.system]?.label ?? s.system}</strong>
            <small>{SYSTEM_LABELS[s.system]?.note}</small>
          </span>
          <span className="compare-cell">
            <Bar value={s.pass_rate} tone={s.pass_rate === 1 ? 'ok' : 'bad'} />
            <b>{pct(s.pass_rate)}</b>
          </span>
          <span className="compare-cell">
            <Bar value={s.relation_satisfaction} tone="accent" />
            <b>{pct(s.relation_satisfaction)}</b>
          </span>
          <span className="compare-cell">
            <Bar value={s.collisions / maxCollisions} tone={s.collisions === 0 ? 'ok' : 'bad'} />
            <b>{s.collisions}</b>
          </span>
        </div>
      ))}
    </div>
  );
};

export const EvaluationPanel: React.FC = () => {
  const [report, setReport] = useState<EvaluationReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [useConfigured, setUseConfigured] = useState(false);

  const run = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch('/api/evaluate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ use_configured_provider: useConfigured }),
      });
      if (!res.ok) throw new Error(`Evaluation failed (${res.status})`);
      setReport((await res.json()) as EvaluationReport);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Evaluation failed');
    } finally {
      setLoading(false);
    }
  };

  const r = report?.refinement;
  const full = report?.summaries.find((s) => s.system === 'full');
  const baseline = report?.summaries.find((s) => s.system === 'baseline');

  return (
    <div className="eval-page">
      <div className="page-intro">
        <div>
          <span className="eyebrow">Proposal §9 · functional evaluation</span>
          <h2>Does spatial memory and the verify–refine loop help?</h2>
          <p>
            Ten prepared prompts (bedrooms, living rooms, offices) are understood once, then laid out by five systems: a
            no-memory baseline, single pass, the full closed loop, and both with a deliberately corrupted layout.
          </p>
        </div>
        <div className="intro-actions">
          <button type="button" className="btn btn-primary btn-lg" disabled={loading} onClick={run}>
            {loading ? (
              <>
                <span className="spinner" /> Running benchmark…
              </>
            ) : (
              <>
                <Icon name="play" size={16} /> {report ? 'Run again' : 'Run evaluation'}
              </>
            )}
          </button>
          <label className="switch">
            <input type="checkbox" checked={useConfigured} onChange={(e) => setUseConfigured(e.target.checked)} />
            <span className="switch-track" />
            Use the configured LLM (slower, uses quota)
          </label>
        </div>
      </div>

      {error && (
        <div className="callout bad">
          <Icon name="alert" size={18} /> {error}
        </div>
      )}

      {loading && (
        <div className="card empty-eval">
          <span className="spinner spinner-dark" />
          <p>Running 10 prompts × 5 systems…</p>
        </div>
      )}

      {!report && !loading && (
        <div className="card empty-eval">
          <Icon name="chart" size={36} />
          <p>Run the benchmark to compare the systems. It takes a few seconds with the offline parser.</p>
        </div>
      )}

      {!loading && report && r && full && baseline && (
        <>
          <div className="kpis">
            <div className="kpi">
              <span className="kpi-label">Valid scenes, full system</span>
              <span className="kpi-value ok">{pct(full.pass_rate)}</span>
              <span className="kpi-foot">baseline: {pct(baseline.pass_rate)}</span>
            </div>
            <div className="kpi">
              <span className="kpi-label">Relations satisfied</span>
              <span className="kpi-value">{pct(full.relation_satisfaction)}</span>
              <span className="kpi-foot">baseline: {pct(baseline.relation_satisfaction)}</span>
            </div>
            <div className="kpi">
              <span className="kpi-label">Injected faults repaired</span>
              <span className="kpi-value ok">
                {r.repaired}/{r.faulted_runs}
              </span>
              <span className="kpi-foot">
                without the loop: {r.repaired_without_loop}/{r.faulted_runs}
              </span>
            </div>
            <div className="kpi">
              <span className="kpi-label">Score before → after repair</span>
              <span className="kpi-value">
                {r.mean_score_before.toFixed(2)} → {r.mean_score_after.toFixed(2)}
              </span>
              <span className="kpi-foot">{r.mean_iterations.toFixed(1)} refinement iterations on average</span>
            </div>
          </div>

          <div className="card">
            <div className="card-head">
              <div>
                <h3 className="card-title">System comparison</h3>
                <p className="card-sub">
                  {report.cases} prompts · understanding by {report.provider === 'mock' ? 'the offline parser' : report.provider} · {(report.duration_ms / 1000).toFixed(1)} s
                </p>
              </div>
            </div>
            <Comparison summaries={report.summaries} />
          </div>

          <div className="eval-tables">
            <div className="card">
              <div className="card-head">
                <h3 className="card-title">All metrics</h3>
              </div>
              <div className="table-scroll">
                <table className="table">
                  <thead>
                    <tr>
                      <th>System</th>
                      <th>Complete</th>
                      <th>Bounds</th>
                      <th>Clearance</th>
                      <th>Door/window</th>
                      <th>Support</th>
                      <th>Iterations</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.summaries.map((s) => (
                      <tr key={s.system} className={isOurs(s.system) ? 'ours' : ''}>
                        <td>{SYSTEM_LABELS[s.system]?.label ?? s.system}</td>
                        <td>{pct(s.completeness)}</td>
                        <td className={s.boundary_violations ? 'bad' : ''}>{s.boundary_violations}</td>
                        <td className={s.clearance_violations ? 'bad' : ''}>{s.clearance_violations}</td>
                        <td className={s.opening_blocks ? 'bad' : ''}>{s.opening_blocks}</td>
                        <td className={s.support_violations ? 'bad' : ''}>{s.support_violations}</td>
                        <td>{s.mean_iterations.toFixed(2)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="card">
              <div className="card-head">
                <h3 className="card-title">Per prompt · full system</h3>
              </div>
              <div className="table-scroll">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Case</th>
                      <th>Room</th>
                      <th>Objects</th>
                      <th>Relations</th>
                      <th>Baseline collisions</th>
                      <th>Valid</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.runs
                      .filter((run) => run.system === 'full')
                      .map((run) => {
                        const base = report.runs.find((b) => b.case_id === run.case_id && b.system === 'baseline');
                        return (
                          <tr key={run.case_id}>
                            <td>{run.case_id}</td>
                            <td>{run.room_type.replace('_', ' ')}</td>
                            <td>
                              {run.objects_placed}/{run.objects_requested}
                            </td>
                            <td>
                              {run.relations_satisfied}/{run.relations_total}
                            </td>
                            <td className={base?.collisions ? 'bad' : ''}>{base?.collisions ?? '–'}</td>
                            <td>
                              <span className={`chip ${run.passed ? 'ok' : 'bad'}`}>
                                <Icon name={run.passed ? 'check' : 'x'} size={12} />
                              </span>
                            </td>
                          </tr>
                        );
                      })}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
          {report.errors.length > 0 && (
            <div className="callout bad">
              {report.errors.map((e) => (
                <div key={e.case_id}>
                  <strong>{e.case_id}</strong>: {e.error}
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
};
