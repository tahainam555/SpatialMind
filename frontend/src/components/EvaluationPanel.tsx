import React, { useState } from 'react';
import type { EvaluationReport } from '../types';

const SYSTEM_LABELS: Record<string, { label: string; note: string }> = {
  baseline: { label: 'Baseline', note: 'single pass, no spatial memory, no verification' },
  single_pass: { label: 'Single pass', note: 'spatial memory + verification, no refinement' },
  full: { label: 'Full system', note: 'memory + verification + refinement loop' },
  'single_pass+fault': { label: 'Fault, no loop', note: 'corrupted layout, refinement disabled' },
  'full+fault': { label: 'Fault + loop', note: 'corrupted layout, refinement enabled' },
};

const pct = (v: number) => `${Math.round(v * 100)}%`;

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

  return (
    <div className="json-card eval-card">
      <div className="json-header">
        <h4>Evaluation Suite (Proposal §9 functional criteria)</h4>
        <span className="badge badge-provider">{report ? `${report.cases} prompts · ${report.provider}` : 'not run yet'}</span>
      </div>
      <p className="payload-note">
        Every prepared prompt (bedroom, living room, office) is understood once and planned by each
        system. The baseline is a sanity check that spatial memory and the verify-replan loop
        improve output quality; it is not a research comparison.
      </p>

      <div className="eval-actions">
        <label className="toggle-label">
          <input type="checkbox" checked={useConfigured} onChange={(e) => setUseConfigured(e.target.checked)} />
          Use the configured LLM for understanding (slower, uses API quota)
        </label>
        <button type="button" className="primary-cta eval-run-btn" disabled={loading} onClick={run}>
          {loading ? (
            <>
              <span className="spinner" /> Running benchmark...
            </>
          ) : (
            '▶ Run Evaluation'
          )}
        </button>
      </div>
      {error && <div className="error-banner">⚠️ {error}</div>}

      {report && r && (
        <>
          <div className="metrics-grid eval-headline">
            <div className="metric-box">
              <span className="metric-val" style={{ color: '#4ade80' }}>
                {r.repaired}/{r.faulted_runs}
              </span>
              <span className="metric-lbl">Faults repaired by loop</span>
            </div>
            <div className="metric-box">
              <span className="metric-val" style={{ color: '#f87171' }}>
                {r.repaired_without_loop}/{r.faulted_runs}
              </span>
              <span className="metric-lbl">Repaired without loop</span>
            </div>
            <div className="metric-box">
              <span className="metric-val" style={{ color: '#38bdf8' }}>
                {r.mean_score_before.toFixed(2)} → {r.mean_score_after.toFixed(2)}
              </span>
              <span className="metric-lbl">Score before → after</span>
            </div>
            <div className="metric-box">
              <span className="metric-val">{r.mean_iterations.toFixed(1)}</span>
              <span className="metric-lbl">Mean refinements</span>
            </div>
          </div>

          <div className="table-scroll">
            <table className="eval-table">
              <thead>
                <tr>
                  <th>System</th>
                  <th>Pass rate</th>
                  <th>Completeness</th>
                  <th>Relations met</th>
                  <th>Collisions</th>
                  <th>Out of bounds</th>
                  <th>Clearance</th>
                  <th>Door/window</th>
                  <th>Support</th>
                  <th>Iterations</th>
                </tr>
              </thead>
              <tbody>
                {report.summaries.map((s) => (
                  <tr key={s.system} className={s.system === 'full' || s.system === 'full+fault' ? 'row-highlight' : ''}>
                    <td>
                      <strong>{SYSTEM_LABELS[s.system]?.label ?? s.system}</strong>
                      <div className="cell-note">{SYSTEM_LABELS[s.system]?.note}</div>
                    </td>
                    <td className={s.pass_rate === 1 ? 'cell-good' : 'cell-bad'}>{pct(s.pass_rate)}</td>
                    <td>{pct(s.completeness)}</td>
                    <td>{pct(s.relation_satisfaction)}</td>
                    <td className={s.collisions === 0 ? 'cell-good' : 'cell-bad'}>{s.collisions}</td>
                    <td>{s.boundary_violations}</td>
                    <td>{s.clearance_violations}</td>
                    <td>{s.opening_blocks}</td>
                    <td>{s.support_violations}</td>
                    <td>{s.mean_iterations.toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h5 className="sub-heading">Per-prompt results (full system)</h5>
          <div className="table-scroll">
            <table className="eval-table">
              <thead>
                <tr>
                  <th>Case</th>
                  <th>Room</th>
                  <th>Objects</th>
                  <th>Relations</th>
                  <th>Baseline collisions</th>
                  <th>Passed</th>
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
                        <td>{base?.collisions ?? '-'}</td>
                        <td className={run.passed ? 'cell-good' : 'cell-bad'}>{run.passed ? '✓' : '✗'}</td>
                      </tr>
                    );
                  })}
              </tbody>
            </table>
          </div>
          {report.errors.length > 0 && (
            <ul className="violations-list">
              {report.errors.map((e) => (
                <li key={e.case_id} className="violation-item">
                  <span className="v-kind">[{e.case_id}]</span> {e.error}
                </li>
              ))}
            </ul>
          )}
          <p className="payload-note">Completed in {(report.duration_ms / 1000).toFixed(1)} s.</p>
        </>
      )}
    </div>
  );
};
