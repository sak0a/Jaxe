import type { App } from "../../app.ts";
import { toggle } from "../../controls/toggle.ts";
import { h, newId } from "../../dom.ts";
import { panel } from "../../pages/parts.ts";
import type { View } from "../../pages/row.ts";
import { say, t } from "../../state/i18n.ts";
import { labels, metrics, validMod, type Component, type Metric, type Tile } from "./layout.ts";

export const tileName = (tile: Tile) => tile.component?.title ?? t(labels[tile.id as keyof typeof labels]);

// Resolve names against the launcher's switchable list each time. Runtime file IDs never travel with a layout.
export function switchable(app: App) {
  const installed = app.facts.known.addons?.installed;
  if (!installed || installed.broken) return [];
  const allowed = installed.mods.filter((mod) => mod.on !== null && validMod(mod.name));
  const names = new Map<string, number>();
  for (const { name } of allowed) names.set(name.toLowerCase(), (names.get(name.toLowerCase()) ?? 0) + 1);
  return allowed.filter(({ name }) => names.get(name.toLowerCase()) === 1);
}

function cachedVersion(app: App) {
  try { return app.preview ? undefined : localStorage.getItem("bunt.vise.lastRelease"); }
  catch { return undefined; }
}

function value(app: App, field: Metric, cached: string | null | undefined): string {
  const { playStatus, playProfile, lastSession, addons } = app.facts.known;
  const session = lastSession?.session;
  switch (field) {
    case "profile": return playStatus ? playStatus.saves || t("home.defaultSave") : "–";
    case "viseInstalled": return addons?.viseInstalled || "–";
    case "viseLatest": return addons?.viseLatest || cached || t("home.notChecked");
    case "gpu": return playProfile?.picked || "–";
    case "mods": return playStatus ? String(playStatus.dll + playStatus.luau) : "–";
    case "played": return session ? t("ui.runMin", session.minutes) : "–";
    case "hitches":
    case "freezes": return String(session?.[field] ?? "–");
    default: {
      const rate = session?.[field];
      return rate == null ? "–" : t("play.fps", rate);
    }
  }
}

function info(app: App, title: string, fields: Metric[]): View {
  const cached = fields.includes("viseLatest") ? cachedVersion(app) : undefined;
  const cells = fields.map((field) => {
    const number = h("dd", { class: "play-stat" });
    return { field, number, item: h("div", {}, h("dt", {}, t(metrics[field])), number) };
  });
  return {
    element: panel(title, h("dl", { class: "play-stats home-metrics" }, ...cells.map((cell) => cell.item))),
    sync() {
      for (const { field, number } of cells) {
        const next = value(app, field, cached);
        if (number.textContent !== next) number.textContent = next;
      }
    },
  };
}

function graph(app: App, title: string): View {
  const plot = h("div", { class: "home-plot" });
  const caption = h("p", { class: "home-context" });
  let previous: unknown = undefined;
  return {
    element: panel(title, plot, caption),
    sync() {
      const session = app.facts.known.lastSession?.session;
      if (previous === session) return;
      previous = session;
      const series = session?.samples ?? [];
      plot.replaceChildren();
      plot.hidden = !series.length;
      if (!session || !series.length) { caption.textContent = t("ui.lsNone"); return; }
      const top = Math.max(1, ...series);
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      const line = document.createElementNS(svg.namespaceURI, "polyline");
      svg.setAttribute("viewBox", "0 0 100 100");
      svg.setAttribute("preserveAspectRatio", "none");
      svg.setAttribute("aria-hidden", "true");
      const points = series.length === 1 ? [series[0]!, series[0]!] : series;
      line.setAttribute("points", points.map((fps, i) => (100 * i / (points.length - 1)) + "," + (97 - 94 * fps / top)).join(" "));
      line.setAttribute("vector-effect", "non-scaling-stroke");
      svg.append(line);
      plot.append(svg);
      caption.textContent = t("home.graphCaption", session.avg, session.peak ?? top, session.minutes);
    },
  };
}

function modSwitch(app: App, component: Extract<Component, { kind: "toggle" }>, editing: boolean): View {
  const label = newId("play-mod");
  const desc = newId("play-rule");
  const target = () => switchable(app).find((mod) => mod.name.toLowerCase() === component.mod.toLowerCase());
  const blocked = () => editing || !!app.facts.known.game?.running;
  const reason = h("p", { class: "home-context", attrs: { id: desc } });
  let busy = false;
  const control = toggle({
    key: "Mods", choices: ["Off", "On"], labelledBy: label, describedBy: desc,
    pick: async (choice) => {
      const mod = target();
      if (!mod || busy || blocked()) return;
      busy = true;
      control.enable(false);
      try { await app.run("addons.switchMod", { id: mod.id, on: choice === "On" }); }
      finally { busy = false; sync(); }
    },
  });
  function sync() {
    const mod = target();
    control.show(mod?.on ? "On" : "Off", []);
    control.enable(!blocked() && !!mod && !busy);
    reason.textContent = !mod ? t("home.noMod") : app.facts.known.game?.running ? t("home.gameBusy") :
      mod.why ? say(mod.why) : app.facts.known.playStatus?.modsOff ? t("ui.statusModsOff") : t("home.nextStart");
  }
  return {
    element: panel(component.title, h("div", { class: "home-mod" },
      h("strong", { attrs: { id: label } }, component.mod), control.element), reason),
    sync,
  };
}

export function componentView(app: App, component: Component, editing: boolean): View {
  switch (component.kind) {
    case "info": return info(app, component.title, component.fields);
    case "graph": return graph(app, component.title);
    case "toggle": return modSwitch(app, component, editing);
  }
}
