import type { App } from "../../app.ts";
import { t } from "../../state/i18n.ts";
import { chooseLayout, loadLayout, nameTaken, presets, saveNamed, selection, tilesFor, validName, validTiles,
  type HomeLayout, type Tile } from "./layout.ts";

export interface Proposal { id: string; name: string; tiles: Tile[]; previous: Tile[] | null }

export function snapshot(layout: HomeLayout) {
  const layouts: Record<string, Tile[]> = {};
  for (const key of Object.keys(presets)) layouts[key] = tilesFor(chooseLayout(layout, key));
  for (const item of layout.saved ?? []) layouts["saved:" + item.name] = item.tiles;
  return { active: selection(layout), layouts };
}

function signature(tiles: Tile[]) {
  return JSON.stringify(tiles.map(({ id, size, density, when, fields, position, width, height, component }) =>
    [id, size, density, when, fields, position?.x, position?.y, width, height, component?.kind, component?.title,
      component?.kind === "info" ? component.fields : component?.kind === "toggle" ? component.mod : undefined]));
}

// Never turn a create into a replacement. A stale suggestion can still be saved as a separate copy.
export function previewProposal(layout: HomeLayout, proposal: Proposal) {
  const { previous, tiles, name } = proposal;
  if (!validName(name) || !validTiles(tiles) || !tiles.length || (previous !== null && !validTiles(previous))) return;
  const prior = layout.saved?.find((item) => item.name === name);
  const replace = !!previous && !!prior && signature(previous) === signature(prior.tiles);
  const conflict = !replace && (previous !== null || nameTaken(layout, name) ||
    Object.values(presets).some((key) => t(key).toLowerCase() === name.toLowerCase()));
  let target = name;
  if (conflict) {
    for (let n = 2; ; n++) {
      target = Array.from(name).slice(0, 24).join("").trim() + " (" + n + ")";
      if (!nameTaken(layout, target)) break;
    }
  }
  const next = saveNamed(layout, target, tiles, replace ? name : undefined);
  if (next !== layout) return { layout: next, replace, conflict };
}

interface Link {
  proposal?: Proposal;
  notify?: () => void;
  sync?: (layout?: HomeLayout, reviewed?: string) => void;
}

const links = new WeakMap<object, Link>();
export function assistantLink(app: App) {
  let link = links.get(app.facts);
  if (!link) {
    link = {};
    links.set(app.facts, link);
  }
  return link;
}

export function startAssistant(app: App, signal: AbortSignal) {
  if (!("__TAURI_INTERNALS__" in window)) return;
  const link = assistantLink(app);
  let chain = Promise.resolve();
  let failed = false;
  const sync = (layout?: HomeLayout, reviewed?: string) => {
    chain = chain.then(async () => {
      const { invoke } = await import("@tauri-apps/api/core");
      const next = await invoke<Proposal | null>("play_layout_sync", {
        snapshot: layout ? snapshot(layout) : null, reviewed: reviewed ?? null,
      });
      if (signal.aborted) return;
      failed = false;
      if (next?.id === link.proposal?.id) return;
      link.proposal = next ?? undefined;
      link.notify?.();
      if (next) app.toast(t("home.aiReady"), "E946");
    }).catch(() => {
      if (!signal.aborted && !failed) app.toast(t("home.aiFailed"), "E7BA");
      failed = true;
    });
  };
  link.sync = sync;
  sync(loadLayout(app.preview));
  const check = () => { if (!document.hidden) sync(failed ? loadLayout(app.preview) : undefined); };
  addEventListener("focus", check, { signal });
  const timer = setInterval(check, 3500);
  signal.addEventListener("abort", () => { clearInterval(timer); link.sync = undefined; });
}
