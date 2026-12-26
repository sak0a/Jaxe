import type { App } from "../../app.ts";
import { button } from "../../controls/button.ts";
import { h } from "../../dom.ts";
import { icon } from "../../icons/index.ts";
import { note } from "../../pages/parts.ts";
import type { View } from "../../pages/row.ts";
import { t } from "../../state/i18n.ts";
import { assistantLink, previewProposal } from "./assistant.ts";
import { drafts, Editor, editorBar, editorPanel, layoutPicker, makeMovable } from "./editor.ts";
import { draggable, positionBoard } from "./placement.ts";
import { resizeGrip } from "./resize.ts";
import { tileName } from "./components.ts";
import { folderCard } from "./folder.ts";
import { chooseLayout, loadLayout, makeTile, phaseOf, tilesFor, visibility, visibleIn, type HomeLayout, type Tile } from "./layout.ts";
import { layoutName, nameLayout, persist } from "./share.ts";
import { widgets, type Grid } from "./widgets.ts";

const setup = [makeTile("folder", "half", "detailed"), makeTile("hardware", "half", "detailed"),
  makeTile("profiles", "full", "detailed"), makeTile("quick", "full", "detailed")];

export function playHome(app: App, grid: Grid): View {
  const element = h("div", { class: "play-home" });
  const create = widgets(app, grid);
  const link = assistantLink(app);
  let layout = loadLayout(app.preview);
  let editor = drafts.get(app.facts);
  let configuring = false;
  let views: View[] = [];
  let previous = "";
  let stopPlacement = () => {};

  function context() {
    const { game, gameFolder, lastSession, playProfile, hardware, rebar } = app.facts.known;
    const phase = phaseOf(app.facts, !!game?.running);
    const missing = (gameFolder && gameFolder.state !== "ok") || (game && game.folder !== "ok") || false;
    const issue = missing || !!playProfile?.low || !!hardware?.ramNotice || rebar?.tone === "warn" || (lastSession?.session?.freezes ?? 0) > 2;
    return { phase, missing, issue, key: [phase, missing, issue].join("/") };
  }

  function closeViews() {
    stopPlacement();
    for (const view of views) view.close?.();
    views = [];
  }

  function finish(next?: HomeLayout) {
    if (next) {
      layout = next;
      persist(app, layout, editor?.proposal);
    }
    drafts.delete(app.facts);
    editor = undefined;
    draw("edit");
  }

  function header() {
    const actions = h("div", { class: "page-actions" });
    const main = (text: string, glyph: string, click: () => void, key: string, accent = false) => {
      const control = button({ text, glyph, click, look: accent ? "accent" : "normal" });
      control.dataset.editor = key;
      actions.append(control);
      return control;
    };
    if (editor) {
      main(t("home.undo"), "E7A7", () => { editor?.undo(); draw("undo"); }, "undo").disabled = !editor.history.length;
      main(t("fb.cancel"), "E711", () => finish(), "cancel");
      main(t("home.saveAs"), "E8C8", async () => {
        if (!editor) return;
        const copy = await nameLayout(layout, editor.tiles, "copy");
        if (copy && element.isConnected) finish(copy);
      }, "saveAs");
      main(t("home.save"), "E74E", () => finish(editor?.state.layout), "save", true);
    } else if (configuring) {
      main(t("home.back"), "E7F4", () => { configuring = false; draw("setup"); }, "back");
    } else {
      main(t("home.setup"), "E713", () => { configuring = true; draw("back"); }, "setup");
      main(t("home.edit"), "E70F", () => {
        editor = new Editor(layout);
        drafts.set(app.facts, editor);
        draw("preset");
      }, "edit");
    }
    const title = configuring ? t("home.setup") : t("page.Play.title");
    const heading = h("div", {}, h("h1", {}, title));
    if (editor) {
      const name = editor.state.layout.active;
      heading.append(h("p", {}, editor.proposal ? t("home.aiEditing", name ?? "") : name ? t("home.editing", name) : t("home.instructions")));
    } else if (configuring) heading.append(h("p", {}, t("home.setupAbout")));
    else {
      const picker = layoutPicker(layout, "switch", (key) => {
        layout = chooseLayout(layout, key);
        persist(app, layout);
        draw("switch");
      });
      picker.title = t("home.active", layoutName(layout));
      heading.append(h("label", { class: "layout-quick" }, t("home.layout"), picker));
    }
    return h("header", { class: "page-head" }, heading, actions);
  }

  function draw(focus?: string) {
    const oldPanel = editor?.panel ? element.querySelector<HTMLElement>(".home-inspector") : null;
    const scroll = oldPanel?.scrollTop ?? 0;
    closeViews();
    const real = context();
    previous = real.key;
    const preview = editor?.preview ?? "all";
    const phase = preview === "all" || preview === "issue" ? real.phase : preview;
    const issue = editor ? preview === "issue" : real.issue;
    const editing = editor;
    const tiles = editing ? editing.tiles : configuring ? setup : tilesFor(layout);
    const board = h("div", { class: "home-board", attrs: { "data-layout": editing ? "editor" : layout.preset } });
    if (editing) board.dataset.movement = editing.movement;
    const body = h("div", { class: editing ? "home-body editing" : "home-body" }, board);
    const children = [header()];
    if (editing) children.push(editorBar(editing, draw));
    const suggestion = link.proposal;
    if (suggestion && !editor && !configuring) {
      const review = previewProposal(layout, suggestion);
      const message = review ? t(review.conflict ? "home.aiConflict" : review.replace ? "home.aiEdit" : "home.aiCreate", layoutName(review.layout)) : t("home.aiFailed");
      const bar = h("div", { class: "card ai-review" }, icon("E728", 20), h("p", {}, message));
      if (review) bar.append(button({ text: t("home.aiReview"), look: "accent", click: () => {
        editor = new Editor(review.layout);
        editor.proposal = suggestion.id;
        drafts.set(app.facts, editor);
        draw("preview");
        element.closest("main")?.scrollTo(0, 0);
      } }));
      bar.append(button({ text: t("home.aiDismiss"), look: "ghost", click: () => link.sync?.(undefined, suggestion.id) }));
      children.push(bar);
    }
    // Never let an empty preset, a condition or a compact card hide the repair path.
    if (real.missing) {
      const folder = folderCard(app);
      views.push(folder);
      children.push(folder.element);
    }
    const visible = tiles.filter((tile) =>
      !(real.missing && tile.id === "folder" && !editing) &&
      ((editing && preview === "all") || visibleIn(tile, phase, issue)));
    if (editing && !visible.some((tile) => tile.id === editing.state.selected)) editing.state.selected = visible[0]?.id;
    const renderTile = (tile: Tile) => {
      const view = create(tile, phase, real.missing, !!editing);
      const selected = editing?.state.selected === tile.id;
      const surface = h("div", { class: "home-surface", attrs: { inert: !!editing } }, view.element);
      const wrapper = h("div", {
        class: "home-tile",
        attrs: { "data-home": tile.id, "data-size": tile.size, "data-density": tile.density, "data-selected": selected },
      });
      if (tile.width) {
        wrapper.classList.add("home-sized");
        wrapper.style.setProperty("--tile-width", String(tile.width / 1000));
      }
      if (tile.height) {
        wrapper.classList.add("home-tall");
        wrapper.style.minHeight = tile.height + "px";
      }
      if (editing) {
        const name = tileName(tile);
        const select = h("button", {
          class: "home-grip", attrs: { type: "button", "aria-pressed": String(selected), "aria-label": name,
            "data-editor": selected ? "tile" : undefined },
        }, h("span", { class: "home-handle", attrs: { "aria-hidden": true } }, "⠿"), name,
          tile.when !== "always" && h("small", {}, t(visibility[tile.when])));
        const pencil = button({ label: t("home.options") + " · " + name, glyph: "E70F", look: "ghost", class: "home-pencil square", click: () => {
          editing.state.selected = tile.id;
          editing.panel = "options";
          draw(tile.component ? "componentName" : "size");
        } });
        wrapper.append(select, pencil);
        if (selected) wrapper.append(resizeGrip(wrapper, tile, editing.movement, (patch) => {
          editing.patch(patch);
          draw("resize");
        }));
        const selectTile = () => {
          editing.panel = selected && !editing.panel ? "options" : undefined;
          editing.state.selected = tile.id;
          draw("tile");
        };
        if (editing.movement === "rows") {
          makeMovable(wrapper, tile.id, selectTile, (to) => {
            editing.panel = undefined;
            editing.move(tile.id, to);
            draw("tile");
          });
        } else {
          draggable(wrapper, editing.movement, selectTile, (point) => {
            editing.panel = undefined;
            editing.place(tile.id, point);
            draw("tile");
          });
        }
      }
      wrapper.append(surface);
      board.append(wrapper);
      views.push({
        element: wrapper,
        sync: () => {
          view.sync();
          wrapper.hidden = !editing && view.element.hidden;
        },
        close: () => view.close?.(),
      });
    };
    visible.forEach(renderTile);
    if (!visible.length && (!real.missing || editing)) board.append(note(t(editing ? "home.noVisible" : "home.empty")));
    if (editing) body.append(editorPanel(editing, draw, app));
    element.replaceChildren(...children, body);
    for (const view of views) view.sync();
    stopPlacement = positionBoard(board, visible);
    if (focus) {
      const target = element.querySelector<HTMLElement>('[data-editor="' + focus + '"]:not(:disabled)') ??
        element.querySelector<HTMLElement>('[data-editor="tile"],[data-editor="edit"]');
      const inspector = target?.closest<HTMLElement>(".home-inspector");
      if (inspector && oldPanel) inspector.scrollTop = scroll;
      target?.focus({ preventScroll: true });
      if (focus === "tile") target?.closest(".home-tile")?.scrollIntoView({ block: "nearest" });
      else if (["preset", "edit", "setup", "back"].includes(focus)) element.closest("main")?.scrollTo(0, 0);
    }
  }

  const showProposal = () => { if (!editor && !configuring) draw(); };
  link.notify = showProposal;
  draw();
  return {
    element,
    sync() {
      if (previous !== context().key) draw();
      else for (const view of views) view.sync();
    },
    close() {
      if (link.notify === showProposal) link.notify = undefined;
      closeViews();
    },
  };
}
