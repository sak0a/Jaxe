// Home layouts are local UI preferences. They never change the game's settings, files or profiles.
export const labels = {
  banner: "home.banner", session: "sec.Last session", everyday: "play.everyday", benchmarks: "play.benchmarks",
  launch: "play.launchTools", setups: "sec.Saved setups", mods: "home.mods", cache: "manage.cache",
  diagnostics: "manage.diagnostics", folder: "play.gameFolder", profiles: "play.profile", hardware: "hardware.thisPc", quick: "sec.Quick setup",
};
export const slots = ["widget1", "widget2", "widget3", "widget4", "widget5", "widget6", "widget7", "widget8"] as const;
export type Id = keyof typeof labels | typeof slots[number];
export const ids = Object.keys(labels) as (keyof typeof labels)[];
export const allIds: Id[] = [...ids, ...slots];
export const metrics = {
  profile: "home.profileName", viseLatest: "home.viseLatest", viseInstalled: "home.viseInstalled", peak: "home.peak",
  avg: "ui.lsAvg", busy: "ui.lsBusy", played: "ui.lsPlayed", hitches: "play.hitches", freezes: "ui.lsFreezes",
  mods: "home.mods", gpu: "play.profile",
};
export type Metric = keyof typeof metrics;
export type Component =
  | { kind: "info"; title: string; fields: Metric[] }
  | { kind: "graph"; title: string }
  | { kind: "toggle"; title: string; mod: string };

export const validMod = (name: unknown): name is string =>
  typeof name === "string" && name.length <= 120 && /^[a-z0-9][a-z0-9 _().+-]*[.](dll|asi)$/i.test(name) && !name.includes("..");

function validComponent(item: Component): boolean {
  if (!item || !validName(item.title)) return false;
  const count = Object.keys(item).length;
  switch (item.kind) {
    case "graph": return count === 2;
    case "toggle": return count === 3 && validMod(item.mod);
    case "info": return count === 3 && Array.isArray(item.fields) && item.fields.length > 0 &&
      item.fields.length <= metricsCount && new Set(item.fields).size === item.fields.length &&
      item.fields.every((field) => typeof field === "string" && Object.hasOwn(metrics, field));
    default: return false;
  }
}
const metricsCount = Object.keys(metrics).length;
export const sizes = { third: "home.third", half: "home.half", full: "home.full" };
export const densities = { compact: "home.compact", standard: "home.standard", detailed: "home.detailed" };
export const visibility = { always: "home.always", ready: "home.ready", playing: "home.playing", after: "home.after", issue: "home.issue" };
export type Phase = "ready" | "playing" | "after";
export type Density = keyof typeof densities;
// x is in thousandths of the available horizontal travel. y is measured in CSS pixels.
export interface Position { x: number; y: number }
export interface Tile {
  component?: Component;
  position?: Position;
  // Share of the board (including one gap), in thousandths. Height is a minimum in CSS pixels.
  width?: number;
  height?: number;
  id: Id;
  size: keyof typeof sizes;
  density: Density;
  when: keyof typeof visibility;
  fields?: string[];
}
export const fieldLabels: Partial<Record<Id, Record<string, string>>> = {
  session: { played: "ui.lsPlayed", avg: "ui.lsAvg", busy: "ui.lsBusy", hitches: "play.hitches", freezes: "ui.lsFreezes", advice: "home.advice" },
  everyday: { Resolution: "lbl.Resolution", Upscaler: "lbl.Upscaler", FrameGen: "lbl.FrameGen", UpscaleQuality: "lbl.UpscaleQuality", FrameRate: "lbl.FrameRate", Overlay: "lbl.Overlay", Intro: "lbl.Intro" },
};
export function fieldsOf(tile: Tile): string[] {
  const keys = Object.keys(fieldLabels[tile.id] ?? {});
  if (tile.fields) return keys.filter((key) => tile.fields!.includes(key));
  const count = tile.id === "session" ? { compact: 2, standard: 3, detailed: keys.length } : { compact: 3, standard: 5, detailed: keys.length };
  return keys.slice(0, count[tile.density]);
}

export const presets = {
  minimal: "home.minimal", standard: "home.standard", performance: "home.performance",
  modder: "home.modder", tester: "home.tester", studio: "home.studio", custom: "home.custom",
};
export type Preset = keyof typeof presets;
export const makeTile = (id: Id, size: Tile["size"] = "half", density: Density = "standard", when: Tile["when"] = "always"): Tile => ({ id, size, density, when });
export function starter(name: Preset): Tile[] {
  const hero = makeTile("banner", "full");
  const session = makeTile("session", "half", "standard");
  const everyday = makeTile("everyday", "full", "compact");
  const bench = makeTile("benchmarks", "half", "compact");
  const launch = makeTile("launch", "half", "compact");
  const setups = makeTile("setups", "half", "compact");
  switch (name) {
    case "minimal": return [makeTile("banner", "full", "compact"), makeTile("session", "full", "compact", "after")];
    case "performance": return [makeTile("session", "full", "detailed"), makeTile("everyday", "full", "detailed"), bench, makeTile("cache"), launch, makeTile("quick")];
    case "modder": return [makeTile("mods", "full", "detailed"), setups, launch, makeTile("folder", "half", "compact"), session];
    case "studio": return [
      { ...makeTile("widget1", "full"), width: 667, height: 142, component: { kind: "info", title: "Run snapshot", fields: ["profile", "viseLatest", "peak"] } },
      { ...makeTile("widget2", "third"), width: 333, height: 142, component: { kind: "toggle", title: "Night Traffic", mod: "night-traffic.asi" } },
      { ...makeTile("widget3"), component: { kind: "graph", title: "FPS" } },
      { ...bench, density: "standard" },
      makeTile("diagnostics","full","compact","issue"),
    ];
    case "tester": return [makeTile("diagnostics", "full"), makeTile("session", "full", "detailed"), bench, launch, makeTile("hardware"), makeTile("cache", "half", "detailed")];
    case "custom": return [hero, session, bench, everyday];
    case "standard": return [hero, session, bench, everyday, launch, setups];
  }
}

export interface NamedLayout { name: string; tiles: Tile[] }
// The original Custom slot stays independent of the named copies. An active name selects a saved layout.
export interface HomeLayout { preset: Preset; custom: Tile[]; saved?: NamedLayout[]; active?: string }
export const defaults = (): HomeLayout => ({ preset: "standard", custom: starter("custom") });
export function tilesFor(layout: HomeLayout): Tile[] {
  if (layout.preset !== "custom") return starter(layout.preset);
  return layout.saved?.find((item) => item.name === layout.active)?.tiles ?? layout.custom;
}

export const selection = (layout: HomeLayout) => layout.active ? "saved:" + layout.active : layout.preset;

export function chooseLayout(layout: HomeLayout, key: string): HomeLayout {
  if (Object.hasOwn(presets, key)) return { ...layout, preset: key as Preset, active: undefined };
  const entry = layout.saved?.find(({ name }) => "saved:" + name === key);
  return entry ? { ...layout, preset: "custom", active: entry.name } : layout;
}

export function replaceTiles(layout: HomeLayout, tiles: Tile[]): HomeLayout {
  if (!layout.active) return { ...layout, preset: "custom", custom: tiles };
  return { ...layout, saved: layout.saved!.map((item) => item.name === layout.active ? { ...item, tiles } : item) };
}

const equivalent = (name: string) => name.normalize("NFKC").toLowerCase();
export const validName = (name: unknown): name is string =>
  typeof name === "string" && name.length > 0 && name.length <= 60 && name === name.trim() && /[^\p{Cf}\s]/u.test(name) &&
    !/[\p{Cc}\p{Cs}\p{Zl}\p{Zp}\u202a-\u202e\u2066-\u2069]/u.test(name);

export function nameTaken(layout: HomeLayout, name: string, except?: string): boolean {
  return !!layout.saved?.some((item) => item.name !== except && equivalent(item.name) === equivalent(name));
}

export function saveNamed(layout: HomeLayout, name: string, tiles: Tile[], rename?: string): HomeLayout {
  const entries = layout.saved ?? [];
  if (!validName(name) || nameTaken(layout, name, rename) || !validTiles(tiles)) return layout;
  const entry = { name, tiles };
  const saved = rename ? entries.map((item) => item.name === rename ? entry : item) : [...entries, entry];
  if (!saved.includes(entry)) return layout;
  return { ...layout, preset: "custom", active: name, saved };
}

export function removeActive(layout: HomeLayout): HomeLayout {
  if (!layout.active) return layout;
  return { ...layout, preset: "standard", active: undefined, saved: layout.saved?.filter((item) => item.name !== layout.active) };
}

export const visibleIn = (tile: Tile, phase: Phase, issue: boolean) => tile.when === "always" || tile.when === phase || (tile.when === "issue" && issue);

export function reorder(tiles: Tile[], id: Id, dest: Id): Tile[] {
  const from = tiles.findIndex((tile) => tile.id === id);
  const to = tiles.findIndex((tile) => tile.id === dest);
  if (from < 0 || to < 0 || from === to) return tiles;
  const next = tiles.slice();
  next.splice(to, 0, ...next.splice(from, 1));
  return next;
}

function validTile(tile: Tile): boolean {
  if (!tile || !allIds.includes(tile.id) || typeof tile.size !== "string" || typeof tile.density !== "string" || typeof tile.when !== "string" || !Object.hasOwn(sizes, tile.size) || !Object.hasOwn(densities, tile.density) || !Object.hasOwn(visibility, tile.when)) return false;
  if (Object.keys(tile).some((key) => !["id", "size", "density", "when", "fields", "position", "width", "height", "component"].includes(key))) return false;
  if (Object.hasOwn(labels, tile.id) ? tile.component !== undefined : !tile.component || !validComponent(tile.component)) return false;
  if (tile.width !== undefined && (!Number.isInteger(tile.width) || tile.width < 250 || tile.width > 1000)) return false;
  if (tile.height !== undefined && (!Number.isInteger(tile.height) || tile.height < 80 || tile.height > 1200)) return false;
  const at = tile.position;
  if (at !== undefined && (!at || !Number.isInteger(at.x) || at.x < 0 || at.x > 1000 ||
      !Number.isInteger(at.y) || at.y < 0 || at.y > 6000 || Object.keys(at).length !== 2)) return false;
  const keys = Object.keys(fieldLabels[tile.id] ?? {});
  const fields = tile.fields;
  return fields === undefined || (Array.isArray(fields) && fields.length > 0 && fields.length <= keys.length &&
    new Set(fields).size === fields.length && fields.every((key) => keys.includes(key)));
}

export function validTiles(list: unknown): list is Tile[] {
  return Array.isArray(list) && list.length <= allIds.length && list.every(validTile) && new Set(list.map((tile: Tile) => tile.id)).size === list.length;
}

export const maxShareBytes = 16 * 1024;
const format = "bunt-play-layout";
// Keep legacy files readable by older launchers whenever the design permits it.
const shareVersion = (tiles: Tile[]) => tiles.some((t) => t.component || t.width || t.height) ? 2 : 1;
export function exportLayout(name: string, tiles: Tile[]): string {
  if (!validName(name) || !validTiles(tiles)) throw new Error("Invalid layout");
  const value = { format, version: shareVersion(tiles), name, tiles };
  const formatted = JSON.stringify(value, null, 2);
  return new TextEncoder().encode(formatted).length <= maxShareBytes ? formatted : JSON.stringify(value);
}

export function importLayout(text: string): NamedLayout | undefined {
  if (text.length > maxShareBytes || new TextEncoder().encode(text).length > maxShareBytes) return;
  try {
    const data = JSON.parse(text);
    if ((data?.format === format || data?.format === "jaxe-play-layout") && Object.keys(data).length === 4 && validName(data.name) && validTiles(data.tiles) && data.version === shareVersion(data.tiles)) {
      return { name: data.name, tiles: data.tiles };
    }
  } catch { /* Invalid file. Leave the library alone. */ }
}

export function parseLayout(raw: string | null): HomeLayout {
  if (!raw) return defaults();
  try {
    const data = JSON.parse(raw);
    if (![1, 2, 3, 4].includes(data?.version) || typeof data.preset !== "string" || !Object.hasOwn(presets, data.preset) || !validTiles(data.custom)) return defaults();
    const layout: HomeLayout = { preset: data.preset, custom: data.custom };
    // Read older single-slot preferences as-is. Damage to one named layout must not hide the rest.
    if (Array.isArray(data.saved)) {
      const names = new Set<string>();
      layout.saved = [];
      for (const item of data.saved) {
        if (!validName(item?.name) || !validTiles(item.tiles) || names.has(equivalent(item.name))) continue;
        names.add(equivalent(item.name));
        layout.saved.push({ name: item.name, tiles: item.tiles });
        if (layout.preset === "custom" && data.active === item.name) layout.active = item.name;
      }
    }
    return layout;
  } catch { return defaults(); }
}

// Read previous formats without rewriting the library of an older preview.
const key = (preview: boolean) => preview ? "bunt.preview.home.v4" : "bunt.home.v4";
const memory = new Map<boolean, HomeLayout>();
export function loadLayout(preview: boolean): HomeLayout {
  const existing = memory.get(preview);
  if (existing) return existing;
  try {
    const legacy = preview ? "jaxe.preview.home.v" : "jaxe.home.v";
    let raw = localStorage.getItem(key(preview));
    for (let version = 4; version >= 1 && raw === null; version--) raw = localStorage.getItem(legacy + version);
    return parseLayout(raw);
  }
  catch { return defaults(); }
}

export function saveLayout(preview: boolean, layout: HomeLayout): boolean {
  memory.set(preview, layout);
  try {
    localStorage.setItem(key(preview), JSON.stringify({ version: 4, ...layout }));
    return true;
  } catch { return false; }
}

// The facts store survives navigation and language changes. Track game exits even off the Play page.
const phases = new WeakMap<object, Phase>();
export function phaseOf(store: object, running: boolean): Phase {
  const previous = phases.get(store) ?? "ready";
  const phase = running ? "playing" : previous === "playing" ? "after" : previous;
  if (previous !== phase) phases.set(store, phase);
  return phase;
}
