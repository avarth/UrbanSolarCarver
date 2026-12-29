// The three.js scene of the 3D pane: its start, its end and its settings.
import { useEffect, useImperativeHandle, useRef, useState, type Ref, type RefObject } from "react";
import { ViewerScene, type CameraState, type GroundAid, type ViewportTheme } from "../viewer/scene";
import type { Hemisphere } from "../viewer/sky_dome";
import { COVERED_LEFT_VARIABLE, leftInsetOf, overlayInsetOf, watchPanelsCoveringView } from "./panels_over_view";
import type { PictureView } from "./viewer_pane_types";

// The context that three.js's WebGLRenderer asks the canvas for.
const WEBGL_CONTEXT = "webgl2";
const NO_CAMERA: CameraState = { yawDegrees: 0, elevationDegrees: 90, metresPerPixel: 0 };

/** Return whether the browser can give a canvas a WebGL context. */
function browserHasWebGl(): boolean {
  const context = document.createElement("canvas").getContext(WEBGL_CONTEXT) as WebGL2RenderingContext | null;
  // This context is only a test, so it is freed at once.
  context?.getExtension?.("WEBGL_lose_context")?.loseContext();
  return context !== null;
}

interface SceneSettings {
  theme: ViewportTheme;
  groundAid: GroundAid;
  northDegrees: number;
  hemisphere: Hemisphere | null;
  /** From 0 to 1. */
  skyDomeOpacity: number;
  pictureViewRef?: Ref<PictureView>;
}

interface RunningScene {
  /** Element that the scene draws in. */
  container: RefObject<HTMLDivElement | null>;
  /** Null before the first effect, and if the scene could not start. */
  scene: ViewerScene | null;
  /** Whether the browser has no WebGL, for example over a remote desktop. */
  unavailable: boolean;
  camera: CameraState;
}

/** Start the scene in the container and keep its settings up to date. */
export function useViewerScene({ theme, groundAid, northDegrees, hemisphere, skyDomeOpacity, pictureViewRef }: SceneSettings): RunningScene {
  const container = useRef<HTMLDivElement>(null);
  const [scene, setScene] = useState<ViewerScene | null>(null);
  const [unavailable] = useState(() => !browserHasWebGl());
  const [camera, setCamera] = useState<CameraState>(NO_CAMERA);

  useEffect(() => {
    if (unavailable) return;
    const canvas = container.current!;
    let viewer: ViewerScene;
    try {
      viewer = new ViewerScene(canvas);
    } catch (error) {
      // The browser has WebGL, so this is a fault of the scene. The view stays
      // empty and the rest of the app keeps working.
      console.error(error);
      return;
    }
    const stopListening = viewer.onCameraChange(setCamera);
    const coverOverlays = () => canvas.parentElement!.style.setProperty(COVERED_LEFT_VARIABLE, `${Math.round(overlayInsetOf(canvas))}px`);
    coverOverlays();
    const stopWatchingOverlays = watchPanelsCoveringView(canvas, coverOverlays);
    viewer.setLeftInsetSource(() => leftInsetOf(canvas));
    const stopWatchingPanels = watchPanelsCoveringView(canvas, () => viewer.fitPictureToPanels());
    setScene(viewer);
    return () => {
      stopWatchingPanels();
      stopWatchingOverlays();
      stopListening();
      viewer.dispose();
      setScene(null);
    };
  }, [unavailable]);

  useImperativeHandle(scene === null ? undefined : pictureViewRef, () => (aspect: number) => scene!.pictureView(aspect), [scene]);
  useEffect(() => scene?.setViewportTheme(theme), [scene, theme]);
  useEffect(() => scene?.setGroundAid(groundAid), [scene, groundAid]);
  useEffect(() => scene?.setNorth(northDegrees), [scene, northDegrees]);
  useEffect(() => scene?.setSceneHemisphere(hemisphere), [scene, hemisphere]);
  useEffect(() => scene?.setSkyDomeOpacity(skyDomeOpacity), [scene, skyDomeOpacity]);
  return { container, scene, unavailable, camera };
}
