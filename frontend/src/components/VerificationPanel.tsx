import React, { useState } from 'react';
import type { SemanticReport, VerificationReport } from '../types';
import { Icon } from './Icon';

interface VerificationPanelProps {
  initialReport: VerificationReport;
  finalReport: VerificationReport;
  refined: boolean;
  iterations: number;
  semantic?: SemanticReport | null;
}

const CHECKS: Array<{ key: string; label: string }> = [
  { key: 'collisions', label: 'Collisions' },
  { key: 'boundary_violations', label: 'Out of bounds' },
  { key: 'opening_blocks', label: 'Door / window' },
  { key: 'clearance_violations', label: 'Clearance' },
  { key: 'support_violations', label: 'Support' },
];

/** "NEAR(desk, window)" -> ["near", "desk, window"] for readable rows. */
const splitConstraint = (c: string): [string, string] => {
  const m = /^(\w+)\((.*)\)$/.exec(c);
  return m ? [m[1].replace(/_/g, ' ').toLowerCase(), m[2]] : [c, ''];
};

const SemanticSection: React.FC<{ report: SemanticReport }> = ({ report }) => {
  const [showImage, setShowImage] = useState(false);
  const oracle = report.verifier === 'geometric-oracle';
  return (
    <section className="verif-section">
      <div className="section-head">
        <h4>
          <Icon name="eye" size={16} /> Semantic check
        </h4>
        <span className={`chip ${oracle ? 'muted' : 'info'}`}>{oracle ? 'geometric oracle' : report.verifier}</span>
      </div>
      <p className="note">
        {report.message}
        {report.status === 'ok' && !oracle && ` · ${Math.round(report.agreement * 100)}% agreement with geometry`}
      </p>
      {report.results.length > 0 && (
        <ul className="rows">
          {report.results.map((r, i) => {
            const [kind, args] = splitConstraint(r.constraint);
            return (
              <li key={`sr-${i}`} className={`row ${r.satisfied ? 'ok' : 'bad'}`}>
                <span className="row-icon">
                  <Icon name={r.satisfied ? 'check' : 'x'} size={14} />
                </span>
                <span className="row-main">
                  <span className="row-kind">{kind}</span> {args}
                  <span className="row-detail">
                    {oracle ? r.statement : `${r.reason} · confidence ${r.confidence.toFixed(2)}`}
                    {!r.agrees && <strong className="disagree"> · disagrees with geometry</strong>}
                  </span>
                </span>
              </li>
            );
          })}
        </ul>
      )}
      {report.image_png_b64 && (
        <button type="button" className="link-btn" onClick={() => setShowImage((v) => !v)}>
          {showImage ? 'Hide' : 'Show'} the image the verifier sees
        </button>
      )}
      {showImage && report.image_png_b64 && (
        <img className="semantic-image" src={`data:image/png;base64,${report.image_png_b64}`} alt="Rendered plan sent to the vision model" />
      )}
    </section>
  );
};

export const VerificationPanel: React.FC<VerificationPanelProps> = ({
  initialReport,
  finalReport,
  refined,
  iterations,
  semantic,
}) => {
  const m = finalReport.metrics;
  const met = m.constraints_satisfied ?? 0;
  const total = m.constraints_total ?? 0;

  return (
    <div className="card verif-card">
      <div className="card-head">
        <div>
          <h3 className="card-title">Verification</h3>
          <p className="card-sub">Agent 4 · geometric checks on the final layout</p>
        </div>
        <span className={`chip ${finalReport.passed ? 'ok' : 'bad'} chip-lg`}>
          <Icon name={finalReport.passed ? 'check' : 'alert'} size={14} />
          {finalReport.passed ? 'Valid' : 'Issues'} · {Math.round(finalReport.score * 100)}%
        </span>
      </div>

      {refined && (
        <div className="callout info">
          <Icon name="loop" size={18} />
          <div>
            <strong>Repaired by the refinement loop.</strong> The first layout had{' '}
            {initialReport.violations.length} violation{initialReport.violations.length === 1 ? '' : 's'}; spatial
            memory recorded the rejected poses and the planner fixed them in {iterations} iteration
            {iterations === 1 ? '' : 's'}.
          </div>
        </div>
      )}

      <div className="checks">
        {CHECKS.map(({ key, label }) => {
          const v = m[key] ?? 0;
          return (
            <div key={key} className={`check ${v === 0 ? 'ok' : 'bad'}`}>
              <span className="check-val">{v}</span>
              <span className="check-lbl">{label}</span>
            </div>
          );
        })}
        <div className={`check ${met === total ? 'ok' : 'bad'}`}>
          <span className="check-val">
            {met}/{total}
          </span>
          <span className="check-lbl">Constraints</span>
        </div>
      </div>

      {finalReport.violations.length > 0 && (
        <section className="verif-section">
          <div className="section-head">
            <h4 className="danger">
              <Icon name="alert" size={16} /> Remaining violations
            </h4>
          </div>
          <ul className="rows">
            {finalReport.violations.map((v, i) => (
              <li key={`v-${i}`} className="row bad">
                <span className={`sev sev-${v.severity}`}>{v.severity}</span>
                <span className="row-main">
                  {v.message}
                  {v.suggestion && <span className="row-detail">Suggested: {v.suggestion}</span>}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {finalReport.constraint_results.length > 0 && (
        <section className="verif-section">
          <div className="section-head">
            <h4>
              <Icon name="target" size={16} /> Requirements
            </h4>
          </div>
          <ul className="rows">
            {finalReport.constraint_results.map((c, i) => {
              const [kind, args] = splitConstraint(c.constraint);
              return (
                <li key={`cr-${i}`} className={`row ${c.satisfied ? 'ok' : 'bad'}`}>
                  <span className="row-icon">
                    <Icon name={c.satisfied ? 'check' : 'x'} size={14} />
                  </span>
                  <span className="row-main">
                    <span className="row-kind">{kind}</span> {args}
                  </span>
                  <span className="row-aside">{c.detail}</span>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {semantic && <SemanticSection report={semantic} />}
    </div>
  );
};
