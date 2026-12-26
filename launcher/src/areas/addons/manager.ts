import type { App } from "../../app.ts";
import { button } from "../../controls/button.ts";
import { h } from "../../dom.ts";
import { settingRow, type View } from "../../pages/row.ts";
import { t } from "../../state/i18n.ts";
import type { Page } from "../../state/schema.ts";
import { addCard } from "./add.ts";
import catalog from "../../../schema/addons.json" with { type: "json" };
import { findCard } from "./find.ts";
import { installedCard } from "./installed.ts";

let selected = "community";

export function modManager(app: App, page: Page, tools: View): View {
  const groups = page.sections.map(({ title, rows }) => {
    const community = title === "Community mods";
    const views = rows.map((row) => settingRow(app, row));
    const grid = h("div", { class: community ? "mod-grid" : "card rows" });
    for (const view of views) {
      if (community) view.element.classList.add("card");
      grid.append(view.element);
    }
    const group = h("div", {}, grid);
    if (community) {
      const terms = rows.map(({ key }) => {
        const mod = catalog.mods.find((entry) => entry.key === key);
        return [t(`lbl.${key}`), mod?.name, mod?.repo, mod?.pin?.name].join(" ").toLocaleLowerCase();
      });
      const search = h("input", {
        class: "text mod-search",
        attrs: { type: "search", placeholder: t("addons.find.search"), "aria-label": t("addons.find.search") },
        oninput: filter,
      });
      const none = h("p", { class: "addons-about", attrs: { hidden: true } }, t("addons.find.none"));
      function filter() {
        const query = search.value.trim().toLocaleLowerCase();
        let hits = 0;
        for (const [index, view] of views.entries()) {
          const description = view.element.querySelector(".row-hint")?.textContent ?? "";
          const match = terms[index]!.includes(query) || description.toLocaleLowerCase().includes(query);
          view.element.classList.toggle("filtered-out", !match);
          if (match && !view.element.hidden) hits++;
        }
        none.hidden = hits > 0;
      }
      group.prepend(search, none);
    }
    return { key: community ? "community" : title, label: t(`sec.${title}`), views, group };
  });
  const panels = [
    ...groups.filter(({ key }) => key === "community"),
    { key: "installed", label: t("addons.own.title"), views: [installedCard(app), addCard(app)], group: h("div", {}) },
    { key: "find", label: t("addons.find.title"), views: [findCard(app)], group: h("div", {}) },
    { key: "addons", label: t("manage.addons"), views: [tools], group: h("div", {}) },
    ...groups.filter(({ key }) => key !== "community"),
  ];
  const bar = h("div", { class: "mod-tabs", attrs: { role: "group", "aria-label": t("nav.Mods") } });
  const controls = panels.map(({ key, label, views, group }) => {
    if (!group.childElementCount) group.append(...views.map((view) => view.element));
    const control = button({ text: label, look: "ghost", class: "addons-kind", click: () => select(key) });
    bar.append(control);
    return { key, group, control };
  });
  function select(key: string) {
    selected = key;
    for (const item of controls) {
      item.group.hidden = item.key !== key;
      item.control.setAttribute("aria-pressed", String(item.key === key));
    }
  }
  select(selected);
  const views = panels.flatMap((panel) => panel.views);
  return {
    element: h("div", { class: "mod-manager" }, bar, ...panels.map(({ group }) => group)),
    sync: () => views.forEach((view) => view.sync()),
    close: () => views.forEach((view) => view.close?.()),
  };
}
