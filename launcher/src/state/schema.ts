// What the launcher knows about its settings. schema/settings.json is made from release/jaxe.ps1 by `pnpm sync`.
// The Rust side reads the same file.
import settings from "../../schema/settings.json" with { type: "json" };

export type Kind = "toggle" | "seg" | "combo" | "slider" | "swatch" | "text";

export interface Row {
  key: string;
  kind: Kind;
  /** The value "Back to default" gives. */
  base: string;
  choices: readonly string[];
}

export interface Section {
  title: string;
  rows: readonly Row[];
}

export interface Page {
  key: string;
  icon: string;
  settings: boolean;
  /** The sidebar heading above this page, a text key. */
  heading?: string;
  sections: readonly Section[];
}

export interface Theme {
  name: string;
  colors: Record<string, string>;
}

interface Schema {
  defaults: [string, string][];
  ultrawide: string[];
  themes: Theme[];
  languages: { name: string; label: string; code: string }[];
  pages: Page[];
  tools: { group: string; icon: string; name: string }[];
  /** A fix sets switches (name, value) or settings (key, value with the fix, value without it). */
  fixes: { key: string; icon: string; switches: [string, string][]; settings: [string, string, string][] }[];
  keybinds: { title: string; keyWidth: number; keys: [string, string][] }[];
  /** `generations`: the graphics cards for which the guide lists the switch, missing when it is for all. */
  switches: { name: string; example: string; unset: string; generations?: string[] }[];
}

// Keep the generated schema shared with Rust intact. Group related controls in the launcher UI.
export const schema = structuredClone(settings) as unknown as Schema;
const systemIndex = schema.pages.findIndex(({ key }) => key === "System");
schema.pages.find(({ key }) => key === "Mods")!.heading = "nav.grpManagement";
const launcher = schema.pages[systemIndex]!.sections.find((section) => section.title === "Launcher")!;
const appearance = new Set(["Theme", "Language", "UiScale", "AutoHideHelp"]);
const appearanceRows = launcher.rows.filter(({ key }) => appearance.has(key));
launcher.rows = launcher.rows.filter(({ key }) => !appearance.has(key));
const support = schema.pages.find(({ key }) => key === "Tools")!;
delete support.heading;
support.icon = "E9CE";
schema.pages.splice(systemIndex, 0,
  { key: "Saves", icon: "E74E", settings: false, sections: [] },
  { key: "Shaders", icon: "E7B8", settings: false, sections: [] },
  { key: "Customization", icon: "E790", settings: true, heading: "nav.grpMore",
    sections: [{ title: "Appearance", rows: appearanceRows }] },
);

const sections = schema.pages.flatMap((page) => page.sections);
function moveSetting(key: string, destination: string) {
  const from = sections.find((section) => section.rows.some((row) => row.key === key));
  const to = sections.find((section) => section.title === destination);
  if (!from || !to || from === to) return;
  const row = from.rows.find((row) => row.key === key)!;
  from.rows = from.rows.filter((entry) => entry !== row);
  to.rows = [...to.rows, row];
}
moveSetting("AddAutoUpdate", "Mods and content");
moveSetting("CameraFov", "Camera and picture");
moveSetting("Anisotropy", "Textures and world");
moveSetting("D_upscaler_sharpening", "Upscaling");

export const defaults: Readonly<Record<string, string>> = Object.fromEntries(schema.defaults);

export interface Placed {
  row: Row;
  section: Section;
  page: Page;
}

/** Every setting with a row, by key, in display order. */
export const rows: ReadonlyMap<string, Placed> = new Map(
  schema.pages.flatMap((page) => page.sections.flatMap((section) => section.rows.map((row) => [row.key, { row, section, page }] as const))),
);
