import type { App } from "../../app.ts";
import { button } from "../../controls/button.ts";
import { ask } from "../../controls/dialog.ts";
import { h } from "../../dom.ts";
import { icon } from "../../icons/index.ts";
import type { View } from "../../pages/row.ts";
import { t } from "../../state/i18n.ts";
import { drafts, Editor } from "./editor.ts";
import { chooseLayout, loadLayout, presets, removeActive, selection, tilesFor, type HomeLayout } from "./layout.ts";
import { importNamed, layoutName, nameLayout, persist, readLayout, sendLayout } from "./share.ts";

export function layoutLibrary(app: App): View {
  const element = h("section", { class: "section layout-library" });
  let layout = loadLayout(app.preview);
  const draft = drafts.get(app.facts);
  let closed = false;

  function apply(next?: HomeLayout) {
    if (!next || closed || draft || next === layout) return;
    layout = next;
    persist(app, layout);
    draw();
    element.querySelector<HTMLElement>('[aria-pressed="true"]')?.focus({ preventScroll: true });
  }
  function card(key: string) {
    const candidate = chooseLayout(layout, key);
    const active = key === selection(layout);
    const tiles = tilesFor(candidate);
    return h("button", {
      class: "card layout-card", attrs: { type: "button", title: layoutName(candidate), "data-layout-key": key, "aria-pressed": String(active) },
      onclick: () => { if (!active) apply(candidate); },
    }, h("span", { class: "layout-sketch", attrs: { "aria-hidden": true } },
      ...tiles.map(({ id, size, width, component }) => {
        const block = h("span", { attrs: { "data-size": size, "data-block": id, "data-component": component?.kind } });
        if (width) block.style.gridColumn = "span " + Math.round(6 * width / 1000);
        return block;
      })),
    h("span", { class: "layout-caption" }, h("span", {}, layoutName(candidate)), active && icon("E73E", 14)));
  }
  function draw() {
    const edit = button({ text: draft ? t("home.resume") : t("home.edit"), glyph: "E70F", look: "accent", click: () => {
      if (!draft) drafts.set(app.facts, new Editor(layout));
      app.show("Play");
    } });
    const title = h("h2", { class: "eyebrow" }, t("home.library"));
    if (draft) {
      element.replaceChildren(title, h("div", { class: "card panel" }, h("p", { class: "home-context" }, t("home.pending")), edit));
      return;
    }
    const save = button({ text: t("home.saveAs"), glyph: "E8C8", click: async () => apply(await nameLayout(layout, tilesFor(layout), "copy")) });
    const rename = button({ text: t("save.Rename"), glyph: "E70F", look: "ghost",
      click: async () => apply(await nameLayout(layout, tilesFor(layout), "rename", layout.active)) });
    const remove = button({ label: t("home.removeLayout"), glyph: "E74D", look: "ghost", class: "square",
      click: async () => { if (await ask(t("home.confirmRemove", layoutName(layout)))) apply(removeActive(layout)); } });
    const bring = button({ text: t("home.import"), glyph: "E8B5", look: "ghost", click: () => void readLayout(app, async (text) => {
      if (!closed) apply(await importNamed(app, layout, text));
    }) });
    const send = button({ text: t("home.export"), glyph: "EDE1", look: "ghost", tip: t("home.shareHint"), click: () => void sendLayout(app, layout) });
    const named = layout.saved ?? [];
    const panel = h("div", { class: "layout-panel" },
      h("div", { class: "layout-grid" }, ...Object.keys(presets).map(card)),
      named.length > 0 && h("div", { class: "layout-named" }, h("h3", { class: "eyebrow" }, t("home.mine")),
        h("div", { class: "layout-grid" }, ...named.map(({ name }) => card("saved:" + name)))),
      h("div", { class: "layout-actions" },
        h("div", { class: "action-row" }, edit, save, layout.active && rename, layout.active && remove),
        h("div", { class: "action-row" }, bring, send)),
    );
    const help = h("details", { class: "layout-assistant" },
      h("summary", {}, t("home.aiHelp")), h("p", {}, t("home.aiAbout")), h("p", {}, t("home.aiExample")));
    element.replaceChildren(title, panel, help);
  }
  draw();
  return { element, sync() {}, close() { closed = true; } };
}
