// The sites and the context blocks as the Site section edits them. A site as the input (design/site-input.md): the tile that chooses
// between a maximum volume file and drawn sites, the site box, the site editor and picker in the 3D view, holes (design/site-holes.md),
// outlines imported from DXF and OBJ files and placed on the terrain (design/site-import.md). Drawn context blocks
// (design/context-blocks.md): Draw block, the list under the context files and the block editor. One of the two tools at a time: a site
// tool started ends the block tool, and the reverse. The test surfaces drawn on the ground share the editor (use_ground_surfaces.ts);
// the workspace chooses which tool the view shows.
import { useEffect, useMemo, useState, type ReactNode } from "react";
import type { BufferGeometry } from "three";
import { failureTextOf, readOutlines, reportServiceProblem, terrainHeights, type OutlinesReply } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { messages } from "../messages";
import { ContextBlocksList } from "../sites/ContextBlocksList";
import { ImportSitesDialog } from "../sites/ImportSitesDialog";
import { SiteEditor, SitePicker, type SiteTool } from "../sites/SiteEditor";
import { InputChoice, SiteBox, SwitchInputLink } from "../sites/SiteInput";
import { drawingLevel } from "../sites/site_drawing";
import { siteVolumeGeometry } from "../sites/site_volume";
import {
  allPoints, elevationRange, holesOf, maxHeightOf, nextSiteName, ringsOf, siteRise, withRings, type Site, type SitePoint,
} from "../sites/site_geometry";
import { boundsOf } from "../steps/input_meshes";
import type { Point3 } from "../viewer/local_origin";
import type { ViewerScene } from "../viewer/scene";
import type { ContextBlocksInput, InputFiles, SitesInput } from "./use_input_files";

/** The height of a project's first site, in m. */
export const DEFAULT_SITE_HEIGHT = 30;
// A drawn context block starts this high, in m (design/context-blocks.md).
const NEW_BLOCK_HEIGHT = 10;

/** The first "Block N" not taken by a block. */
function nextBlockName(blocks: readonly Site[]): string {
  const taken = new Set(blocks.map((block) => block.name.toLowerCase()));
  let number = 1;
  while (taken.has(messages.blockNamed(number).toLowerCase())) number += 1;
  return messages.blockNamed(number);
}

interface SiteEditingOptions {
  siteInput: SitesInput;
  contextBlocks: ContextBlocksInput;
  files: InputFiles["files"];
  origin: Point3;
  /** The context files with the drawn blocks, and the terrain: a site is drawn at the level of the lowest of them, without sites yet. */
  contextGeometry: BufferGeometry | null;
  terrain: BufferGeometry | null;
  /** Why the inputs cannot change now (a run in progress); null when they can. */
  disabledReason: string | null;
  /** The Site section is open in Inputs and no run stops the tools: the site and block tools are shown in the view. */
  toolsOpen: boolean;
  /** The maximum volume was carved by an earlier project (carving_chain): the tile that chooses the input is not offered. */
  carvedFurther: boolean;
  /** Imported sites were saved: the view frames the inputs again. */
  onImported: () => void;
}

export interface SiteEditing {
  /** The tool drawing or editing a site in the view, and the one drawing or editing a context block; at most one is not null. */
  siteTool: SiteTool | null;
  setSiteTool: (tool: SiteTool | null) => void;
  blockTool: SiteTool | null;
  setBlockTool: (tool: SiteTool | null) => void;
  /** The maximum volume is made from drawn sites. */
  usesSites: boolean;
  /** A maximum volume file was chosen on the tile (or Switch to a file was pressed) before any file is there. */
  maxVolumeChosen: boolean;
  setMaxVolumeChosen: (chosen: boolean) => void;
  hasTerrain: boolean;
  /** The level a new outline is drawn at, in the coordinates of the sites. */
  siteLevel: number;
  /** The Site section's maximum volume box: the tile before any content, the site box once drawn sites are the input; else absent. */
  maxVolumeBox: ReactNode;
  /** Under a maximum volume file's box: the link to switch to drawn sites. */
  maxVolumeFooter: ReactNode;
  /** Beside the context files' Add files: Draw block. */
  drawBlockButton: ReactNode;
  /** Under the context files: the drawn blocks. */
  contextBlocksList: ReactNode;
  /** The import window of an outline file read; false when none is. */
  importDialog: ReactNode;
  /** The tools for the view, each null when it is not shown: the block editor, the site editor, the picker of a site or block to edit. */
  blockEditor: ((scene: ViewerScene) => ReactNode) | null;
  siteEditor: ((scene: ViewerScene) => ReactNode) | null;
  sitePicker: ((scene: ViewerScene) => ReactNode) | null;
  /** The site or block whose row is pointed at, as the view draws it (design/site-block-hover.md), in local coordinates; null when no
   *  row is, or when it is the one being edited (the editor shows it). */
  pointedShape: BufferGeometry | null;
}

export function useSiteEditing({ siteInput, contextBlocks, files, origin, contextGeometry, terrain, disabledReason, toolsOpen, carvedFurther, onImported }: SiteEditingOptions): SiteEditing {
  const { token, project, onServiceProblem } = useProjectSession();
  const [siteTool, setSiteTool] = useState<SiteTool | null>(null);
  const [blockTool, setBlockTool] = useState<SiteTool | null>(null);
  // The row of a block just drawn takes the focus to its height field.
  const [focusBlockHeight, setFocusBlockHeight] = useState<number | null>(null);
  useEffect(() => {
    if (focusBlockHeight === null) return;
    // The request is done once the row has taken the focus (its effect runs before this one): held, a later change of that block's row
    // would send the focus to its height field again.
    // eslint-disable-next-line react-hooks/set-state-in-effect -- only after the row took the focus: one render more per drawn block
    setFocusBlockHeight(null);
  }, [focusBlockHeight]);
  const [siteToolSeen, setSiteToolSeen] = useState<SiteTool | null>(null);
  if (siteTool !== siteToolSeen) {        // a site tool started: the block tool ends
    setSiteToolSeen(siteTool);
    if (siteTool !== null && blockTool !== null) setBlockTool(null);
  }
  // An outline file read and shown in the import window (design/site-import.md), and what the last import or placing said
  const [importing, setImporting] = useState<{ found: OutlinesReply; busy: boolean } | null>(null);
  const [siteNote, setSiteNote] = useState<{ text: string; warning: boolean } | null>(null);
  const [maxVolumeChosen, setMaxVolumeChosen] = useState(false);

  const usesSites = siteInput.source === "sites";
  const choosingInput = siteInput.source === "mesh" && files.max_volume.length === 0 && siteInput.sites.length === 0 && !maxVolumeChosen
    && !carvedFurther;
  const lastHeight = siteInput.sites.length ? siteInput.sites[siteInput.sites.length - 1].height : DEFAULT_SITE_HEIGHT;
  const surroundings = boundsOf([contextGeometry, terrain]);
  const siteLevel = drawingLevel(siteInput.sites.map((site) => allPoints(site)), surroundings === null ? null : surroundings[0][2] + origin[2]);
  const changeSite = (index: number, site: Site) => siteInput.save(siteInput.sites.map((other, at) => (at === index ? site : other)));
  // A tool on a site (its editor, or a hole being drawn in it) holds the site's place in the list, which a site leaving the list
  // shifts: the tool ends, or it would go on with another site.
  const endToolOnASite = () => {
    if (siteTool !== null && siteTool.kind !== "draw") setSiteTool(null);
  };
  const deleteSite = (index: number) => {
    endToolOnASite();
    void siteInput.save(siteInput.sites.filter((_, at) => at !== index));
  };
  // The height a new site gets: the last site's, or more when the site rises more
  const newSiteHeight = (points: SitePoint[]) => Math.max(lastHeight, Math.ceil(siteRise(points) + 1));
  // Draw makes a new site; Draw hole in a site's editor draws a hole of that site, its vertices at the site's lowest elevation
  // (user, 2026-11-12: holes are drawn on purpose, and sites may not overlap or nest, which the service refuses). One save, one undo;
  // a refused hole leaves the drawing open with the reason.
  const finishDrawing = (points: SitePoint[]) => {
    if (siteTool?.kind === "draw_hole") {
      const index = siteTool.index;
      const site = siteInput.sites[index];
      if (!site) return;
      const lowest = elevationRange(allPoints(site))[0];
      const hole = points.map((point): SitePoint => [point[0], point[1], lowest]);
      return siteInput.save(siteInput.sites.map((other, at) => (at === index ? withRings(site, [...ringsOf(site), hole]) : other)))
        .then((refused) => { if (refused === null) setSiteTool({ kind: "edit", index }); return refused; });
    }
    const added = [...siteInput.sites, { name: nextSiteName(siteInput.sites), points, height: newSiteHeight(points) }];
    return siteInput.save(added).then((refused) => { if (refused === null) setSiteTool({ kind: "edit", index: added.length - 1 }); return refused; });
  };
  // A site lying wholly inside another made that one's hole, and a hole made a site again or deleted (design/site-holes.md): one save each
  const makeHoleOf = (index: number, outerIndex: number) => {
    const inner = siteInput.sites[index], outer = siteInput.sites[outerIndex];
    if (!inner || !outer) return;
    endToolOnASite();
    void siteInput.save(siteInput.sites.flatMap((site, at) => (at === index ? [] : at === outerIndex ? [withRings(outer, [...ringsOf(outer), inner.points])] : [site])));
  };
  const deleteHole = (index: number, hole: number) => {
    const site = siteInput.sites[index];
    if (!site || !holesOf(site)[hole]) return;
    void changeSite(index, withRings(site, ringsOf(site).filter((_, ring) => ring !== hole + 1)));
  };

  // Sites from DXF and OBJ files and Place on terrain (design/site-import.md): the service reads and places the outlines; they are
  // added here as one undoable change, as a drawing adds a site
  const hasTerrain = files.terrain.length > 0;
  // Each vertex of the rings (an outline and its holes) takes the terrain's height below it, in one request
  const onTerrain = async (rings: SitePoint[][]): Promise<{ rings: SitePoint[][]; off: number }> => {
    const reply = await terrainHeights(token, project, rings.flat().map((point) => [point[0], point[1]]));
    let off = 0, at = 0;
    const placed = rings.map((ring) => ring.map((point): SitePoint => {
      const height = reply.heights[at++];
      if (height === null || height === undefined) {
        off += 1;
        return point;
      }
      return [point[0], point[1], height];
    }));
    return { rings: placed, off };
  };
  const reportSiteProblem = (error: unknown) => {
    if (reportServiceProblem(error, onServiceProblem)) return;
    setSiteNote({ text: failureTextOf(error), warning: true });
  };
  // The names the outlines are added with: their own, or the next "Site n" after the sites there and those before them
  const importedNames = (found: OutlinesReply): string[] => {
    const named: Site[] = [...siteInput.sites];
    return found.outlines.map((outline) => {
      const siteName = (outline.name || nextSiteName(named)).slice(0, 80);
      named.push({ name: siteName, points: [], height: 1 });
      return siteName;
    });
  };
  const importOutlines = (file: File) => {
    setSiteNote(null);
    readOutlines(token, project, file).then((found) => setImporting({ found, busy: false }), reportSiteProblem);
  };
  const finishImport = async (placeOnTerrain: boolean) => {
    if (importing === null) return;
    setImporting({ ...importing, busy: true });
    try {
      const sites = [...siteInput.sites];
      const names = importedNames(importing.found);
      let off = 0;
      for (const [index, outline] of importing.found.outlines.entries()) {
        const asRing = (ring: number[][]) => ring.map((point) => [point[0], point[1], point[2]] as SitePoint);
        const originalRings = [asRing(outline.points), ...(outline.holes ?? []).map(asRing)];
        let rings = originalRings;
        if (placeOnTerrain) {
          const placed = await onTerrain(originalRings);
          rings = placed.rings;
          off += placed.off;
        }
        const original = originalRings.length > 1 ? { file: importing.found.file, points: originalRings[0], holes: originalRings.slice(1) }
          : { file: importing.found.file, points: originalRings[0] };
        sites.push(withRings({ name: names[index], points: rings[0], height: newSiteHeight(rings.flat()), original }, rings));
      }
      setImporting(null);
      const refused = await siteInput.save(sites);
      if (refused === null) {
        if (off > 0) setSiteNote({ text: messages.placedOffTerrain(off), warning: false });
        onImported();
      }
    } catch (error) {
      setImporting(null);
      reportSiteProblem(error);
    }
  };

  // Drawn context blocks: Draw block adds one 10 m high (its height field then takes the focus), Draw hole a hole of the edited one
  const startBlockTool = (tool: SiteTool) => {
    setSiteTool(null);
    setBlockTool(tool);
  };
  const changeBlock = (index: number, block: Site) => contextBlocks.save(contextBlocks.blocks.map((other, at) => (at === index ? block : other)));
  const removeBlock = (index: number) => {
    setBlockTool(null);
    void contextBlocks.save(contextBlocks.blocks.filter((_, at) => at !== index));
  };
  const finishBlockDrawing = (points: SitePoint[]) => {
    if (blockTool?.kind === "draw_hole") {
      const index = blockTool.index;
      const block = contextBlocks.blocks[index];
      if (!block) return;
      const lowest = elevationRange(allPoints(block))[0];
      const hole = points.map((point): SitePoint => [point[0], point[1], lowest]);
      return changeBlock(index, withRings(block, [...ringsOf(block), hole])).then((refused) => { if (refused === null) setBlockTool({ kind: "edit", index }); return refused; });
    }
    const added = [...contextBlocks.blocks, { name: nextBlockName(contextBlocks.blocks), points, height: NEW_BLOCK_HEIGHT }];
    return contextBlocks.save(added).then((refused) => {
      if (refused !== null) return refused;
      setBlockTool(null);
      setFocusBlockHeight(added.length - 1);
      return null;
    });
  };
  const placeBlockOnTerrain = async (index: number) => {
    setSiteNote(null);
    try {
      const block = contextBlocks.blocks[index];
      const placed = await onTerrain(ringsOf(block));
      const refused = await changeBlock(index, withRings(block, placed.rings));
      if (refused === null && placed.off > 0) setSiteNote({ text: messages.placedOffTerrain(placed.off), warning: false });
    } catch (error) {
      reportSiteProblem(error);
    }
  };
  const placeSiteOnTerrain = async (index: number) => {
    setSiteNote(null);
    try {
      const site = siteInput.sites[index];
      const placed = await onTerrain(ringsOf(site));
      const refused = await changeSite(index, withRings(site, placed.rings));
      if (refused === null && placed.off > 0) setSiteNote({ text: messages.placedOffTerrain(placed.off), warning: false });
    } catch (error) {
      reportSiteProblem(error);
    }
  };
  const restoreOriginal = (index: number) => {
    const site = siteInput.sites[index];
    if (site.original) void changeSite(index, withRings(site, [site.original.points, ...(site.original.holes ?? [])]));
  };

  // The site or block whose row is pointed at: its volume, unless it is the one being edited
  const [pointedRow, setPointedRow] = useState<{ list: "site" | "block"; index: number } | null>(null);
  const pointedShape = useMemo(() => {
    if (pointedRow === null) return null;
    const tool = pointedRow.list === "site" ? siteTool : blockTool;
    if (tool !== null && tool.kind !== "draw" && tool.index === pointedRow.index) return null;
    const shape = pointedRow.list === "site" ? siteInput.sites[pointedRow.index] : contextBlocks.blocks[pointedRow.index];
    if (shape === undefined) return null;
    const height = pointedRow.list === "site" ? maxHeightOf(shape, siteInput.heights) : shape.height;
    return siteVolumeGeometry(shape, height, origin);
  }, [pointedRow, siteTool, blockTool, siteInput.sites, siteInput.heights, contextBlocks.blocks, origin]);
  const pointSite = (index: number | null) => setPointedRow(index === null ? null : { list: "site", index });
  const pointBlock = (index: number | null) => setPointedRow(index === null ? null : { list: "block", index });

  // The Site section's boxes
  const maxVolumeBox = siteInput.source === null ? undefined : choosingInput ? (
    <InputChoice disabledReason={disabledReason} onChooseMaxVolume={() => setMaxVolumeChosen(true)}
                 onChooseSite={() => { void siteInput.setSource("sites"); }} />
  ) : usesSites ? (
    <SiteBox sites={siteInput.sites} heights={siteInput.heights} tool={siteTool} refusal={siteInput.refusal} disabledReason={disabledReason}
             onDraw={() => setSiteTool({ kind: "draw" })} onEdit={(index) => setSiteTool({ kind: "edit", index })}
             onChangeSite={changeSite} onDeleteSite={deleteSite} onImport={importOutlines} onPlaceOnTerrain={(index) => { void placeSiteOnTerrain(index); }}
             onRestoreOriginal={restoreOriginal} hasTerrain={hasTerrain} note={siteNote} overlaps={siteInput.overlaps}
             onMakeHole={makeHoleOf} onDeleteHole={deleteHole} onPointed={pointSite}
             onSwitch={() => { setSiteTool(null); setMaxVolumeChosen(true); void siteInput.setSource("mesh"); }} />
  ) : undefined;
  const maxVolumeFooter = siteInput.source === "mesh" && !choosingInput ? (
    <SwitchInputLink toSite asks={files.max_volume.length > 0} disabledReason={disabledReason} onSwitch={() => { void siteInput.setSource("sites"); }} />
  ) : null;
  const siteToolShown = toolsOpen && usesSites ? siteTool : null;
  const blockToolShown = toolsOpen ? blockTool : null;
  const drawBlockButton = (
    <button type="button" className="input-add" disabled={disabledReason !== null}
            onClick={() => startBlockTool({ kind: "draw" })}>{messages.drawBlock}</button>
  );
  const contextBlocksList = (
    <ContextBlocksList blocks={contextBlocks.blocks} disabledReason={disabledReason} hasTerrain={hasTerrain}
                       focusHeightOf={focusBlockHeight} refusal={contextBlocks.refusal}
                       editing={blockToolShown !== null && blockToolShown.kind !== "draw" ? blockToolShown.index : null}
                       onEdit={(index) => startBlockTool({ kind: "edit", index })} onChange={changeBlock} onRemove={removeBlock}
                       onDrawHole={(index) => startBlockTool({ kind: "draw_hole", index })}
                       onPlaceOnTerrain={(index) => { void placeBlockOnTerrain(index); }}
                       canUndo={contextBlocks.canUndo} onUndo={contextBlocks.undo} onPointed={pointBlock} />
  );
  const importDialog = importing !== null && (
    <ImportSitesDialog found={importing.found} names={importedNames(importing.found)} hasTerrain={hasTerrain} busy={importing.busy} onImport={(placeOnTerrain) => { void finishImport(placeOnTerrain); }}
                       onCancel={() => setImporting(null)} />
  );

  // The tools of the view
  const pickedSites = usesSites ? siteInput.sites : [];
  const blockEditor = blockToolShown === null ? null : (scene: ViewerScene) => (
    <SiteEditor scene={scene} origin={origin} sites={contextBlocks.blocks} snapSites={siteInput.sites} tool={blockToolShown} level={siteLevel}
                newSiteName={nextBlockName(contextBlocks.blocks)} onFinishDrawing={finishBlockDrawing}
                onChangeSite={(index, block) => { void changeBlock(index, block); }}
                onClose={() => setBlockTool(blockTool?.kind === "draw_hole" ? { kind: "edit", index: blockTool.index } : null)}
                onDrawHole={(index) => setBlockTool({ kind: "draw_hole", index })}
                onUndo={contextBlocks.undo} onRedo={contextBlocks.redo} canUndo={contextBlocks.canUndo} canRedo={contextBlocks.canRedo}
                refusal={contextBlocks.refusal} />
  );
  const siteEditor = siteToolShown === null ? null : (scene: ViewerScene) => (
    <SiteEditor scene={scene} origin={origin} sites={siteInput.sites} snapSites={contextBlocks.blocks} tool={siteToolShown} level={siteLevel} newSiteName={nextSiteName(siteInput.sites)}
                onFinishDrawing={finishDrawing} onChangeSite={(index, site) => { void changeSite(index, site); }}
                onClose={() => setSiteTool(siteTool?.kind === "draw_hole" ? { kind: "edit", index: siteTool.index } : null)}
                onDrawHole={(index) => setSiteTool({ kind: "draw_hole", index })}
                onUndo={siteInput.undo} onRedo={siteInput.redo} canUndo={siteInput.canUndo} canRedo={siteInput.canRedo} refusal={siteInput.refusal}
                heights={siteInput.heights} />
  );
  const sitePicker = !toolsOpen || (pickedSites.length === 0 && contextBlocks.blocks.length === 0) ? null : (scene: ViewerScene) => (
    // A click in a site or a block edits it (the smaller outline where both are under the click), whatever the maximum volume is made of
    <SitePicker scene={scene} origin={origin} sites={pickedSites} onPick={(index) => setSiteTool({ kind: "edit", index })}
                blocks={contextBlocks.blocks} onPickBlock={(index) => startBlockTool({ kind: "edit", index })} />
  );

  return {
    siteTool, setSiteTool, blockTool, setBlockTool, usesSites, maxVolumeChosen, setMaxVolumeChosen, hasTerrain, siteLevel,
    maxVolumeBox, maxVolumeFooter, drawBlockButton, contextBlocksList, importDialog, blockEditor, siteEditor, sitePicker, pointedShape,
  };
}
