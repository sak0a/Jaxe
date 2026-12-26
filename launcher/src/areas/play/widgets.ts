import type { App } from "../../app.ts";
import { button } from "../../controls/button.ts";
import { h } from "../../dom.ts";
import { actionRow, panel } from "../../pages/parts.ts";
import type { View } from "../../pages/row.ts";
import { allCards, type Card } from "../../state/entries.ts";
import { t } from "../../state/i18n.ts";
import { hardwareCard } from "../hardware/card.ts";
import { componentView, tileName } from "./components.ts";
import { everydaySection } from "./everyday.ts";
import { folderCard } from "./folder.ts";
import { quickSetup } from "./index.ts";
import { fieldsOf, labels, type Phase, type Tile } from "./layout.ts";
import { profileSection } from "./profiles.ts";
import { sessionCard } from "./session.ts";
import { setupsCard } from "./setups.ts";
import { clock, size } from "./texts.ts";

export type Grid = (cards: Card[]) => View;
const actions = {
  benchmarks: ["Start Benchmark Preset", "Benchmark History"],
  launch: ["Preview Launch", "Resume Previous Launch", "Copy Launch Info"],
  diagnostics: ["Send Feedback", "Open Logs", "Save Logs", "Tester Key"],
};

function banner(app: App, phase: Phase, tile: Tile, issue: boolean): View {
  const title = h("h2");
  const extra = h("p");
  const about = h("div", { class: "home-context" });
  const element = h("section", { class: "card home-banner" }, title, extra, about);
  return {
    element,
    sync() {
      const { gameFolder, game, playStatus, playProfile } = app.facts.known;
      const folder = gameFolder?.path.split(/[\\/]/).filter(Boolean).at(-1);
      title.textContent = phase === "playing" ? t("ui.runTitle") : phase === "after" ? t("home.finished") :
        issue ? t("ui.setup") : folder || t("ui.ready");
      extra.textContent = phase === "playing" && game?.since ? t("ui.runSub", clock(game.since)) :
        [playStatus?.saves || t("home.defaultSave"), playStatus && t("home.modCount", playStatus.dll + playStatus.luau)].filter(Boolean).join("  ·  ");
      extra.hidden = tile.density === "compact";
      about.hidden = tile.density !== "detailed";
      about.textContent = [playProfile?.picked, gameFolder?.exe, gameFolder?.path].filter(Boolean).join("  ·  ");
    },
  };
}

function statusCard(app: App, tile: Tile): View {
  const mods = tile.id === "mods";
  const value = h("strong", { class: "play-stat" });
  const detail = h("p", { class: "home-context" });
  const open = button({ text: t(mods ? "nav.Mods" : "nav.Shaders"), glyph: mods ? "E74C" : "E7B8", click: () => app.show(mods ? "Mods" : "Shaders") });
  const shortcuts = actionRow(open, mods && tile.density === "detailed" && button({ text: t("tool.Mod Order"), click: () => app.tool("Mod Order") }),
    mods && tile.density === "detailed" && button({ text: t("tool.Open Mods Folder"), click: () => app.tool("Open Mods Folder") }));
  return {
    element: panel(tileName(tile), value, detail, shortcuts),
    sync() {
      const status = app.facts.known.playStatus;
      const cache = status?.cache;
      detail.hidden = tile.density === "compact";
      if (mods) {
        value.textContent = status ? t("home.modCount", status.dll + status.luau) : "–";
        detail.textContent = status ? [t("home.modSplit", status.dll, status.luau), status.modsOff && t("ui.statusModsOff"),
          status.menuOff && t("ui.statusMenuOff")].filter(Boolean).join(" · ") : "";
      } else {
        value.textContent = cache ? size(cache.shaders + cache.pipelines + cache.dstorage + cache.other) :
          t(status?.measured ? "ui.unknown" : "ui.cacheMeasuring");
        detail.textContent = cache ? [t("ui.cacheShaders", size(cache.shaders)),
          tile.density === "detailed" && t("ui.cacheDetails", size(cache.pipelines), size(cache.dstorage), size(cache.other))].filter(Boolean).join(" · ") : "";
      }
    },
  };
}

export function widgets(app: App, grid: Grid) {
  const tools = new Map(allCards().map((card) => [card.id, card]));
  return (tile: Tile, phase: Phase, missing: boolean, editing: boolean): View => {
    if (tile.component) return componentView(app, tile.component, editing);
    const { id } = tile;
    switch (id) {
      default: throw new Error("Missing component definition");
      case "banner": return banner(app, phase, tile, missing);
      case "session": return sessionCard(app, fieldsOf(tile));
      case "everyday": return everydaySection(app, fieldsOf(tile));
      case "folder": return folderCard(app);
      case "hardware": return hardwareCard(app);
      case "profiles": return profileSection(app);
      case "quick": return quickSetup(app);
      case "setups": return setupsCard(app, tile.density === "compact");
      case "mods":
      case "cache": return statusCard(app, tile);
      case "launch":
      case "benchmarks":
      case "diagnostics": {
        const view = grid(actions[id].map((name) => tools.get("Tools/" + name)!));
        return { ...view, element: h("section", { class: "section" }, h("h2", { class: "eyebrow" }, t(labels[id])), view.element) };
      }
    }
  };
}
