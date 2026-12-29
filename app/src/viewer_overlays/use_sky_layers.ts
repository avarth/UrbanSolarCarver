// The layers on the sky: the sky dome, the sun path and the sun tool.
import { useMemo } from "react";
import type * as THREE from "three";
import type { SkyDome } from "../api_client/client";
import { useKeyedValue } from "../hooks/use_keyed_value";
import { skyDomeLayer, sunPathLayer, sunStudyLayer } from "../viewer/layers";
import type { Point3 } from "../viewer/local_origin";
import type { ViewerScene } from "../viewer/scene";
import type { Hemisphere } from "../viewer/sky_dome";
import { sunPathObjects, type SunPathWithNorth } from "../viewer/sun_path";
import { sunStudyObjects, type SunStudyView } from "../viewer/sun_study";

interface Sky {
  hemisphere: Hemisphere | null;
  northDegrees: number;
  skyDome: SkyDome | null;
  sunPath: SunPathWithNorth | null;
  sunStudy: SunStudyView | null;
}

interface SkyLayers {
  skyDome: THREE.Object3D | null;
  sunPath: THREE.Object3D | null;
  sunStudy: THREE.Object3D | null;
  /** Direction to the sun. The same array while its numbers stay the same. */
  sunVector: Point3 | null;
}

/** Return the layers drawn on the hemisphere, all null without one. */
export function useSkyLayers(scene: ViewerScene | null, { hemisphere, northDegrees, skyDome, sunPath, sunStudy }: Sky): SkyLayers {
  const skyDomeObject = useMemo(() => scene && skyDome && hemisphere && skyDomeLayer(skyDome, hemisphere), [scene, skyDome, hemisphere]);
  const sunPathObject = useMemo(() => {
    // The sun path was calculated for the North stored then.
    const northTurnDegrees = sunPath === null ? 0 : northDegrees - sunPath.northDegrees;
    return scene && sunPath && hemisphere && sunPathLayer(sunPathObjects(sunPath.path, hemisphere, northTurnDegrees), hemisphere);
  }, [scene, sunPath, hemisphere, northDegrees]);
  const chart = sunStudy?.chart ?? null;
  const sunVector = useKeyedValue(sunStudy?.sun ?? null, sunStudy?.sun?.join(",") ?? "");
  const sunStudyObject = useMemo(() => scene && chart && hemisphere && sunStudyLayer(sunStudyObjects(chart, sunVector, hemisphere), hemisphere),
                                 [scene, chart, hemisphere, sunVector]);
  return { skyDome: skyDomeObject, sunPath: sunPathObject, sunStudy: sunStudyObject, sunVector };
}
