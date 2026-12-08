import { LoopStrip } from './loop-strip';
import { PlanCanvas } from './plan-canvas';

const colors = [
  ['Background', '--bg'], ['Canvas', '--surface2'], ['Surface', '--surface'], ['Line', '--line'],
  ['Ink', '--ink'], ['Muted', '--muted'], ['Accent', '--accent'], ['Violation', '--violation'],
  ['Glass', '--glass'], ['Sleeping', '--sleeping'], ['Work', '--work'], ['Storage', '--storage'],
];

export function BrandPage() {
  return <main className="studio-brand-page sample-components">
    <span className="studio-kicker">SpatialMind / Visual identity</span>
    <h1>Made for clear thinking.</h1>
    <section>
      <h2>Color, with purpose.</h2>
      <div className="studio-swatches">{colors.map(([label, token]) =>
        <div key={token}><span style={{ background: `var(${token})` }} />{label}<small>{token}</small></div>
      )}</div>
    </section>
    <section>
      <h2>Type &amp; details.</h2>
      <div className="studio-type-specimens">
        <div><span className="studio-kicker">Display / Instrument Serif</span><p>A considered space.</p></div>
        <div><span className="studio-kicker">Interface / Geist</span><p>Clarity in every detail.</p></div>
        <div><span className="studio-kicker">Technical / Geist Mono</span><p>x: 2.9 · y: 3.65</p></div>
      </div>
    </section>
    <section><h2>The refinement loop.</h2><LoopStrip static /></section>
    <section><h2>The floor plan.</h2><div className="studio-brand-plan"><PlanCanvas static relations /></div></section>
  </main>;
}
