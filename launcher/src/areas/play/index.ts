import type { App } from "../../app.ts";
import { button } from "../../controls/button.ts";
import { item, itemList, panel } from "../../pages/parts.ts";
import type { View } from "../../pages/row.ts";
import { t } from "../../state/i18n.ts";
import type { Area } from "../area.ts";
import { tuneCard } from "../tune/card.ts";
import { startAssistant } from "./assistant.ts";
import { layoutLibrary } from "./library.ts";
import { phaseOf } from "./layout.ts";
import { startGamepad } from "./gamepad.ts";

/** Also what the search shows for it. */
export function quickSetup(app: App): View {
  const detect = button({ text: t("ui.detectBtn"), click: () => void app.job("hardware.detect") });
  const tune = tuneCard(app);
  return {
    element: panel(t("sec.Quick setup"), itemList(item({ glyph: "E81D", title: t("play.detect"), text: t("ui.detectDesc"), tone: "accent", end: [detect] }), tune.element)),
    sync: () => {
      detect.disabled = !app.settings.editable;
      tune.sync();
    },
    close: () => tune.close?.(),
  };
}

/** Counts the cache and the mods again when that can have changed: Update-Status and where jaxe.ps1 calls it. */
function watchFiles(app: App, signal: AbortSignal): void {
  const look = (again: boolean) => {
    if (app.settings.state !== "none") void app.run("play.look", { again });
  };
  let running = app.facts.known.game?.running ?? false;
  addEventListener("focus", () => look(false), { signal });
  phaseOf(app.facts, running);
  const facts = app.facts.subscribe((name) => {
    if (name !== "game") return;
    const before = running;
    running = app.facts.known.game?.running ?? false;
    phaseOf(app.facts, running);
    if (before && !running) look(false);
  });
  const jobs = app.jobs.subscribe((news) => {
    if (news.type === "ended" && news.name.startsWith("shaders.")) look(true);
  });
  signal.addEventListener("abort", () => (facts(), jobs()));
}

export const area: Area = {
  above: { Customization: [layoutLibrary] },
  cards: { Customization: layoutLibrary },
  start: (app, signal) => {
    startAssistant(app, signal);
    watchFiles(app, signal);
    startGamepad(app, signal);
  },
};
