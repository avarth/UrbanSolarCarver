// The window "View features": one place, floating over the app, where the project's view features are made, whichever Views criterion
// keeps them in view. Left: the list, and the panel of the active feature. Right: the 3D view of the band (ViewFeaturesViewport) and the
// form that fills squares by numbers. The features are the hook's (ProjectWorkspace holds it once).
import { useEffect, useMemo, useRef } from "react";
import { FloatingWindow } from "../common/FloatingWindow";
import { messages } from "../messages";
import type { Hemisphere } from "../viewer/sky_dome";
import { withoutSquares, withSquares } from "../viewer/view_squares";
import { ByNumbers } from "./ByNumbers";
import { FeatureList } from "./FeatureList";
import { FeaturePanel } from "./FeaturePanel";
import { newFeature } from "./new_feature";
import type { ViewFeaturesHook } from "./use_view_features";
import { ViewFeaturesViewport, type ViewportGeometry } from "./ViewFeaturesViewport";
import "./view_features.css";

const STORAGE_KEY = "usc.viewFeaturesWindow";
// The first size, when none is remembered: most of the app's window, so the 3D view has room
const INITIAL_SHARE = { width: 0.7, height: 0.75 };
const initialSize = () => ({ width: Math.round(window.innerWidth * INITIAL_SHARE.width), height: Math.round(window.innerHeight * INITIAL_SHARE.height) });

interface ViewFeaturesWindowProps {
  features: ViewFeaturesHook;
  /** The active feature's id; null for none. */
  activeId: number | null;
  onActivate: (id: number | null) => void;
  /** The project's criteria, to name those that keep a feature in view. */
  criteria: readonly { id: string; name: string; view_feature_ids?: number[] }[];
  /** What the 3D view draws: the workspace's geometry, North (degrees) and the scene's hemisphere. */
  geometry: ViewportGeometry;
  north: number;
  hemisphere: Hemisphere | null;
  onClose: () => void;
}

export function ViewFeaturesWindow({ features, activeId, onActivate, criteria, geometry, north, hemisphere, onClose }: ViewFeaturesWindowProps) {
  const body = useRef<HTMLDivElement>(null);
  // Where the focus goes once a delete has taken its row: the feature that follows, or the button that adds one.
  const focusAfterDelete = useRef<number | "add" | null>(null);
  useEffect(() => {
    if (focusAfterDelete.current === null) return;
    const target = focusAfterDelete.current === "add" ? "[data-add-feature]" : `[data-feature-id="${focusAfterDelete.current}"]`;
    body.current?.querySelector<HTMLElement>(target)?.focus();
    focusAfterDelete.current = null;
  }, [features.features]);

  const list = features.features;
  const active = list.find((feature) => feature.id === activeId) ?? null;
  const bandFeatures = useMemo(() => list.map(({ id, name, colour, squares = [] }) => ({ id, name, colour, squares })), [list]);
  const replace = (next: typeof list) => features.change({ features: next });

  const add = () => {
    const added = newFeature(list, features.nextId);
    replace([...list, added]);
    onActivate(added.id);
  };
  const remove = (id: number) => {
    const at = list.findIndex((feature) => feature.id === id);
    const following = list[at + 1] ?? list[at - 1] ?? null;
    replace(list.filter((feature) => feature.id !== id));
    onActivate(following?.id ?? null);
    focusAfterDelete.current = following?.id ?? "add";
  };

  return (
    <FloatingWindow title={messages.viewFeaturesTitle} onClose={onClose} storageKey={STORAGE_KEY} initial={initialSize()}>
      <div ref={body} className="view-features">
        <div className="view-features-side">
          <FeatureList features={list} activeId={active?.id ?? null} onSelect={onActivate} onAdd={add} disabled={!features.loaded} />
          {features.problem !== null && <p className="setting-error" role="alert">{features.problem}</p>}
          {!features.loaded && features.problem !== null && (
            <button type="button" className="secondary-button" onClick={features.reload}>{messages.viewFeaturesTryAgain}</button>
          )}
          {active !== null && (
            <FeaturePanel key={active.id} feature={active} otherNames={list.filter((feature) => feature.id !== active.id).map((feature) => feature.name)}
                          usedBy={criteria.filter((criterion) => (criterion.view_feature_ids ?? []).includes(active.id)).map((criterion) => criterion.name)}
                          onChange={(changed) => replace(list.map((feature) => (feature.id === changed.id ? changed : feature)))}
                          onDelete={() => remove(active.id)} />
          )}
        </div>
        <div className="view-features-main">
          <ViewFeaturesViewport geometry={geometry} north={north} hemisphere={hemisphere} features={bandFeatures} activeId={active?.id ?? null}
                                eyeHeightM={features.eyeHeightM} onEyeHeight={(eyeHeightM) => features.change({ eyeHeightM })}
                                eyeHeightDisabled={!features.loaded} />
          <ByNumbers featureName={active?.name ?? null} disabled={!features.loaded}
                     onFill={(squares) => active !== null && replace(withSquares(list, active.id, squares))}
                     onClear={(squares) => replace(withoutSquares(list, squares))} />
        </div>
      </div>
    </FloatingWindow>
  );
}
