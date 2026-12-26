// The pages: settings in cards, with what the areas add above and between, and the pages the areas make themselves.
import type { App } from "../app.ts";
import { saveManager } from "../areas/saves/manager.ts";
import { playHome } from "../areas/play/home.ts";
import { size } from "../areas/play/texts.ts";
import { modManager } from "../areas/addons/manager.ts";
import { areas, each } from "../areas/index.ts";
import { button } from "../controls/button.ts";
import { ask } from "../controls/dialog.ts";
import { setTip } from "../controls/tooltip.ts";
import { h } from "../dom.ts";
import { icon } from "../icons/index.ts";
import { allCards, type Card } from "../state/entries.ts";
import { t } from "../state/i18n.ts";
import type { Page } from "../state/schema.ts";
import { resetChanges } from "../state/values.ts";
import { openKeybindsGuide, openSwitchesGuide } from "./guides.ts";
import { settingRow, type View } from "./row.ts";

export const pageName = (page: Page) => t(`nav.${page.key}`);

export function pageHead(title: string, text: string, ...actions: HTMLElement[]): HTMLElement {
  return h("header", { class: "page-head" }, h("div", {}, h("h1", {}, title), h("p", {}, text)), actions.length > 0 && h("div", { class: "page-actions" }, ...actions));
}

/** A heading with a card of rows under it. It is gone while all of its rows are. */
export function section(title: string, rows: readonly View[]): View {
  const element = h("section", { class: "section" }, title && h("h2", { class: "eyebrow" }, title), h("div", { class: "card rows" }, ...rows.map((view) => view.element)));
  return {
    element,
    sync: () => {
      for (const view of rows) view.sync();
      element.hidden = rows.every((view) => view.element.hidden);
    },
    close: () => rows.forEach((view) => view.close?.()),
  };
}

function toolCard(app: App, { name, id, glyph, text }: Card): View {
  const key = id.replace(/^Tools\//, "");
  const [tool] = each("tools", key);
  let working = false;
  const element = h(
    "button",
    {
      class: "card tool",
      attrs: { type: "button" },
      onclick: async () => {
        const why = tool?.blocked?.(app);
        if (!tool || why) return app.toast(why ?? t("app.actionFailed"), "E946");
        if (working) return;
        working = true;
        sync();
        try {
          await tool.run(app);
        } finally {
          working = false;
          sync();
        }
      },
    },
    h("span", { class: "tool-icon" }, icon(glyph, 18)),
    h("span", { class: "tool-text" }, h("span", { class: "tool-name" }, name), h("span", { class: "tool-about" }, text)),
  );
  const sync = () => {
    const why = tool?.blocked?.(app);
    element.setAttribute("aria-disabled", String(!tool || working || !!why));
    setTip(element, why);
  };
  return { element, sync };
}

/** Tools side by side. */
export function toolGrid(app: App, cards: readonly Card[]): View {
  const views = cards.map((card) => toolCard(app, card));
  return {
    element: h("div", { class: "cards" }, ...views.map((view) => view.element)),
    sync: () => views.forEach((view) => view.sync()),
  };
}

async function resetPage(app: App, page: Page): Promise<void> {
  if (!(await ask(page.key === "Customization" ? t("home.resetConfirm") : t("msg.resetTab")))) return;
  // Also the rows that are not there now: they come back with what the reset changes.
  app.edit(resetChanges(page.sections.flatMap((s) => s.rows)));
  app.toast(t("ui.tabReset", pageName(page)), "E777");
}

function settingsPage(app: App, page: Page): View {
  const above = each("above", page.key)
    .flat()
    .map((extra) => extra(app));
  const below = (title: string) => areas.flatMap((area) => area.below?.[`${page.key}/${title}`] ?? []).map((extra) => extra(app));
  const tools = pageTools(page);
  const sections = page.key === "Mods" ? [modManager(app, page, toolGrid(app, tools))] : page.sections.flatMap((own) => [section(t(`sec.${own.title}`), own.rows.map((row) => settingRow(app, row))), ...below(own.title)]);
  const reset = button({ text: page.key === "Customization" ? t("home.resetAppearance") : t("btn.resetTab"), glyph: "E777", look: "ghost", click: () => void resetPage(app, page) });
  const actions = each("actions", page.key).flatMap((make) => make(app));
  if (page.key === "System" || page.key === "Controls") {
    actions.push(button({ text: t("btn.controls").replace(/^\?\s*/, ""), glyph: "E765", click: () => openKeybindsGuide(app) }));
  }
  if (page.key === "System") actions.push(button({ text: t("btn.switches"), glyph: "E8FD", click: () => openSwitchesGuide(app) }));
  const parts = [...above, ...sections];
  if (tools.length && page.key !== "Mods") parts.push(toolsPage(app, page, tools));
  return {
    element: h("div", {}, pageHead(t(`page.${page.key}.title`), t(`page.${page.key}.sub`), ...actions, reset), ...parts.map((view) => view.element), page.key === "System" && h("p", { class: "credit" }, t("app.credit"))),
    sync: () => {
      reset.disabled = !app.settings.editable;
      for (const view of parts) view.sync();
    },
    close: () => parts.forEach((view) => view.close?.()),
  };
}

function pageTools(page: Page) {
  return allCards().filter((item) => item.page === page.key && item.id.startsWith("Tools/"));
}

function toolsPage(app: App, page: Page, tools: Card[]): View {
  // Keep the two reset actions together at the bottom of System.
  if (page.key === "System") {
    const reset = (card: Card) => Number(card.id.startsWith("Tools/Reset "));
    tools.sort((a, b) => reset(a) - reset(b));
  }
  const groups = Map.groupBy(tools, (card) => card.group);
  const status = page.key === "Shaders" ? h("div", { class: "shader-summary" }) : null;
  const grids = [...groups].map(([group, cards]) => ({ group, view: toolGrid(app, cards) }));
  return {
    element: h("div", page.key === "Tools" ? { class: "fit-tools" } : {}, status, ...grids.map(({ group, view }) => h("section", { class: "section" }, h("h2", { class: "eyebrow" }, group), view.element))),
    sync: () => {
      if (status) {
        const { cache, measured } = app.facts.known.playStatus ?? {};
        if (cache) {
          const metric = (label: string, bytes: number) => h("div", { class: "card panel" }, label, h("strong", {}, size(bytes)));
          status.replaceChildren(
            metric(t("manage.cache"), cache.shaders + cache.pipelines + cache.dstorage + cache.other),
            metric(t("nav.Shaders"), cache.shaders),
            metric(t("manage.pipelines"), cache.pipelines),
            metric("DirectStorage", cache.dstorage),
          );
        } else status.textContent = t(measured ? "ui.unknown" : "ui.cacheMeasuring");
      }
      grids.forEach(({ view }) => view.sync());
    },
  };
}

export function pageView(app: App, page: Page): View {
  if (page.key === "Play") return playHome(app, (cards) => toolGrid(app, cards));
  if (page.settings) return settingsPage(app, page);
  const parts = each("pages", page.key).map((make) => make(app));
  const tools = pageTools(page);
  if (page.key === "Saves") parts.push(saveManager(app, (cards) => toolGrid(app, cards), tools));
  else if (tools.length) parts.push(toolsPage(app, page, tools));
  const actions = each("actions", page.key).flatMap((make) => make(app));
  return {
    element: h("div", {}, pageHead(t(`page.${page.key}.title`), t(`page.${page.key}.sub`), ...actions), ...parts.map((view) => view.element)),
    sync: () => parts.forEach((view) => view.sync()),
    close: () => parts.forEach((view) => view.close?.()),
  };
}
