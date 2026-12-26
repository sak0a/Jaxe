import type { App } from "../../app.ts";
import { openDialog } from "../../controls/dialog.ts";
import { h } from "../../dom.ts";
import { t } from "../../state/i18n.ts";
import { assistantLink } from "./assistant.ts";
import { exportLayout, importLayout, maxShareBytes, nameTaken, presets, saveLayout, saveNamed, tilesFor, validName,
  type HomeLayout, type Tile } from "./layout.ts";

export const layoutName = (layout: HomeLayout) => layout.active ?? t(presets[layout.preset]);

export function persist(app: App, layout: HomeLayout, reviewed?: string): void {
  const ok = saveLayout(app.preview, layout);
  assistantLink(app).sync?.(layout, ok ? reviewed : undefined);
  app.toast(t(ok ? "home.saved" : "home.temporary"), ok ? "E73E" : "E7BA");
}

export async function nameLayout(layout: HomeLayout, tiles: Tile[], mode: "copy" | "rename" | "import", initial = "") {
  const rename = mode === "rename" ? layout.active : undefined;
  const taken = (value: string) => nameTaken(layout, value, rename) ||
    Object.values(presets).some((key) => t(key).toLowerCase() === value.toLowerCase());
  const title = mode === "rename" ? t("home.rename") : mode === "import" ? t("home.import") : t("home.saveAs");
  const hint = h("p", { class: "home-context", attrs: { role: "status" } });
  const input = h("input", {
    class: "text", attrs: { type: "text", maxlength: 60, autofocus: true, autocomplete: "off", "aria-label": t("home.name") },
    onfocus: () => input.select(), oninput: validate,
    onkeydown: (e) => {
      if (e.key === "Enter" && !e.isComposing) {
        e.preventDefault();
        confirm()?.click();
      }
    },
  });
  const confirm = () => input.closest("dialog")?.querySelector<HTMLButtonElement>(".dialog-foot .accent");
  function validate() {
    const name = input.value.trim();
    const duplicate = taken(name);
    const valid = validName(name) && !duplicate;
    const save = confirm();
    if (save) save.disabled = !valid;
    hint.textContent = duplicate ? t("home.duplicate") : !valid && input.value ? t("home.badName") :
      mode === "import" ? t("home.importHint", tiles.length) : t("home.nameHint");
  }
  input.value = initial;
  for (let n = 2; initial && taken(input.value); n++) input.value = initial.slice(0, 52).trim() + " (" + n + ")";
  const components = tiles.flatMap(({component}) => component ? [component] : []);
  const details = mode === "import" && components.length > 0 && h("div", { class: "home-import" },
    ...components.map((entry) => h("p", {}, entry.title, " · ", entry.kind === "toggle" ? t("home.modSwitch") + " (" + entry.mod + ")" :
      t(entry.kind === "info" ? "home.customInfo" : "home.graph"))),
    components.some((entry) => entry.kind === "toggle") && h("p", { class: "home-context" }, t("home.switchHint")));
  const answer = openDialog({ title, width: 460,
    body: h("div", { class: "layout-name" }, h("label", {}, t("home.name"), input), hint, details),
    buttons: [{ text: t("fb.cancel") }, { text: mode === "import" ? t("portable.in") : t("slot.Save"), look: "accent" }],
  });
  validate();
  if (await answer !== 1) return;
  const name = input.value.trim();
  if (validName(name) && !taken(name)) return saveNamed(layout, name, tiles, rename);
}

// The preview app uses the same native picker as the installed app. Browser previews use a local file input.
export async function readLayout(app: App, receive: (text: string) => void): Promise<void> {
  const failed = () => app.toast(t("home.invalidFile"), "E7BA");
  if ("__TAURI_INTERNALS__" in window) {
    try {
      const { invoke } = await import("@tauri-apps/api/core");
      const data = await invoke<string | null>("import_play_layout");
      if (data !== null) receive(data);
    } catch { failed(); }
    return;
  }
  const input = h("input", { attrs: { type: "file", accept: ".json" }, onchange: async () => {
    const file = input.files?.[0];
    if (!file) return;
    if (file.size > maxShareBytes) return failed();
    try { receive(await file.text()); } catch { failed(); }
  } });
  input.click();
}

export async function importNamed(app: App, layout: HomeLayout, raw: string) {
  const entry = importLayout(raw);
  if (!entry) {
    app.toast(t("home.invalidFile"), "E7BA");
    return;
  }
  return nameLayout(layout, entry.tiles, "import", entry.name);
}

export async function sendLayout(app: App, layout: HomeLayout): Promise<void> {
  try {
    const name = layoutName(layout);
    const text = exportLayout(name, tilesFor(layout));
    if ("__TAURI_INTERNALS__" in window) {
      const { invoke } = await import("@tauri-apps/api/core");
      if (!await invoke<boolean>("export_play_layout", { text })) return;
    } else {
      const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
      const link = h("a", { attrs: { href: url, download: "BUNT Play - " + name.replace(/[^\p{L}\p{N} _-]/gu, "_") + ".json" } });
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    }
    app.toast(t("home.exported"), "E73E");
  } catch { app.toast(t("home.exportFailed"), "E7BA"); }
}
