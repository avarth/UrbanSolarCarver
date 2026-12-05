// The compass of UX 8.1, top left of the 3D view: a ring with N that turns with the camera; a click shows the top view, north up.
// The needle has two halves of the same length about the centre, north solid and south light, so it reads as centred whichever way it
// points. The drawing fills the inside of the button's round border (overlays.css), so its centre is the button's.
import { messages } from "../messages";
import { northNeedleScreenAngle } from "../viewer/compass";
import type { ViewportTheme } from "../viewer/scene";
import "./overlays.css";

interface CompassProps {
  yawDegrees: number;
  northDegrees: number;
  theme: ViewportTheme;
  onViewTop: () => void;
}

const RING_RADIUS = 27;
const LETTER_RADIUS = 19;
const NEEDLE_RADIUS = 12;

export function Compass({ yawDegrees, northDegrees, theme, onViewTop }: CompassProps) {
  const needleDegrees = northNeedleScreenAngle(yawDegrees, northDegrees);
  const needleRadians = (needleDegrees * Math.PI) / 180;
  return (
    <button type="button" className="viewer-overlay viewer-compass" data-viewport-theme={theme} aria-label={messages.compass} title={messages.topView}
            onClick={onViewTop}>
      <svg viewBox="-32 -32 64 64" width="64" height="64" aria-hidden="true">
        <circle r={RING_RADIUS} fill="none" stroke="currentColor" strokeOpacity="0.35" strokeWidth="1.5" />
        <g className="viewer-compass-needle" transform={`rotate(${needleDegrees})`}>
          <path d={`M0 ${-NEEDLE_RADIUS} L4 0 L-4 0 Z`} fill="currentColor" />
          <path d={`M0 ${NEEDLE_RADIUS} L4 0 L-4 0 Z`} fill="currentColor" fillOpacity="0.35" />
        </g>
        {/* the N stays upright while it moves round with the needle */}
        <text x={LETTER_RADIUS * Math.sin(needleRadians)} y={-LETTER_RADIUS * Math.cos(needleRadians)} textAnchor="middle" dominantBaseline="central"
              fill="currentColor" fontSize="12" fontWeight="700">{messages.northLetter}</text>
      </svg>
    </button>
  );
}
