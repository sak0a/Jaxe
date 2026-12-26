import type { App } from "../../app.ts";
import { switchable, tileName } from "./components.ts";
import { button } from "../../controls/button.ts";
import { h } from "../../dom.ts";
import { t } from "../../state/i18n.ts";
import type { Movement } from "./placement.ts";
import { chooseLayout, replaceTiles, selection, densities, fieldLabels, fieldsOf, ids, allIds, metrics, slots, validName, type Component, type Metric, labels, presets, reorder, sizes, tilesFor, visibility, makeTile,
  type HomeLayout, type Id, type Phase, type Position, type Tile } from "./layout.ts";

type Snapshot = { layout: HomeLayout; selected: Id | undefined };
export type Preview = Phase | "issue" | "all";
// Shared across page navigation and language changes within one launcher window.
export const drafts = new WeakMap<object, Editor>();
export class Editor {
  readonly original: HomeLayout;
  state: Snapshot;
  preview: Preview = "all";
  panel?: "add" | "options";
  movement: Movement = "magnetic";
  proposal?: string;
  history: Snapshot[] = [];

  constructor(layout: HomeLayout) {
    this.original = layout;
    const list = tilesFor(layout);
    this.state = { layout, selected: list.find((tile) => tile.id === "session")?.id ?? list[0]?.id };
  }

  get tiles() { return tilesFor(this.state.layout); }

  change(layout: HomeLayout, selected = this.state.selected): void {
    this.history.push(this.state);
    if (this.history.length > 50) this.history.shift();
    const list = tilesFor(layout);
    this.state = { layout, selected: list.some((tile) => tile.id === selected) ? selected : list[0]?.id };
  }

  update(tiles: Tile[], selected = this.state.selected): void {
    this.change(replaceTiles(this.state.layout, tiles), selected);
  }

  patch(changes: Partial<Omit<Tile, "id">>): void {
    this.update(this.tiles.map((tile) => tile.id === this.state.selected ? { ...tile, ...changes } : tile));
  }

  move(id: Id, to: Id): void {
    const tiles = this.tiles;
    const next = reorder(tiles, id, to);
    if (next !== tiles) this.update(next.map((tile, i) => ({ ...tile, position: tiles[i]?.position })), id);
  }

  place(id: Id, position: Position): void {
    const tiles = this.tiles;
    const current = tiles.find((item) => item.id === id);
    if (!current) return;
    // The last section dragged takes priority when two preferred positions conflict.
    this.update([{ ...current, position }, ...tiles.filter((item) => item !== current)], id);
  }

  undo(): void {
    this.state = this.history.pop() ?? this.state;
    if (this.movement === "rows" && this.tiles.some((tile) => tile.position)) this.movement = "magnetic";
  }
}

export function layoutPicker(layout: HomeLayout, control: string, change: (key: string) => void): HTMLSelectElement {
  const selected = selection(layout);
  const option = (value: string, label: string) => h("option", { attrs: { value, selected: value === selected } }, label);
  const saved = layout.saved ?? [];
  const select = h("select", {
    class: "home-select", attrs: { "aria-label": t("home.preset"), "data-editor": control },
    onchange: () => change(select.value),
  }, ...Object.entries(presets).map(([key, text]) => option(key, t(text))),
  saved.length > 0 && h("optgroup", { attrs: { label: t("home.mine") } }, ...saved.map(({ name }) => option("saved:" + name, name))));
  return select;
}

const modes = { magnetic: "home.magnetic", free: "home.free", rows: "home.rows" };

type Draw = (focus?: string) => void;

function choice<Key extends string>(control: string, label: string, values: Record<Key, string>, value: Key, change: (next: Key) => void) {
  const select = h("select", {
    class: "home-select", attrs: { "aria-label": label, "data-editor": control },
    onchange: () => change(select.value as Key),
  }, ...(Object.keys(values) as Key[]).map((key) => h("option", { attrs: { value: key, selected: key === value } }, t(values[key]))));
  return h("label", { class: "home-choice" }, h("span", {}, label), select);
}

export function editorBar(editor: Editor, draw: Draw): HTMLElement {
  const { layout } = editor.state;
  const basic = h("label", { class: "home-choice" }, h("span", {}, t("home.preset")),
    layoutPicker(layout, "preset", (key) => {
      // Switching previews must never save edits to a different named layout.
      editor.change(chooseLayout(editor.original, key));
      if (editor.tiles.some((tile) => tile.position) && editor.movement === "rows") editor.movement = "magnetic";
      editor.preview = "all";
      draw("preset");
    }));
  const preview = choice("preview", t("home.preview"), {
    all: "home.all", ready: "home.ready", playing: "home.playing", after: "home.after", issue: "home.issue",
  }, editor.preview, (phase) => {
    editor.panel = undefined;
    editor.preview = phase;
    draw("preview");
  });
  const bar = h("div", { class: "home-bar" }, !editor.proposal && basic, preview);
  if (!editor.proposal) bar.append(button({ label: t("home.restore"), class: "square", look: "ghost", glyph: "E777", click: () => {
    editor.change(chooseLayout(editor.original, "standard"));
    editor.preview = "all";
    editor.panel = undefined;
    draw("preset");
  } }));
  bar.append(h("span", { class: "home-mode" }, t(modes[editor.movement])));
  return bar;
}

const strokes = {
  magnetic: "M5 3h4v11a3 3 0 0 0 6 0V3h4v11a7 7 0 0 1-14 0ZM5 8h4m6 0h4",
  free: "M3 12h18M12 3v18M6 9l-3 3 3 3m12-6 3 3-3 3M9 6l3-3 3 3M9 18l3 3 3-3",
  rows: "M4 4h16v4H4zM4 12h16M4 17h16M4 21h16",
  up: "M12 20V4m-7 7 7-7 7 7", down: "M12 4v16m-7-7 7 7 7-7",
  options: "M3 6h6m4 0h8M3 18h10m4 0h4M9 3v6m8 6v6M3 12h12m4 0h2M15 9v6",
};

function railTool(key: keyof typeof strokes, text: string, click: () => void) {
  const b = button({ label: t(text), class: "square", look: "ghost", click });
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", strokes[key]);
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.append(path);
  b.append(svg);
  b.dataset.editor = key;
  return b;
}

export function editorPanel(editor: Editor, draw: Draw, app: App): HTMLElement {
  const tiles = editor.tiles;
  const i = tiles.findIndex((tile) => tile.id === editor.state.selected);
  const tile = tiles[i];
  const toggle = (panel: Editor["panel"]) => {
    editor.panel = editor.panel === panel ? undefined : panel;
    draw(editor.panel === "add" ? "add" : editor.panel ? "size" : "tile");
  };
  const add = button({ label: t("home.add"), class: "square", look: "accent", glyph: "E710", click: () => toggle("add") });
  add.dataset.editor = "plus";
  const controls = h("div", { class: "home-rail", attrs: { role: "group", "aria-label": t("home.edit") } }, add, h("hr"));
  const placement = h("div", { class: "home-placement", attrs: { role: "group", "aria-label": t("home.movement") } });
  controls.append(placement);
  for (const mode of ["magnetic", "free", "rows"] as const) {
    const b = railTool(mode, modes[mode], () => {
      if (mode === "rows" && tiles.some((item) => item.position)) {
        editor.update(editor.tiles.map((item) => ({ ...item, position: undefined })));
      }
      editor.movement = mode;
      editor.panel = undefined;
      draw(mode);
    });
    b.setAttribute("aria-pressed", String(mode === editor.movement));
    placement.append(b);
  }
  const earlier = railTool("up", "home.earlier", () => { editor.move(tile.id, tiles[i-1]!.id); draw("tile"); });
  const later = railTool("down", "home.later", () => { editor.move(tile.id, tiles[i+1]!.id); draw("tile"); });
  earlier.disabled = i <= 0;
  later.disabled = !tile || i === tiles.length - 1;
  const options = railTool("options", "home.options", () => toggle("options"));
  options.disabled = !tile;
  controls.append(h("hr"), earlier, later, options);
  const dock = h("aside", { class: "home-dock" }, controls);
  for (const control of [add, options]) control.setAttribute("aria-expanded", String(editor.panel === (control === add ? "add" : "options")));
  if (!editor.panel || (!tile && editor.panel === "options")) return dock;
  const close = () => { editor.panel = undefined; draw("tile"); };
  const panel = h("section", { class: "card home-inspector", onkeydown: (e) => {
    if (e.key === "Escape") { e.stopPropagation(); close(); }
  } }, h("div", { class: "home-inspector-title" }, h("h3", {}, editor.panel === "add" ? t("home.add") : tileName(tile)),
    button({ label: t("fb.cancel"), glyph: "E711", class: "square", look: "ghost", click: close })));
  dock.append(panel);
  if (editor.panel === "add") {
    const available = ids.filter((id) => !tiles.some((tile) => tile.id === id));
    const choices: Record<string, string> = { "": "home.choose" };
    for (const id of available) choices[id] = labels[id];
    if (available.length) panel.append(choice<string>("add", t("home.add"), choices, "", (key) => {
      const id = available.find((id) => id === key);
      if (!id) return;
      editor.preview = "all";
      editor.update([...tiles, makeTile(id, ["everyday", "banner", "profiles"].includes(id) ? "full" : "half")], id);
      close();
    }));
    const id = slots.find((key) => !tiles.some((item) => item.id === key));
    if (id) {
      const insert = (component: Component) => {
        editor.preview = "all";
        editor.update([...tiles, { ...makeTile(id, component.kind === "info" ? "full" : "half"), component }], id);
        editor.panel = "options";
        draw("componentName");
        document.querySelector<HTMLElement>(".home-tile[data-selected]")?.scrollIntoView({ block: "nearest" });
      };
      const addInfo = button({ text: t("home.customInfo"), glyph: "E946", click: () => insert({
        kind: "info", title: t("home.snapshot"), fields: ["profile", "viseLatest", "peak"],
      }) });
      addInfo.dataset.editor = "info";
      const graph = button({ text: t("home.graph"), glyph: "EC05", click: () => insert({ kind: "graph", title: t("home.graph") }) });
      graph.dataset.editor = "graph";
      const mod = switchable(app)[0];
      const toggleMod = button({ text: t("home.modSwitch"), glyph: "E74C", click: () => {
        if (mod) insert({ kind: "toggle", title: t("home.modSwitch"), mod: mod.name });
      } });
      toggleMod.dataset.editor = "toggle";
      toggleMod.disabled = !mod;
      panel.append(addInfo, graph, toggleMod);
      if (!mod) panel.append(h("small", {}, t("home.noMod")));
    } else panel.append(h("small", {}, t("home.maxCards")));
    return dock;
  }
  const change = (key: string, patch: Partial<Tile>) => {
    editor.patch(patch);
    draw(key);
  };
  const remove = button({ text: t("home.remove"), look: "ghost", glyph: "E74D", click: () => {
    editor.update(tiles.filter((entry) => entry.id !== tile.id), tiles[i+1]?.id ?? tiles[i-1]?.id);
    close();
  } });
  const widths: Record<string, string> = { ...sizes };
  if (tile.width) widths.resized = "home.resized";
  panel.append(
    choice<string>("size", t("home.width"), widths, tile.width ? "resized" : tile.size, (size) => {
      if (Object.hasOwn(sizes, size)) change("size", { size: size as Tile["size"], width: undefined, height: undefined });
    }),
    choice("detail", t("home.detail"), densities, tile.density, (density) => change("detail", { density, fields: undefined })),
    choice("when", t("home.show"), visibility, tile.when, (when) => {
      editor.preview = "all";
      change("when", { when });
    }),
  );
  if (tile.width || tile.height) panel.append(button({ text: t("home.resetSize"), look: "ghost", glyph: "E777",
    click: () => change("size", { width: undefined, height: undefined }) }));
  if (tile.position) panel.append(button({ text: t("home.autoPlace"), look: "ghost", glyph: "E777",
    click: () => change("size", { position: undefined }) }));

  const card = tile.component;
  if (card) {
    const title = h("input", { class: "text", attrs: { maxlength: 60, "data-editor": "componentName", "aria-label": t("home.cardName") } });
    title.value = card.title;
    let first = true;
    // Keep the focused input in place so a blur immediately followed by Save cannot lose the click.
    title.oninput = () => {
      const name = title.value.trim();
      title.setAttribute("aria-invalid", String(!validName(name)));
      if (!validName(name)) return;
      const next = editor.tiles.map((item) => item.id === tile.id ? { ...item, component: { ...card, title: name } } : item);
      if (first) { editor.update(next); first = false; }
      else editor.state = { ...editor.state, layout: replaceTiles(editor.state.layout, next) };
      const active = panel.closest(".play-home");
      const grip = active?.querySelector<HTMLElement>(".home-tile[data-selected] .home-grip");
      if (grip) {
        grip.setAttribute("aria-label", name);
        grip.childNodes[1]!.textContent = name;
        const heading = panel.querySelector("h3");
        if (heading) heading.textContent = name;
      }
      const undo = active?.querySelector<HTMLButtonElement>('[data-editor="undo"]');
      if (undo) undo.disabled = false;
    };
    title.onblur = () => { title.value = tileName(editor.tiles[i]!); title.removeAttribute("aria-invalid"); };
    panel.insertBefore(h("label", { class: "home-title" }, t("home.cardName"), title), panel.children[1]!);
    const current = () => tileName(editor.tiles[i]!);
    if (card.kind === "toggle") {
      const mods = [...new Set([card.mod, ...switchable(app).map((mod) => mod.name)])];
      const pick = h("select", { class: "home-select", attrs: { "aria-label": t("home.modSwitch"), "data-editor": "mod" } },
        ...mods.map((name) => h("option", { attrs: { value: name, selected: name === card.mod } }, name)));
      pick.onchange = () => change("mod", { component: { ...card, title: current(), mod: pick.value } });
      panel.append(pick);
    }
    if (card.kind === "info") {
      const fields = h("div", { class: "home-fields" });
      for (const key of Object.keys(metrics) as Metric[]) {
        const on = card.fields.includes(key);
        const box = h("input", { attrs: { type: "checkbox", checked: on, "data-editor": key, disabled: on && card.fields.length === 1 } });
        box.onchange = () => change(key, { component: { ...card, title: current(), fields: box.checked ? [...card.fields, key] : card.fields.filter((k) => k !== key) } });
        fields.append(h("label", {}, box, t(metrics[key])));
      }
      panel.append(fields);
    }
  }
  const fieldOptions = fieldLabels[tile.id];
  if (fieldOptions) {
    const fields = fieldsOf(tile);
    const section = h("details", { class: "home-fields", attrs: { open: Boolean(tile.fields) } },
      h("summary", {}, t("home.fields", fields.length)));
    for (const [field, name] of Object.entries(fieldOptions)) {
      const input = h("input", { attrs: { type: "checkbox", checked: fields.includes(field), "data-editor": field,
        disabled: fields.includes(field) && fields.length === 1 },
        onchange: () => change(field, { fields: input.checked ? [...fields, field] : fields.filter((k) => k !== field) }),
      });
      section.append(h("label", {}, input, t(name)));
    }
    panel.append(section);
  }
  panel.append(remove);
  return dock;
}

// Pointer capture keeps rearranging independent of Tauri's native file-drop handling.
export function makeMovable(element: HTMLElement, id: Id, select: () => void, move: (to: Id) => void): void {
  let drag: { pointer: number; x: number; y: number; over?: HTMLElement } | undefined;
  let moved = false;
  function end() {
    drag?.over?.classList.remove("home-target");
    element.classList.remove("home-moving");
    drag = undefined;
  }
  element.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || !e.isPrimary || (e.target as Element).closest(".home-resize, .home-pencil")) return;
    moved = false;
    drag = { pointer: e.pointerId, x: e.clientX, y: e.clientY };
    element.setPointerCapture(e.pointerId);
  });
  element.addEventListener("pointermove", (e) => {
    if (!drag || drag.pointer !== e.pointerId) return;
    if (!moved && Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 6) return;
    moved = true;
    element.classList.add("home-moving");
    const scroll = element.closest("main");
    const rect = scroll?.getBoundingClientRect();
    if (scroll && rect) {
      if (e.clientY < rect.top + 34) scroll.scrollTop -= 16;
      if (e.clientY > rect.bottom - 34) scroll.scrollTop += 16;
    }
    const over = document.elementFromPoint(e.clientX, e.clientY)?.closest<HTMLElement>("[data-home]");
    drag.over?.classList.remove("home-target");
    drag.over = over && over.dataset.home !== id ? over : undefined;
    drag.over?.classList.add("home-target");
  });
  element.addEventListener("pointerup", (e) => {
    if (!drag || drag.pointer !== e.pointerId) return;
    const dest = allIds.find((key) => key === drag?.over?.dataset.home);
    end();
    if (dest) move(dest);
  });
  element.addEventListener("lostpointercapture", end);
  element.addEventListener("pointercancel", end);
  element.addEventListener("click", (e) => {
    if ((e.target as Element).closest(".home-resize, .home-pencil")) return;
    if (!moved || e.detail === 0) select();
    moved = false;
  });
}
