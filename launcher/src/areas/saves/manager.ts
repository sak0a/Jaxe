import type { App } from "../../app.ts";
import { button } from "../../controls/button.ts";
import { h } from "../../dom.ts";
import { chip, note, panel } from "../../pages/parts.ts";
import type { View } from "../../pages/row.ts";
import type { Card } from "../../state/entries.ts";
import { t } from "../../state/i18n.ts";
import { profileForm, type Profiles } from "./profiles.ts";
import { sourceCards, type Sources } from "./sources.ts";

export function saveManager(app: App, grid: (cards: Card[]) => View, tools: Card[]): View {
  const tabs = [t("manage.profiles"), t("manage.backups"), t("manage.import"), t("manage.presets")];
  const imports = grid(tools.filter(({ id }) => id.startsWith("Tools/Import")));
  const presets = grid(tools.filter(({ id }) => id === "Tools/Load Save Preset"));
  const body = h("div", { class: "save-content" });
  const controls = tabs.map((text, index) => button({
    text, look: "ghost", class: "addons-kind", click: () => void show(index),
  }));
  const bar = h("div", { class: "mod-tabs", attrs: { role: "group", "aria-label": t("nav.Saves") } }, ...controls);
  let generation = 0;
  async function show(index: number) {
    const current = ++generation;
    controls.forEach((control, i) => control.setAttribute("aria-pressed", String(i === index)));
    if (index >= 2) return body.replaceChildren(index === 2 ? imports.element : presets.element);
    body.replaceChildren(note(t("manage.loading")));
    const refresh = () => {
      if (current === generation) void show(index);
    };
    if (index === 0) {
      const known = await app.run<Profiles>("saves.profiles");
      if (current !== generation) return;
      if (!known) return body.replaceChildren(note(t("app.actionFailed"), "warn"));
      const active = known.profiles.find(({ id }) => id === known.active);
      const form = profileForm(app, known, refresh);
      body.replaceChildren(panel(t("tool.Save Profiles"),
        h("div", { class: "profile-actions" },
          active && chip(t("saves.nowActive", active.name), "good"),
          button({ text: t("save.Select"), look: "accent", click: form.select })),
        form.body));
    } else {
      const found = await app.run<Sources>("saves.sources", { restore: true });
      if (current !== generation) return;
      if (!found) return body.replaceChildren(note(t("app.actionFailed"), "warn"));
      let working = false;
      const cards = sourceCards(found, async (item) => {
        if (working || current !== generation) return;
        working = true;
        await app.job("saves.import", { list: found.list, item });
        refresh();
      });
      body.replaceChildren(h("h2", { class: "eyebrow" }, t("tool.Restore Save Backup")),
        cards.length ? h("div", { class: "cards" }, ...cards) : note(t("save.noBackup")));
    }
  }
  void show(0);
  return {
    element: h("div", { class: "mod-manager" }, bar, body),
    sync: () => { imports.sync(); presets.sync(); },
    close: () => { generation++; },
  };
}
