import React from 'react';
import { prettyCategory, styleFor } from '../colors';
import type { ScenePayload } from '../types';
import { Icon } from './Icon';

const SOURCE_LABEL: Record<string, { label: string; tone: string; note: string }> = {
  '3d-future': { label: '3D-FUTURE', tone: 'ok', note: 'real furniture model from the 3D-FUTURE dataset' },
  sample: { label: 'Demo pack', tone: 'info', note: 'built-in textured demo mesh (3D-FUTURE layout)' },
  procedural: { label: 'Procedural', tone: 'muted', note: 'box primitive: no mesh of this category indexed' },
};

const sourceInfo = (source: string) => SOURCE_LABEL[source] ?? { label: source, tone: 'muted', note: source };

const assetUrl = (kind: 'thumbnail' | 'model' | 'texture', assetId: string) => `/api/asset-files/${kind}/${assetId}`;

export const AssetsPanel: React.FC<{ scene: ScenePayload }> = ({ scene }) => {
  const counts = scene.objects.reduce<Record<string, number>>((acc, o) => {
    acc[o.asset_source] = (acc[o.asset_source] ?? 0) + 1;
    return acc;
  }, {});

  return (
    <div className="card">
      <div className="card-head">
        <div>
          <h3 className="card-title">Retrieved assets</h3>
          <p className="card-sub">
            Agent 3 matches every planned object to a mesh by category, style{scene.style ? ` (“${scene.style}”)` : ''} and
            size, then scales it to the exact planned dimensions.
          </p>
        </div>
        <div className="chip-row">
          {Object.entries(counts).map(([source, n]) => (
            <span key={source} className={`chip ${sourceInfo(source).tone}`}>
              {n} × {sourceInfo(source).label}
            </span>
          ))}
        </div>
      </div>

      <div className="asset-grid">
        {scene.objects.map((o) => {
          const info = sourceInfo(o.asset_source);
          const hasThumb = Boolean(o.thumbnail_path) && o.asset_source !== 'procedural';
          const [w, d, h] = o.dimensions;
          return (
            <article key={o.id} className="asset-card">
              <div className="asset-thumb" style={{ background: hasThumb ? '#f6f7f9' : styleFor(o.category).fill }}>
                {hasThumb ? (
                  <img src={assetUrl('thumbnail', o.asset)} alt={`${o.category} asset preview`} loading="lazy" />
                ) : (
                  <Icon name="box" size={40} className="asset-placeholder" />
                )}
                <span className={`chip ${info.tone} asset-source`} title={info.note}>
                  {info.label}
                </span>
              </div>
              <div className="asset-body">
                <div className="asset-title">
                  <span className="legend-swatch" style={{ background: styleFor(o.category).fill, borderColor: styleFor(o.category).stroke }} />
                  <strong>{o.id}</strong>
                  <span className="muted">{prettyCategory(o.category)}</span>
                </div>
                <code className="asset-id">{o.asset}</code>
                <dl className="asset-facts">
                  <div>
                    <dt>Size</dt>
                    <dd>
                      {w.toFixed(2)} × {d.toFixed(2)} × {h.toFixed(2)} m
                    </dd>
                  </div>
                  <div>
                    <dt>Scale</dt>
                    <dd>{o.scale.map((s) => s.toFixed(2)).join(' · ')}</dd>
                  </div>
                  <div>
                    <dt>Placed</dt>
                    <dd>
                      {o.supported_by ? `on ${o.supported_by}` : `(${o.location[0].toFixed(2)}, ${o.location[1].toFixed(2)})`} · {o.rotation_z_deg}°
                    </dd>
                  </div>
                </dl>
              </div>
            </article>
          );
        })}
      </div>
      <p className="note">
        Real 3D-FUTURE models are used automatically once the dataset is indexed (see <code>docs/ASSETS.md</code>); they
        always rank above the demo pack, which ranks above procedural boxes.
      </p>
    </div>
  );
};
