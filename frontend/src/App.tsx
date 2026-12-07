import { lazy, Suspense, useEffect, useState } from 'react';
import './App.css';
import { prettyCategory } from './colors';
import { AssetsPanel } from './components/AssetsPanel';
import { EvaluationPanel } from './components/EvaluationPanel';
import { Icon, type IconName } from './components/Icon';
import { SceneViewer } from './components/SceneViewer';
import { PipelineStepper, TraceTimeline } from './components/TraceTimeline';
import { VerificationPanel } from './components/VerificationPanel';
import type { GenerationResult, HealthInfo } from './types';

// three.js is large: load the 3D viewer only when its tab is opened.
const Viewer3D = lazy(() => import('./components/Viewer3D').then((m) => ({ default: m.Viewer3D })));

type Page = 'studio' | 'evaluation';
type Tab = 'layout' | '3d' | 'assets' | 'trace' | 'data';
type DataView = 'spec' | 'memory' | 'payload';
const MAX_IMAGE_BYTES = 4 * 1024 * 1024;

const TABS: Array<{ id: Tab; label: string; icon: IconName }> = [
  { id: 'layout', label: 'Layout & verification', icon: 'layout' },
  { id: '3d', label: '3D scene', icon: 'cube' },
  { id: 'assets', label: 'Assets', icon: 'box' },
  { id: 'trace', label: 'Trace & memory', icon: 'list' },
  { id: 'data', label: 'Data', icon: 'code' },
];

const PIPELINE: Array<{ icon: IconName; agent: string; title: string; text: string }> = [
  { icon: 'brain', agent: 'Agent 1', title: 'Understand', text: 'LLM turns the description into a validated scene spec: objects, room and relations.' },
  { icon: 'layout', agent: 'Agent 2', title: 'Plan', text: 'Places furniture with persistent spatial memory: candidate poses scored against every rule.' },
  { icon: 'cube', agent: 'Agent 3', title: 'Construct', text: 'Retrieves a 3D asset per object and builds the scene (browser preview or Blender).' },
  { icon: 'shield', agent: 'Agent 4', title: 'Verify', text: 'Checks collisions, bounds, clearance, doors, support and relations, plus a VLM check.' },
];

const LOADING_STEPS = ['Understanding the description', 'Planning with spatial memory', 'Constructing the scene', 'Verifying and refining'];

/** FastAPI returns `detail` as a string, or as a list of validation errors. */
const errorText = (detail: unknown, status: number): string => {
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => (d && typeof d === 'object' && 'msg' in d ? String((d as { msg: unknown }).msg) : String(d)))
      .join('; ');
  }
  return `Server error (${status})`;
};

const roomLabel = (text: string): string => {
  const t = text.toLowerCase();
  if (t.includes('living room')) return 'Living room';
  if (t.includes('office')) return 'Home office';
  if (t.includes('bedroom')) return 'Bedroom';
  return 'Study';
};

export function App() {
  const [page, setPage] = useState<Page>('studio');
  const [prompt, setPrompt] = useState<string>(
    'Create a bedroom with a bed, desk and wardrobe, with the desk near the window and enough space for movement.'
  );
  const [examples, setExamples] = useState<string[]>([]);
  const [roomWidth, setRoomWidth] = useState<number | undefined>(undefined);
  const [roomDepth, setRoomDepth] = useState<number | undefined>(undefined);
  const [injectFault, setInjectFault] = useState<boolean>(false);
  const [maxIterations, setMaxIterations] = useState<number>(3);
  const [loading, setLoading] = useState<boolean>(false);
  const [loadingStep, setLoadingStep] = useState<number>(0);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<GenerationResult | null>(null);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [activeTab, setActiveTab] = useState<Tab>('layout');
  const [dataView, setDataView] = useState<DataView>('spec');
  const [copied, setCopied] = useState<boolean>(false);
  const [semanticCheck, setSemanticCheck] = useState<boolean>(true);
  const [referenceImage, setReferenceImage] = useState<{ name: string; url: string } | null>(null);

  const handleImage = (file: File | undefined) => {
    if (!file) return;
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) {
      setError('Reference image must be PNG, JPEG or WebP');
      return;
    }
    if (file.size > MAX_IMAGE_BYTES) {
      setError('Reference image must be 4 MB or smaller');
      return;
    }
    const reader = new FileReader();
    reader.onload = () => setReferenceImage({ name: file.name, url: String(reader.result) });
    reader.readAsDataURL(file);
  };

  useEffect(() => {
    fetch('/api/health')
      .then((res) => res.json())
      .then((data: HealthInfo) => setHealth(data))
      .catch(() => setHealth({ status: 'offline', version: 'unknown', provider: 'mock' }));

    fetch('/api/examples')
      .then((res) => res.json())
      .then((data: string[]) => setExamples(data))
      .catch(() => {});
  }, []);

  // Animate the loading stepper while a request is in flight.
  useEffect(() => {
    if (!loading) return;
    const timer = window.setInterval(() => setLoadingStep((s) => Math.min(s + 1, LOADING_STEPS.length - 1)), 450);
    return () => window.clearInterval(timer);
  }, [loading]);

  const handleGenerate = async (customPrompt?: string) => {
    const textToRun = (customPrompt || prompt).trim();
    if (!textToRun) return;

    setPage('studio');
    setLoading(true);
    setLoadingStep(0);
    setError(null);

    try {
      const res = await fetch('/api/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prompt: textToRun,
          room_width: roomWidth,
          room_depth: roomDepth,
          max_iterations: maxIterations,
          inject_fault: injectFault,
          semantic_check: semanticCheck,
          reference_image: referenceImage?.url ?? null,
        }),
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({ detail: 'Generation failed' }));
        throw new Error(errorText(errData.detail, res.status));
      }

      const data: GenerationResult = await res.json();
      setResult(data);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Unknown generation error');
    } finally {
      setLoading(false);
    }
  };

  const runExample = (ex: string) => {
    setPrompt(ex);
    void handleGenerate(ex);
  };

  const copyData = (text: string) => {
    void navigator.clipboard?.writeText(text).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1200);
    });
  };

  const placedObjects = result ? Object.values(result.memory.objects) : [];
  const clearances: Record<string, number> = result
    ? Object.fromEntries(result.scene.objects.map((o) => [o.id, o.front_clearance ?? 0]))
    : {};
  const violatingIds = result ? [...new Set(result.final_report.violations.flatMap((v) => v.objects))] : [];
  const online = health?.status === 'ok';
  const metrics = result?.final_report.metrics ?? {};
  const requested = result ? result.spec.objects.reduce((n, o) => n + (o.quantity ?? 1), 0) : 0;
  const dataJson = result
    ? JSON.stringify(dataView === 'spec' ? result.spec : dataView === 'memory' ? result.memory : result.scene, null, 2)
    : '';

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">
            <Icon name="cube" size={20} />
          </div>
          <div>
            <div className="brand-name">SpatialMind</div>
            <div className="brand-tag">Agentic indoor 3D scene generation with spatial memory</div>
          </div>
        </div>

        <nav className="seg nav" aria-label="Pages">
          <button type="button" className={page === 'studio' ? 'active' : ''} onClick={() => setPage('studio')}>
            <Icon name="sparkle" size={16} /> Studio
          </button>
          <button type="button" className={page === 'evaluation' ? 'active' : ''} onClick={() => setPage('evaluation')}>
            <Icon name="chart" size={16} /> Evaluation
          </button>
        </nav>

        <div className="status">
          <span className={`status-dot ${online ? 'ok' : 'bad'}`} title={health?.degraded ?? undefined}>
            {online ? 'API online' : health ? 'API offline' : 'Connecting…'}
          </span>
          {health && online && (
            <>
              <span className="status-item" title="Language model used by Agent 1">
                <Icon name="brain" size={14} /> {health.provider === 'mock' ? 'Offline parser' : health.provider}
                {health.vision ? ' + vision' : ''}
              </span>
              <span className="status-item" title="Indexed furniture meshes">
                <Icon name="box" size={14} /> {health.assets ?? 0} meshes
              </span>
              <span className={`status-item ${health.blender ? '' : 'off'}`} title="Blender construction and rendering">
                <Icon name="film" size={14} /> Blender {health.blender ? 'on' : 'off'}
              </span>
            </>
          )}
          <span className="version">v{health?.version ?? '0.3.0'}</span>
        </div>
      </header>

      {page === 'evaluation' ? (
        <main className="page">
          <EvaluationPanel />
        </main>
      ) : (
        <main className="studio">
          {/* Compose */}
          <aside className="compose">
            <div className="card compose-card">
              <label className="field-label" htmlFor="prompt">
                Describe the room
              </label>
              <textarea
                id="prompt"
                className="prompt"
                rows={5}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) void handleGenerate();
                }}
                placeholder="e.g. A bedroom with a double bed against the north wall, two nightstands beside the bed…"
              />
              <div className="prompt-foot">
                <span>Ctrl + Enter to generate</span>
                <span>{prompt.length}/2000</span>
              </div>

              <label className="switch switch-block">
                <input type="checkbox" checked={injectFault} onChange={(e) => setInjectFault(e.target.checked)} />
                <span className="switch-track" />
                <span>
                  <strong>Demonstrate self-repair</strong>
                  <small>Inject a collision after planning; Agent 4 must catch it and the loop must fix it.</small>
                </span>
              </label>

              <details className="options">
                <summary>
                  <Icon name="sliders" size={16} /> Options
                  <Icon name="chevron" size={14} className="chev" />
                </summary>

                <div className="option">
                  <span className="option-label">Refinement loops</span>
                  <div className="seg seg-sm seg-full">
                    {[0, 1, 3, 5].map((n) => (
                      <button key={n} type="button" className={maxIterations === n ? 'active' : ''} onClick={() => setMaxIterations(n)}>
                        {n === 0 ? 'Off' : n}
                      </button>
                    ))}
                  </div>
                  {maxIterations === 0 && <small className="hint">Single pass: no verify → re-plan loop.</small>}
                </div>

                <div className="option">
                  <span className="option-label">
                    Room size
                    {(roomWidth || roomDepth) && (
                      <button
                        type="button"
                        className="link-btn"
                        onClick={() => {
                          setRoomWidth(undefined);
                          setRoomDepth(undefined);
                        }}
                      >
                        reset to auto
                      </button>
                    )}
                  </span>
                  <div className="range-row">
                    <span>Width</span>
                    <input type="range" min="3" max="7" step="0.5" value={roomWidth ?? 4} onChange={(e) => setRoomWidth(parseFloat(e.target.value))} />
                    <b>{roomWidth ? `${roomWidth.toFixed(1)} m` : 'auto'}</b>
                  </div>
                  <div className="range-row">
                    <span>Depth</span>
                    <input type="range" min="3" max="7" step="0.5" value={roomDepth ?? 4} onChange={(e) => setRoomDepth(parseFloat(e.target.value))} />
                    <b>{roomDepth ? `${roomDepth.toFixed(1)} m` : 'auto'}</b>
                  </div>
                </div>

                <label className="switch switch-block">
                  <input type="checkbox" checked={semanticCheck} onChange={(e) => setSemanticCheck(e.target.checked)} />
                  <span className="switch-track" />
                  <span>
                    <strong>Semantic check</strong>
                    <small>Render the final plan and ask the vision model whether each relation holds.</small>
                  </span>
                </label>

                <div className="option">
                  <span className="option-label">Reference photo</span>
                  {referenceImage ? (
                    <div className="image-chip">
                      <img src={referenceImage.url} alt="Reference" />
                      <span title={referenceImage.name}>{referenceImage.name}</span>
                      <button type="button" className="link-btn" onClick={() => setReferenceImage(null)}>
                        remove
                      </button>
                    </div>
                  ) : (
                    <label className="upload">
                      <input
                        type="file"
                        accept="image/png,image/jpeg,image/webp"
                        onChange={(e) => {
                          handleImage(e.target.files?.[0]);
                          e.target.value = '';
                        }}
                      />
                      <Icon name="upload" size={16} /> Add a photo (optional)
                    </label>
                  )}
                  <small className="hint">
                    Style and furniture cues only{online && !health?.vision ? ' · ignored by the offline parser' : ''}.
                  </small>
                </div>
              </details>

              <button type="button" className="btn btn-primary btn-block btn-lg" disabled={loading || !prompt.trim()} onClick={() => void handleGenerate()}>
                {loading ? (
                  <>
                    <span className="spinner" /> Generating…
                  </>
                ) : (
                  <>
                    <Icon name="sparkle" size={18} /> Generate scene
                  </>
                )}
              </button>
              {error && (
                <div className="callout bad">
                  <Icon name="alert" size={18} /> <span>{error}</span>
                </div>
              )}
            </div>

            {examples.length > 0 && (
              <div className="card examples-card">
                <div className="field-label">Examples</div>
                <ul className="examples">
                  {examples.map((ex, i) => (
                    <li key={`ex-${i}`}>
                      <button type="button" className="example" disabled={loading} onClick={() => runExample(ex)} title={ex}>
                        <span className="example-tag">{roomLabel(ex)}</span>
                        <span className="example-text">{ex}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </aside>

          {/* Results */}
          <section className="results">
            {loading && (
              <div className="card loading-card">
                <ol className="loading-steps">
                  {LOADING_STEPS.map((s, i) => (
                    <li key={s} className={i < loadingStep ? 'done' : i === loadingStep ? 'active' : ''}>
                      <span className="loading-dot">{i < loadingStep ? <Icon name="check" size={12} /> : null}</span>
                      {s}
                    </li>
                  ))}
                </ol>
              </div>
            )}

            {!result && !loading && (
              <div className="hero">
                <span className="eyebrow">Final year project · closed-loop agentic pipeline</span>
                <h1>
                  From a sentence to a <em>verified</em> 3D room.
                </h1>
                <p className="hero-sub">
                  Four agents under a deterministic controller turn a plain-English description into a furnished room that
                  is checked for collisions, clearances and every requested relation — and repaired automatically when it
                  is not.
                </p>
                <ol className="hero-pipeline">
                  {PIPELINE.map((p) => (
                    <li key={p.title} className="hero-step">
                      <span className="hero-icon">
                        <Icon name={p.icon} size={22} />
                      </span>
                      <span className="step-agent">{p.agent}</span>
                      <strong>{p.title}</strong>
                      <p>{p.text}</p>
                    </li>
                  ))}
                </ol>
                <div className="hero-loop">
                  <Icon name="loop" size={18} /> Violations are written to spatial memory and Agent 2 re-plans until the
                  scene verifies.
                </div>
                <div className="hero-actions">
                  <button type="button" className="btn btn-primary btn-lg" onClick={() => void handleGenerate()}>
                    <Icon name="play" size={16} /> Run the example
                  </button>
                  <button type="button" className="btn btn-ghost btn-lg" onClick={() => setPage('evaluation')}>
                    <Icon name="chart" size={16} /> See the evaluation
                  </button>
                </div>
              </div>
            )}

            {result && !loading && (
              <>
                <div className="card summary">
                  <div className="summary-top">
                    <div className="summary-prompt">
                      <div className="chip-row">
                        <span className="chip muted">{prettyCategory(result.spec.room_type)}</span>
                        {result.spec.style && <span className="chip muted">{prettyCategory(result.spec.style)}</span>}
                        {result.fault_injected && <span className="chip warn">fault injected</span>}
                        {result.refined && <span className="chip info">self-repaired</span>}
                        {result.reference_image !== 'none' && <span className="chip muted">photo {result.reference_image}</span>}
                      </div>
                      <q>{result.prompt}</q>
                    </div>
                    <div className={`verdict ${result.passed ? 'ok' : 'bad'}`}>
                      <Icon name={result.passed ? 'check' : 'alert'} size={26} />
                      <div>
                        <strong>{result.passed ? 'Verified' : 'Needs attention'}</strong>
                        <span>score {Math.round(result.final_report.score * 100)}%</span>
                      </div>
                    </div>
                  </div>
                  <div className="kpis kpis-inline">
                    <div className="kpi">
                      <span className="kpi-label">Objects placed</span>
                      <span className="kpi-value">
                        {placedObjects.length}
                        <small>/{requested}</small>
                      </span>
                    </div>
                    <div className="kpi">
                      <span className="kpi-label">Requirements met</span>
                      <span className="kpi-value">
                        {metrics.constraints_satisfied ?? 0}
                        <small>/{metrics.constraints_total ?? 0}</small>
                      </span>
                    </div>
                    <div className="kpi">
                      <span className="kpi-label">Violations</span>
                      <span className={`kpi-value ${result.final_report.violations.length ? 'bad' : 'ok'}`}>
                        {result.final_report.violations.length}
                        {result.refined && <small> (was {result.initial_report.violations.length})</small>}
                      </span>
                    </div>
                    <div className="kpi">
                      <span className="kpi-label">Refinements</span>
                      <span className="kpi-value">{result.iterations}</span>
                    </div>
                    <div className="kpi">
                      <span className="kpi-label">Time</span>
                      <span className="kpi-value">
                        {result.total_ms < 1000 ? result.total_ms.toFixed(0) : (result.total_ms / 1000).toFixed(1)}
                        <small>{result.total_ms < 1000 ? ' ms' : ' s'}</small>
                      </span>
                    </div>
                  </div>
                  <PipelineStepper result={result} />
                </div>

                <div className="tabs" role="tablist">
                  {TABS.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      role="tab"
                      aria-selected={activeTab === t.id}
                      className={`tab ${activeTab === t.id ? 'active' : ''}`}
                      onClick={() => setActiveTab(t.id)}
                    >
                      <Icon name={t.icon} size={16} /> {t.label}
                    </button>
                  ))}
                </div>

                {activeTab === 'layout' && (
                  <div className="layout-grid">
                    <SceneViewer
                      room={result.memory.room}
                      objects={placedObjects}
                      violations={result.final_report.violations}
                      clearances={clearances}
                    />
                    <VerificationPanel
                      initialReport={result.initial_report}
                      finalReport={result.final_report}
                      refined={result.refined}
                      iterations={result.iterations}
                      semantic={result.semantic}
                    />
                  </div>
                )}

                {activeTab === '3d' && (
                  <Suspense fallback={<div className="card loading-inline">Loading the 3D viewer…</div>}>
                    <Viewer3D scene={result.scene} violatingIds={violatingIds} render={result.render} />
                  </Suspense>
                )}

                {activeTab === 'assets' && <AssetsPanel scene={result.scene} />}

                {activeTab === 'trace' && <TraceTimeline result={result} />}

                {activeTab === 'data' && (
                  <div className="card">
                    <div className="card-head">
                      <div>
                        <h3 className="card-title">Contracts between agents</h3>
                        <p className="card-sub">
                          {dataView === 'spec' && 'Scene specification from Agent 1 (pydantic-validated).'}
                          {dataView === 'memory' && 'Persistent spatial memory of Agent 2: room, rules, placed objects, event log.'}
                          {dataView === 'payload' && `Construction payload (${result.scene.format}) consumed by the Blender script.`}
                        </p>
                      </div>
                      <div className="chip-row">
                        <div className="seg seg-sm">
                          {(['spec', 'memory', 'payload'] as const).map((v) => (
                            <button key={v} type="button" className={dataView === v ? 'active' : ''} onClick={() => setDataView(v)}>
                              {v === 'spec' ? 'Scene spec' : v === 'memory' ? 'Spatial memory' : 'Scene payload'}
                            </button>
                          ))}
                        </div>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => copyData(dataJson)}>
                          <Icon name={copied ? 'check' : 'copy'} size={14} /> {copied ? 'Copied' : 'Copy'}
                        </button>
                      </div>
                    </div>
                    <pre className="code">{dataJson}</pre>
                  </div>
                )}
              </>
            )}
          </section>
        </main>
      )}
    </div>
  );
}

export default App;
