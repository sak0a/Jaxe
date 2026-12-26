import assert from "node:assert/strict";
import { test } from "node:test";
import "./dom.mjs";
import { chooseLayout, defaults, exportLayout, fieldsOf, ids, importLayout, loadLayout, makeTile, nameTaken,
  parseLayout, phaseOf, presets, removeActive, saveLayout, saveNamed, selection,
  starter, tilesFor, visibleIn } from "../src/areas/play/layout.ts";
const { Editor } = await import("../src/areas/play/editor.ts");
const { sessionCard } = await import("../src/areas/play/session.ts");

const stored = (layout) => JSON.stringify({ version: 1, ...layout });

test("every starter is independent, contains unique sections and can be saved as Custom", () => {
  for (const preset of Object.keys(presets)) {
    const list = starter(preset);
    assert.ok(list.length);
    assert.equal(new Set(list.map((tile) => tile.id)).size, list.length);
    const layout = { preset, custom: list };
    assert.deepEqual(parseLayout(stored(layout)), layout);
    list.pop();
    assert.equal(starter(preset).length, list.length + 1);
  }
  const all = { preset: "custom", custom: ids.map((id) => makeTile(id)) };
  assert.deepEqual(parseLayout(stored(all)), all);
});

test("editing a preset copies it, undo restores the prior selection and switching presets keeps Custom", () => {
  const saved = defaults();
  const edit = new Editor(saved);
  edit.move("session", "banner");
  edit.patch({ size: "full", density: "detailed", fields: ["avg", "freezes"] });
  const result = edit.state.layout;
  assert.equal(result.preset, "custom");
  assert.equal(edit.tiles[0].id, "session");
  assert.deepEqual(fieldsOf(edit.tiles[0]), ["avg", "freezes"]);
  edit.change({ ...result, preset: "minimal" });
  assert.deepEqual(edit.tiles, starter("minimal"));
  edit.change({ ...edit.state.layout, preset: "custom" });
  assert.deepEqual(edit.tiles, result.custom);
  for (let i = 0; i < 3; i++) edit.undo();
  assert.equal(edit.state.selected, "session");
  assert.equal(edit.tiles[0].size, "half");
  edit.undo();
  assert.deepEqual(edit.state.layout, saved);
  assert.deepEqual(saved, defaults());
  assert.deepEqual(edit.tiles, tilesFor(defaults()));
});

test("a broken preference cannot prevent Play from opening and an empty layout is valid", () => {
  const tile = makeTile("session");
  const empty = { preset: "custom", custom: [] };
  assert.deepEqual(parseLayout(stored(empty)), empty);
  for (const raw of [null, "{", stored({ ...empty, version: 10 }), stored({ ...empty, preset: "__proto__" }),
    ...[[null], [tile, tile], [{ ...tile, id: "unknown" }], [{ ...tile, size: "constructor" }],
      [{ ...tile, when: "sometimes" }], [{ ...tile, fields: ["avg", "avg"] }],
      [{ ...tile, fields: ["Resolution"] }], [{ ...tile, fields: [] }]].map((custom) => stored({ ...empty, custom }))]) {
    assert.deepEqual(parseLayout(raw), defaults());
  }
});

test("layout changes survive a storage failure for this window and preview stays separate", () => {
  const storage = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis, "localStorage", { configurable: true, get() { throw new Error("unavailable"); } });
  try {
    assert.deepEqual(loadLayout(true), defaults());
    const layout = { ...defaults(), preset: "performance" };
    assert.equal(saveLayout(true, layout), false);
    assert.deepEqual(loadLayout(true), layout);
    assert.deepEqual(loadLayout(false), defaults());
  } finally {
    if (storage) Object.defineProperty(globalThis, "localStorage", storage);
    else delete globalThis.localStorage;
  }
});

test("the after-play view starts only on game exit and warnings are independent", () => {
  const store = {};
  const session = starter("minimal").find((tile) => tile.id === "session");
  const warning = makeTile("diagnostics", "full", "compact", "issue");
  assert.equal(visibleIn(session, phaseOf(store, false), false), false);
  assert.equal(visibleIn(session, phaseOf(store, true), true), false);
  assert.equal(visibleIn(session, phaseOf(store, false), false), true);
  assert.equal(visibleIn(warning, phaseOf(store, false), false), false);
  assert.equal(visibleIn(warning, phaseOf(store, false), true), true);
  assert.equal(phaseOf(store, true), "playing");
  assert.equal(phaseOf({}, false), "ready");
});

test("a custom last session shows only selected measurements and leaves missing data unknown", () => {
  const session = { when: "2026-12-24T18:30:00", minutes: 41, avg: 76, busy: null, hitches: null, freezes: 3 };
  const app = { facts: { known: { lastSession: { session } } } };
  const view = sessionCard(app, ["hitches", "freezes"]);
  view.sync();
  const values = view.element.all(({ tag, className }) => tag === "dd" && className.startsWith("play-stat") && className !== "play-stat-about");
  assert.deepEqual(values.map((value) => value.text), ["–", "3"]);
  assert.ok(values[1].className.includes("warn"));
});

test("the old Custom slot and named layouts survive switching, editing a copy, renaming and removing", () => {
  const prior = { preset: "custom", custom: [makeTile("folder")] };
  const migrated = parseLayout(stored(prior));
  const first = saveNamed(migrated, "After play", starter("minimal"));
  const both = saveNamed(first, "Mods", starter("modder"));
  const loaded = parseLayout(stored(both));
  assert.deepEqual(loaded, both);
  assert.deepEqual(tilesFor(chooseLayout(loaded, "custom")), prior.custom);
  assert.deepEqual(tilesFor(chooseLayout(loaded, "standard")), starter("standard"));
  assert.deepEqual(tilesFor(chooseLayout(loaded, selection(first))), starter("minimal"));
  const edit = new Editor(loaded);
  edit.patch({ size: "third" });
  assert.notDeepEqual(edit.tiles, starter("modder"));
  const copy = saveNamed(edit.original, "My changes", edit.tiles);
  assert.deepEqual(tilesFor(chooseLayout(copy, selection(both))), starter("modder"));
  const renamed = saveNamed(copy, "Tweaks", tilesFor(copy), "My changes");
  assert.deepEqual(renamed.saved.map(({ name }) => name), ["After play", "Mods", "Tweaks"]);
  assert.deepEqual(tilesFor(renamed), edit.tiles);
  assert.deepEqual(removeActive(renamed).saved, both.saved);
  assert.equal(removeActive(renamed).preset, "standard");
  assert.deepEqual(loaded, both);
});

test("layout names cannot overwrite other entries, even with case or Unicode spelling differences", () => {
  const saved = saveNamed(defaults(), "Café", starter("minimal"));
  for (const name of ["CAFÉ", "Cafe\u0301"]) assert.ok(nameTaken(saved, name));
  for (const name of ["", " ", " CAFÉ", "café", "Night\nrun", "\u200b", "A".repeat(61)]) {
    assert.equal(saveNamed(saved, name, []), saved);
  }
  const recovered = parseLayout(stored({ ...saved, saved: [null, { name: "broken", tiles: [42] }, ...saved.saved, ...saved.saved] }));
  assert.deepEqual(recovered, saved);
});

test("sharing one layout preserves field choices and rejects unrelated data, invalid fields or oversized files", () => {
  const tiles = [{ ...makeTile("session", "third", "detailed", "after"), fields: ["hitches", "avg"] }, makeTile("mods")];
  const text = exportLayout("Session review", tiles);
  const data = JSON.parse(text);
  assert.deepEqual(data, { name: "Session review", format: "bunt-play-layout", version: 1, tiles });
  assert.deepEqual(importLayout(text), { name: data.name, tiles });
  assert.deepEqual(importLayout(text.replace("bunt-play-layout", "jaxe-play-layout")), { name: data.name, tiles });
  for (const raw of ["{", "x".repeat(17000), ...[
    { version: 2 }, { name: " " }, { format: "other" }, { extra: "unrelated" }, { tiles: [tiles[0], tiles[0]] },
    { tiles: [{ ...tiles[0], path: "unrelated" }] }, { tiles: [{ ...tiles[0], fields: ["Resolution"] }] },
    { tiles: [{ ...tiles[0], id: "__proto__" }] },
  ].map((change) => JSON.stringify({ ...data, ...change }))]) assert.equal(importLayout(raw), undefined);
  assert.throws(() => exportLayout("Invalid", [{ ...tiles[0], extra: "unrelated" }]));
});

test("the library reads the first preview's Custom slot and a later save in the old app cannot overwrite named layouts", async () => {
  const storage = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const old = { preset: "custom", custom: [makeTile("hardware")] };
  const values = new Map([["jaxe.preview.home.v1", stored(old)]]);
  const local = { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) };
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: local });
  try {
    const preview = await import("../src/areas/play/layout.ts?preview");
    assert.deepEqual(preview.loadLayout(true), old);
    const saved = saveNamed(old, "Session", starter("tester"));
    values.set("jaxe.preview.home.v2", JSON.stringify({ version: 2, ...saved }));
    assert.deepEqual(preview.loadLayout(true), saved);
    assert.equal(preview.saveLayout(true, saved), true);
    assert.ok(values.has("bunt.preview.home.v4"));
    assert.ok(!values.has("jaxe.preview.home.v4"));
    values.set("jaxe.preview.home.v2", JSON.stringify({ version: 2, ...defaults() }));
    assert.equal(values.get("jaxe.preview.home.v1"), stored(old));
    values.set("jaxe.preview.home.v1", stored(defaults()));
    const reopened = await import("../src/areas/play/layout.ts?reopened");
    assert.deepEqual(reopened.loadLayout(true), saved);
    assert.deepEqual(reopened.loadLayout(false), defaults());
  } finally {
    if (storage) Object.defineProperty(globalThis, "localStorage", storage);
    else delete globalThis.localStorage;
  }
});

test("magnetic placement aligns edges, free placement follows the pointer, and narrow layouts keep every control reachable", async () => {
  const { arrange, locate } = await import("../src/areas/play/placement.ts");
  const box = { left: 103, top: 61, width: 200, height: 100 };
  const sibling = { left: 100, top: 300, width: 200, height: 100 };
  assert.deepEqual(locate(box, 600, 12, [sibling], true), { x: 250, y: 64 });
  assert.deepEqual(locate(box, 600, 12, [sibling], false), { x: 258, y: 61 });
  const list = [
    { ...box, id: "session", position: { x: 0, y: 10 } },
    { ...box, id: "everyday", position: { x: 1000, y: 10 } },
    { ...box, id: "banner", width: 600 },
  ];
  const narrow = arrange(list, 300, 12);
  assert.equal(narrow.get("session").top, 10);
  assert.equal(narrow.get("everyday").top, 122);
  assert.equal(narrow.get("banner").top, 234);
  const expanded = arrange(list, 600, 12);
  assert.equal(expanded.get("everyday").top, 10);
  assert.equal(expanded.get("everyday").left, 400);
});

test("positions survive sharing and undo, invalid coordinates stay out of layouts", () => {
  const edit = new Editor(defaults());
  edit.place("session", { x: 225, y: 60 });
  assert.deepEqual(importLayout(exportLayout("Free", edit.tiles)).tiles[0].position, { x: 225, y: 60 });
  edit.undo();
  assert.deepEqual(edit.tiles, starter("standard"));
  for (const position of [{ x: -1, y: 0 }, { x: 1001, y: 0 }, { x: 1, y: 6001 }, { x: 1.5, y: 2 }, { x: 1, y: 2, other: 3 }]) {
    assert.throws(() => exportLayout("Bad", [{ ...makeTile("session"), position }]));
  }
});

test("MCP creates a preview only, an edit targets its exact saved layout and a changed original gets a copy", async () => {
  const { snapshot, previewProposal } = await import("../src/areas/play/assistant.ts");
  const current = saveNamed(defaults(), "My session", starter("minimal"));
  const initial = snapshot(current);
  const suggestion = { id: "1", name: "My session", tiles: starter("tester"), previous: starter("minimal") };
  const next = previewProposal(current, suggestion);
  assert.ok(next.replace);
  assert.deepEqual(snapshot(current), initial);
  assert.deepEqual(tilesFor(next.layout), starter("tester"));
  assert.equal(next.layout.saved.length, 1);
  const stale = previewProposal(current, { ...suggestion, previous: starter("performance") });
  assert.ok(stale.conflict);
  assert.equal(stale.layout.saved.length, 2);
  assert.equal(stale.layout.active, "My session (2)");
  assert.deepEqual(stale.layout.saved[0].tiles, starter("minimal"));
  const created = previewProposal(current, { ...suggestion, previous: null, name: "New" });
  assert.equal(created.layout.active, "New");
  assert.deepEqual(snapshot(current), initial);
  assert.equal(previewProposal(current, { ...suggestion, tiles: [{ ...makeTile("session"), html: "unrelated" }] }), undefined);
});
