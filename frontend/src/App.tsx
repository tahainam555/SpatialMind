import { lazy, Suspense, useEffect, useState } from 'react';
import './App.css';
import './SpatialIdentity.css';
import './Canvas.css';
import './Studio.css';
import './SampleScene.css';
import { SpatialLab } from './components/SpatialLab';
import { GuidedTour } from './components/GuidedTour';
import { AssetsPanel } from './components/AssetsPanel';
import { EvaluationPanel } from './components/EvaluationPanel';
import { SceneViewer } from './components/SceneViewer';
import { PipelineStepper, TraceTimeline } from './components/TraceTimeline';
import { VerificationPanel } from './components/VerificationPanel';
import type { GenerationResult, HealthInfo } from './types';

// three.js is large: load the 3D viewer only when its tab is opened.
const Viewer3D = lazy(() => import('./components/Viewer3D').then((m) => ({ default: m.Viewer3D })));
const SampleRoom = lazy(() => import('./components/sample/isometric-view').then((m) => ({ default: m.IsometricView })));

type Tab = 'visual' | '3d' | 'assets' | 'spec' | 'memory' | 'payload' | 'eval';
const MAX_IMAGE_BYTES = 4 * 1024 * 1024;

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

export function App() {
  const [page, setPage] = useState<'cover' | 'studio'>('cover');
  const [pageTransition, setPageTransition] = useState<'cover-out' | 'studio-out' | null>(null);
  const [coverSelected, setCoverSelected] = useState<string | null>('bed');
  const [theme, setTheme] = useState(() => localStorage.getItem('sm-theme') || 'light');
  const [layout, setLayout] = useState(() => localStorage.getItem('sm-canvas-layout') || 'orbit');
  const [typeface, setTypeface] = useState(() => localStorage.getItem('sm-type') || 'modern');
  const [backdrop, setBackdrop] = useState(() => localStorage.getItem('sm-backdrop') || 'dots');
  const [density, setDensity] = useState(() => localStorage.getItem('sm-density') || 'standard');
  const [materials, setMaterials] = useState(() => localStorage.getItem('sm-materials') || 'natural');
  const [tour, setTour] = useState(-1);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    Object.entries({
      'sm-theme': theme, 'sm-canvas-layout': layout, 'sm-type': typeface,
      'sm-backdrop': backdrop, 'sm-density': density, 'sm-materials': materials,
    }).forEach(([key, value]) => localStorage.setItem(key, value));
  }, [theme, layout, typeface, backdrop, density, materials]);

  const resetStyle = () => {
    setTheme('light');
    setLayout('orbit');
    setTypeface('modern');
    setBackdrop('dots');
    setDensity('standard');
    setMaterials('natural');
  };
  const [settings,setSettings]=useState(false);
  const [appearance,setAppearance]=useState(false);
  const [playground,setPlayground]=useState(false);
  const [prompt, setPrompt] = useState<string>(
    'Create a bedroom with a bed, desk and wardrobe, with the desk near the window and enough space for movement.'
  );
  const [examples, setExamples] = useState<string[]>([]);
  const [roomWidth, setRoomWidth] = useState<number | undefined>(undefined);
  const [roomDepth, setRoomDepth] = useState<number | undefined>(undefined);
  const [injectFault, setInjectFault] = useState<boolean>(false);
  const [maxIterations, setMaxIterations] = useState<number>(3);
  const [copiedTab, setCopiedTab] = useState<Tab | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<GenerationResult | null>(null);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [activeTab, setActiveTab] = useState<Tab>('visual');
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

  // Load initial health info and examples from API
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

  const handleGenerate = async (customPrompt?: string) => {
    const textToRun = (customPrompt || prompt).trim();
    if (!textToRun || loading) return;

    setLoading(true);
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
      setCopiedTab(null);
      setActiveTab('3d'); setPlayground(false); setSettings(false);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Unknown generation error');
    } finally {
      setLoading(false);
    }
  };

  // Convert memory objects dictionary to list for the visualizer
  const placedObjects = result ? Object.values(result.memory.objects) : [];
  const clearances: Record<string, number> = result
    ? Object.fromEntries(result.scene.objects.map((o) => [o.id, o.front_clearance ?? 0]))
    : {};
  const violatingIds = result ? [...new Set(result.final_report.violations.flatMap((v) => v.objects))] : [];

  const tabs: Array<{ id: Tab; label: string; needsResult: boolean }> = [
    { id: 'visual', label: 'Plan & verification', needsResult: true },
    { id: '3d', label: '3D scene', needsResult: true },
    { id: 'assets', label: 'Retrieved assets', needsResult: true },
    { id: 'spec', label: 'Scene spec', needsResult: true },
    { id: 'memory', label: 'Spatial memory', needsResult: true },
    { id: 'payload', label: 'Payload', needsResult: true },
    { id: 'eval', label: 'Evaluation', needsResult: false },
  ];

  const enterStudio = (afterEnter?: () => void) => {
    if (page !== 'cover' || pageTransition) return;
    setPageTransition('cover-out');
    const duration = window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 260;
    window.setTimeout(() => {
      setPage('studio');
      setPageTransition(null);
      afterEnter?.();
    }, duration);
  };

  const returnToCover = () => {
    if (page !== 'studio' || pageTransition) return;
    setPageTransition('studio-out');
    setTour(-1);
    const duration = window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 260;
    setTimeout(() => {
      setPage('cover');
      setPageTransition(null);
    }, duration);
  };

  const activateGuide = () => {
    setPlayground(true);
    setSettings(false);
    setAppearance(false);
    setTour(0);
  };

  const startGuide = () => {
    if (page === 'cover') enterStudio(activateGuide);
    else activateGuide();
  };

  const styleFields = [
    { label: 'Theme', value: theme, change: setTheme, options: [['light', 'Jade'], ['dark', 'Night'], ['paper', 'Parchment'], ['slate', 'Slate'], ['contrast', 'High contrast']] },
    { label: 'Layout', value: layout, change: setLayout, options: [['orbit', 'Orbital'], ['blueprint', 'Blueprint sidebar'], ['focus', 'Immersive dock'], ['right', 'Right sidebar']] },
    { label: 'Typography', value: typeface, change: setTypeface, options: [['modern', 'Modern sans'], ['editorial', 'Editorial serif'], ['technical', 'Technical mono'], ['humanist', 'Humanist sans']] },
    { label: 'Canvas pattern', value: backdrop, change: setBackdrop, options: [['dots', 'Dots'], ['grid', 'Grid'], ['plain', 'Plain']] },
    { label: 'Spacing', value: density, change: setDensity, options: [['standard', 'Standard'], ['compact', 'Compact']] },
    { label: 'Playground materials', value: materials, change: setMaterials, options: [['natural', 'Jade & oak'], ['clay', 'Clay & sand'], ['cool', 'Indigo & ice']] },
  ];

  const brandMark = <svg viewBox="0 0 40 40" aria-hidden="true"><path d="M20 3 36 12 36 28 20 37 4 28 4 12Z M4 12 20 21 36 12 M20 21V37 M12 16 28 7" fill="none" stroke="currentColor" strokeWidth="2"/></svg>;
  const dataSection = result && {
    spec: { title: 'Structured scene specification', value: result.spec },
    memory: { title: 'Persistent spatial memory', value: result.memory },
    payload: { title: `Construction payload · ${result.scene.format}`, value: result.scene },
  };
  const data = dataSection && (activeTab === 'spec' || activeTab === 'memory' || activeTab === 'payload')
    ? dataSection[activeTab] : null;
  const dataJson = data && { title: data.title, text: JSON.stringify(data.value, null, 2) };
  const showLab = playground || (!result && activeTab !== 'eval');

  return (
    <div className={`app-container layout-${layout} type-${typeface}`}
      data-page={page} data-transition={pageTransition ?? undefined}
      data-backdrop={backdrop} data-density={density} data-materials={materials}>
      <header className="navbar">
        <button className="nav-brand" aria-label="SpatialMind cover" onClick={returnToCover} disabled={!!pageTransition}>
          <span className="brand-logo">{brandMark}</span>
          <span className="brand-title">SpatialMind</span>
        </button>
        {page === 'studio' && <div className="nav-badges">
          <span className={`badge ${health?.status === 'ok' ? 'badge-online' : 'badge-offline'}`}>
            ● {health?.status === 'ok' ? 'API online' : health ? 'API offline' : 'Connecting'}
          </span>
          {health?.status === 'ok' && <>
            <span className="badge badge-provider" title={health.degraded ?? undefined}>
              {health.provider.toUpperCase()}{health.vision ? ' + vision' : ''}
            </span>
            {health.assets !== undefined && <span className="badge badge-muted">{health.assets} assets</span>}
            <span className={`badge ${health.blender ? 'badge-online' : 'badge-muted'}`}>
              Blender {health.blender ? 'on' : 'off'}
            </span>
          </>}
        </div>}
        {page === 'cover' && <button className="cover-link" onClick={() => enterStudio()} disabled={!!pageTransition}>Open studio</button>}
      </header>

      {page === 'cover' && <main className="cover-page" data-exiting={pageTransition === 'cover-out' ? 'true' : undefined}>
        <div className="cover-copy">
          <p className="eyebrow"><span className="cover-live-dot" /> INDOOR 3D SCENE GENERATION</p>
          <h1>Space,<br /><em>understood.</em></h1>
          <p>Describe a room in your own words. SpatialMind turns it into a 3D scene, checks for collisions, and remembers rejected placements as it refines the layout.</p>
          <div className="cover-highlights">
            <div><span className="cover-highlight-icon">01</span><span><strong>Spatial memory</strong><small>Learn from rejected placements</small></span></div>
            <div><span className="cover-highlight-icon">02</span><span><strong>Verified layouts</strong><small>Check clearances and collisions</small></span></div>
            <div><span className="cover-highlight-icon">03</span><span><strong>Agentic workflow</strong><small>Plan, build, verify, refine</small></span></div>
          </div>
          <div className="cover-actions">
            <button className="primary-cta" onClick={() => enterStudio()} disabled={!!pageTransition}>Enter studio <span aria-hidden="true">→</span></button>
            <button className="cover-link" onClick={startGuide} disabled={!!pageTransition}>Start guided demo</button>
          </div>
        </div>
        <figure className="cover-preview">
          <div className="cover-preview-head">
            <span><span className="cover-preview-mark">◇</span> LIVE ROOM STUDY</span>
            <span className="cover-room-size">4 × 4 m</span>
          </div>
          <div className="cover-room-shell studio-shell">
            <div className="studio-stage cover-room-stage" data-mode="sample">
              <div className="studio-room sample-components">
                <Suspense fallback={<div className="cover-room-loading">Preparing the room study…</div>}>
                  <SampleRoom failed={false} relations={false} selected={coverSelected} onSelect={setCoverSelected} materials={materials} />
                </Suspense>
              </div>
            </div>
          </div>
          <figcaption><span><span className="cover-check">✓</span> Bed, desk and wardrobe</span><span>Explore the room</span></figcaption>
        </figure>
        <div className="cover-workflow">
          <div className="cover-workflow-intro"><span className="eyebrow">FROM WORDS TO A ROOM</span><span>One connected spatial reasoning loop</span></div>
          <div className="cover-workflow-steps" aria-label="SpatialMind workflow">
            <div><span>01</span>Understand</div><i>→</i><div><span>02</span>Plan</div><i>→</i><div><span>03</span>Build</div><i>→</i><div><span>04</span>Verify</div><i>→</i><div><span>05</span>Refine</div>
          </div>
        </div>
      </main>}

      <main className="canvas-workspace" hidden={page !== 'studio'} onKeyDown={event => {
        if (event.key === 'Escape') { setSettings(false); setAppearance(false); }
      }} data-exiting={pageTransition === 'studio-out' ? 'true' : undefined}>
        <div className="canvas-title" key={`title-${showLab ? 'playground' : activeTab}`}>
          <h2>{showLab ? 'Spatial playground' : tabs.find(tab => tab.id === activeTab)?.label}</h2>
          <p>{showLab ? 'Move the desk, test for overlaps, and repair its position.' : activeTab !== 'eval' && result ? `${placedObjects.length} objects · ${result.final_report.violations.length} violations${result.reference_image !== 'none' ? ` · reference photo ${result.reference_image}` : ''}` : 'Compare pipeline configurations.'}</p>
        </div>
        <nav className="canvas-tools" id="result-tabs" aria-label="Studio views">
          <button className={showLab ? 'selected' : ''} onClick={() => { setPlayground(true); setActiveTab('3d'); }} aria-current={showLab ? 'page' : undefined} aria-label="Playground">◇ <span>Playground</span></button>
          {tabs.map(t => <button key={t.id} disabled={t.needsResult && !result}
            className={!showLab && activeTab === t.id ? 'selected' : ''}
            aria-current={!showLab && activeTab === t.id ? 'page' : undefined}
            onClick={() => { setPlayground(false); setActiveTab(t.id); setCopiedTab(null); }} title={t.label} aria-label={t.label}>
            {({visual:'▱','3d':'⬡',assets:'▦',spec:'≡',memory:'◉',payload:'⌘',eval:'▥'})[t.id]} <span>{t.label}</span>
          </button>)}
        </nav>
        <div className="canvas-appearance" id="appearance-controls">
          <button onClick={() => { setAppearance(!appearance); setSettings(false); }} aria-expanded={appearance}>◈ Style</button>
          <button onClick={startGuide}>? Guide</button>
          {appearance && <div className="style-popover">
            {styleFields.map(field => <label key={field.label}>{field.label}
              <select aria-label={field.label} value={field.value} onChange={event => field.change(event.target.value)}>
                {field.options.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>)}
            <button className="style-reset" onClick={resetStyle}>Reset style</button>
          </div>}
        </div>
        <section className="canvas-composer" id="prompt-panel">
          <div className="composer-label"><span className="eyebrow">IMAGINE A SPACE</span><button onClick={()=>{setSettings(!settings);setAppearance(false);}} aria-expanded={settings}>⚙ Scene settings</button></div>
          <div className="composer-input"><label className="composer-attach" title="Attach a reference photo (PNG, JPEG or WebP, max 4 MB)" aria-label="Attach reference photo"><input type="file" accept="image/png,image/jpeg,image/webp" onChange={e=>{handleImage(e.target.files?.[0]);e.target.value='';}}/>{referenceImage?<img src={referenceImage.url} alt=""/>:'📎'}</label><textarea className="prompt-textarea" aria-label="Room description" rows={2} value={prompt} onChange={e=>setPrompt(e.target.value)} placeholder="Describe your space…"/><button id="generate-control" className="primary-cta" disabled={loading||!prompt.trim()} onClick={()=>handleGenerate()}>{loading?'Reasoning…':'Generate'}</button></div>
          
          {referenceImage&&<div className="composer-ref"><span>Reference photo: <strong title={referenceImage.name}>{referenceImage.name}</strong>{health?.status==='ok'&&!health.vision?' · ignored by the offline mock LLM':' · used for room type, furniture and style cues'}</span><button type="button" className="reset-btn" onClick={()=>setReferenceImage(null)}>Remove</button></div>}
          {error&&<div className="error-banner" role="alert">{error}</div>}
          <div className="settings-popover" hidden={!settings}>
            {/* Quick Example Presets */}
            {examples.length > 0 && (
              <div className="examples-wrapper">
                <span className="examples-label">Proposal Presets:</span>
                <div className="example-chips">
                  {examples.map((ex, i) => (
                    <button
                      key={`ex-${i}`}
                      type="button"
                      className="chip-btn"
                      onClick={() => {
                        setPrompt(ex);
                        handleGenerate(ex);
                      }}
                    >
                      Preset {i + 1}: {ex.slice(0, 32)}...
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* Optional reference image (semantic / style cues only) */}
            <div className="image-upload">
              {referenceImage ? (
                <div className="image-chip">
                  <img src={referenceImage.url} alt="Reference" />
                  <span title={referenceImage.name}>{referenceImage.name}</span>
                  <button type="button" className="reset-btn" onClick={() => setReferenceImage(null)}>
                    Remove
                  </button>
                </div>
              ) : (
                <label className="upload-label">
                  <input
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    onChange={(e) => {
                      handleImage(e.target.files?.[0]);
                      e.target.value = '';
                    }}
                  />
                  📎 Add a reference photo (optional)
                </label>
              )}
              <span className="upload-note">
                Used only for room type, furniture and style cues
                {health?.status === 'ok' && !health.vision ? ' · ignored by the offline mock LLM' : ''}
              </span>
            </div>

            {/* Room Dimension Overrides */}
            <div className="dimension-controls">
              <div className="dim-row">
                <label className="dim-label">
                  Room Width: <strong>{roomWidth ? `${roomWidth.toFixed(1)}m` : 'Default'}</strong>
                </label>
                <input
                  type="range"
                  min="3.0"
                  max="7.0"
                  step="0.5"
                  value={roomWidth || 4.0}
                  onChange={(e) => setRoomWidth(parseFloat(e.target.value))}
                />
              </div>

              <div className="dim-row">
                <label className="dim-label">
                  Room Depth: <strong>{roomDepth ? `${roomDepth.toFixed(1)}m` : 'Default'}</strong>
                </label>
                <input
                  type="range"
                  min="3.0"
                  max="7.0"
                  step="0.5"
                  value={roomDepth || 4.0}
                  onChange={(e) => setRoomDepth(parseFloat(e.target.value))}
                />
              </div>

              {(roomWidth || roomDepth) && (
                <button
                  type="button"
                  className="reset-btn"
                  onClick={() => {
                    setRoomWidth(undefined);
                    setRoomDepth(undefined);
                  }}
                >
                  Reset to Auto Room Dimensions
                </button>
              )}
            </div>

            {/* Refinement & Evaluation Controls */}
            <div className="eval-options">
              <label className="checkbox-label fault-highlight" id="fault-control">
                <input
                  type="checkbox"
                  checked={injectFault}
                  onChange={(e) => setInjectFault(e.target.checked)}
                />
                <span>
                  <strong>Inject Fault (Evaluation Mode):</strong> Deliberately creates a collision to demonstrate Agent 4 verification and automatic repair.
                </span>
              </label>

              <label className="checkbox-label">
                <input
                  type="checkbox"
                  checked={semanticCheck}
                  onChange={(e) => setSemanticCheck(e.target.checked)}
                />
                <span>
                  <strong>Semantic check (VLM):</strong> Render the final plan and ask the vision model whether each requested relation holds.
                </span>
              </label>

              <div className="iter-row">
                <label className="dim-label">Max Refinement Loops:</label>
                <select
                  value={maxIterations}
                  onChange={(e) => setMaxIterations(parseInt(e.target.value, 10))}
                  className="select-dropdown"
                >
                  <option value={0}>0 (Single pass baseline — no loop)</option>
                  <option value={1}>1 loop</option>
                  <option value={2}>2 loops</option>
                  <option value={3}>3 loops (Standard)</option>
                  <option value={5}>5 loops</option>
                </select>
              </div>
            </div>

          </div>
        </section>
        <section key={`scene-${showLab ? 'playground' : activeTab}`} className={`canvas-scene${showLab ? ' is-lab' : ''}`} aria-label="Studio content">
          <div className="results-flow">
            {!playground && activeTab === 'eval' && <EvaluationPanel />}

            {showLab && <SpatialLab />}
            {!playground && result && activeTab === 'visual' && (
              <div className="visual-tab-grid">
                <SceneViewer
                  room={result.spec.room || result.memory.room}
                  objects={placedObjects}
                  violations={result.final_report.violations}
                  clearances={clearances}
                />

                <div className="metrics-and-trace-col">
                  <VerificationPanel
                    initialReport={result.initial_report}
                    finalReport={result.final_report}
                    refined={result.refined}
                    iterations={result.iterations}
                    semantic={result.semantic}
                  />


                </div>
              </div>
            )}

            {!playground && result && activeTab === '3d' && (
              <Suspense fallback={<div className="json-card">Loading 3D viewer...</div>}>
                <Viewer3D scene={result.scene} violatingIds={violatingIds} render={result.render} />
              </Suspense>
            )}

            {!playground && result && activeTab === 'assets' && <AssetsPanel scene={result.scene} />}

            {!playground && result && activeTab === 'memory' && (
              <div className="memory-view">
                <div className="card"><PipelineStepper result={result} /></div>
                <TraceTimeline result={result} />
              </div>
            )}

            {!playground && result && dataJson && (
              <div className="json-card">
                <div className="json-header">
                  <h4>{dataJson.title}</h4>
                  <button className="btn btn-ghost btn-sm" onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(dataJson.text);
                      setCopiedTab(activeTab);
                    } catch {
                      setError('Clipboard access failed. You can select and copy the JSON directly.');
                    }
                  }}>{copiedTab === activeTab ? 'Copied' : 'Copy JSON'}</button>
                </div>
                <pre className="json-block">{dataJson.text}</pre>
              </div>
            )}

          </div>
        </section>
      </main>

      <GuidedTour step={tour} onStep={n=>{if(n===0){setPlayground(true);} if(n===2)setSettings(true);else setSettings(false); setAppearance(n===5);setTour(n);}} onClose={()=>{setTour(-1);setSettings(false);setAppearance(false);}} />
    </div>
  );
}

export default App;
