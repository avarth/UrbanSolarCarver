// The toolbar of UX 8.1, top right of the 3D view and left of the layers menu: frame all, top view, and the ground aid (R2 2:
// off, ground grid, compass ring in turn, the button showing the one it switches to), kept in this browser's storage. The
// viewport is light or dark with the app's theme (theme/app_theme.tsx).
import type { ReactElement } from "react";
import { messages } from "../messages";
import { GROUND_AIDS, nextGroundAid, type GroundAid, type ViewportTheme } from "../viewer/scene";
import "./overlays.css";

const GROUND_AID_KEY = "usc.groundAid";

/** The ground aid chosen last on this computer; the ground grid when none was chosen or storage is blocked. */
export function rememberedGroundAid(): GroundAid {
  try {
    const remembered = window.localStorage.getItem(GROUND_AID_KEY);
    return GROUND_AIDS.find((aid) => aid === remembered) ?? "grid";
  } catch {
    return "grid";
  }
}

export function rememberGroundAid(aid: GroundAid): void {
  try {
    window.localStorage.setItem(GROUND_AID_KEY, aid);
  } catch {
    // storage is blocked: the choice lasts for this page only
  }
}

interface ViewToolbarProps {
  theme: ViewportTheme;
  groundAid: GroundAid;
  onFrameAll: () => void;
  onTopView: () => void;
  onGroundAidChange: (aid: GroundAid) => void;
  /** The sun tool's toggle, in every workspace: open shows the sun path and the tool's panel; null: no button. */
  sunTool?: { open: boolean; onToggle: () => void } | null;
  /** The button of the view features' window, in every workspace: open marks it pressed; null: no button. */
  viewFeaturesTool?: { open: boolean; onToggle: () => void } | null;
  /** The button of the base image's panel, in every workspace: open marks it pressed; null: no button. */
  baseImageTool?: { open: boolean; onToggle: () => void } | null;
}

const ICON_PROPS = { width: 20, height: 20, viewBox: "0 0 20 20", fill: "none", stroke: "currentColor", strokeWidth: 1.6,
                     strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true } as const;

function FrameAllIcon() {
  return <svg {...ICON_PROPS}><path d="M3 7V3h4M13 3h4v4M17 13v4h-4M7 17H3v-4" /><rect x="7" y="7" width="6" height="6" /></svg>;
}

function TopViewIcon() {
  return <svg {...ICON_PROPS}><rect x="4" y="4" width="12" height="12" /><path d="M10 7v6M8 9l2-2 2 2" /></svg>;
}

function GroundGridIcon() {
  return <svg {...ICON_PROPS}><rect x="3" y="3" width="14" height="14" /><path d="M7.7 3v14M12.3 3v14M3 7.7h14M3 12.3h14" /></svg>;
}

function CompassRingIcon() {
  return (
    <svg {...ICON_PROPS}>
      <circle cx="10" cy="10" r="7.5" />
      <path d="M10 2.5v3.5M10 14v3.5M2.5 10h3.5M14 10h3.5" />
    </svg>
  );
}

/** No ground aid: the grid, struck through. */
function NoGroundAidIcon() {
  return <svg {...ICON_PROPS}><rect x="3" y="3" width="14" height="14" strokeOpacity="0.5" /><path d="M3 17L17 3" /></svg>;
}

const GROUND_AID_ICONS: Record<GroundAid, () => ReactElement> = { off: NoGroundAidIcon, grid: GroundGridIcon, compass_ring: CompassRingIcon };

/** The sun: a disc with rays. */
function SunIcon() {
  return (
    <svg {...ICON_PROPS}>
      <circle cx="10" cy="10" r="3.4" />
      <path d="M10 2v2.2M10 15.8V18M2 10h2.2M15.8 10H18M4.3 4.3l1.6 1.6M14.1 14.1l1.6 1.6M4.3 15.7l1.6-1.6M14.1 5.9l1.6-1.6" strokeLinecap="round" />
    </svg>
  );
}

/** The band of squares the view features are painted on: two rows of squares, one of them filled. */
function ViewFeaturesIcon() {
  return (
    <svg {...ICON_PROPS}>
      <rect x="2.5" y="5.5" width="15" height="9" />
      <path d="M7.5 5.5v9M12.5 5.5v9M2.5 10h15" />
      <rect x="7.5" y="10" width="5" height="4.5" fill="currentColor" stroke="none" />
    </svg>
  );
}

/** A framed picture: a mountain line and a small sun in a rectangle. */
function BaseImageIcon() {
  return (
    <svg {...ICON_PROPS}>
      <rect x="2.5" y="3.5" width="15" height="13" />
      <path d="M2.5 14l4.5-4.5 3.5 3.5 2.5-2.5 5 5" />
      <circle cx="13.5" cy="7" r="1.3" />
    </svg>
  );
}

export function ViewToolbar({ theme, groundAid, onFrameAll, onTopView, onGroundAidChange, sunTool = null, viewFeaturesTool = null, baseImageTool = null }: ViewToolbarProps) {
  const followingGroundAid = nextGroundAid(groundAid);
  const FollowingGroundAidIcon = GROUND_AID_ICONS[followingGroundAid];
  const switchGroundAid = () => {
    rememberGroundAid(followingGroundAid);
    onGroundAidChange(followingGroundAid);
  };
  return (
    <div className="viewer-overlay viewer-toolbar" data-viewport-theme={theme} role="toolbar">
      <button type="button" aria-label={messages.frameAll} title={messages.frameAll} onClick={onFrameAll}><FrameAllIcon /></button>
      <button type="button" aria-label={messages.topView} title={messages.topView} onClick={onTopView}><TopViewIcon /></button>
      <button type="button" className="viewer-ground-aid-button" aria-label={messages.groundAidSwitchTo[followingGroundAid]}
              title={messages.groundAidSwitchTo[followingGroundAid]} onClick={switchGroundAid}>
        <FollowingGroundAidIcon />
      </button>
      {sunTool !== null && (
        <button type="button" className="viewer-sun-button" aria-label={messages.sunToolTitle} title={messages.sunToolHint} aria-pressed={sunTool.open}
                onClick={sunTool.onToggle}>
          <SunIcon />
        </button>
      )}
      {viewFeaturesTool !== null && (
        <button type="button" className="viewer-view-features-button" aria-label={messages.viewFeaturesTitle} title={messages.viewFeaturesButtonHint}
                aria-pressed={viewFeaturesTool.open} onClick={viewFeaturesTool.onToggle}>
          <ViewFeaturesIcon />
        </button>
      )}
      {baseImageTool !== null && (
        <button type="button" className="viewer-base-image-button" aria-label={messages.baseImageTitle} title={messages.baseImageButtonHint}
                aria-pressed={baseImageTool.open} onClick={baseImageTool.onToggle}>
          <BaseImageIcon />
        </button>
      )}
    </div>
  );
}
