import assert from "node:assert/strict";
import { test } from "node:test";
import "./dom.mjs";
import { defaults, makeTile, validTiles, parseLayout, tilesFor, saveNamed, exportLayout, importLayout } from "../src/areas/play/layout.ts";
const { Editor } = await import("../src/areas/play/editor.ts");
const resized = { ...makeTile("session"), width: 667, height: 224 };
const snapshot = { ...makeTile("widget1"), component: { kind:"info", title:"Snapshot", fields:["profile","viseLatest","peak"] } };
test("scaled sections persist, reject invalid sizes, and undo restores the preset", () => {
  assert.ok(validTiles([resized]));
  for (const width of [249, 1001, 320.5, null, "100%"]) assert.ok(!validTiles([{...resized,width}]));
  for (const height of [0, -1, null, 1300]) assert.ok(!validTiles([{...resized,height}]));
  const edit = new Editor(defaults());
  edit.patch({width:667,height:224});
  const restored = parseLayout(JSON.stringify({version:4,...edit.state.layout}));
  assert.deepEqual(tilesFor(restored).find(t=>t.id==="session"), resized);
  edit.undo();
  assert.equal(edit.state.layout.preset,"standard");
});
test("custom component fields are constrained and keep independent instances", () => {
  const tiles=[snapshot, {...snapshot,id:"widget2"}];
  assert.ok(validTiles(tiles));
  assert.deepEqual(tilesFor(saveNamed(defaults(),"Test",tiles)),tiles);
  for (const component of [undefined, {...snapshot.component, fields:["log"]}, {...snapshot.component, script:"run"}, {...snapshot.component,fields:[]}, {kind:"toggle",title:"Test",mod:"../evil.dll"}])
    assert.ok(!validTiles([{...snapshot,component}]));
  assert.ok(!validTiles([snapshot,snapshot]));
});
test("portable components and resizing round-trip without runtime values", () => {
  const tiles=[resized,snapshot];
  const text=exportLayout("Run", tiles);
  assert.deepEqual(importLayout(text),{name:"Run",tiles});
  assert.equal(importLayout(text.replace('"peak"','"command"')),undefined);
});

const { dimensions } = await import("../src/areas/play/resize.ts");
const { componentView } = await import("../src/areas/play/components.ts");
const { previewProposal } = await import("../src/areas/play/assistant.ts");

test("sizing preserves a pinned left edge when possible and clamps oversized requests", () => {
  const tile = { ...resized, position: { x: 500, y: 121 } };
  const small = dimensions(tile, 988, 12, 100, 488, 195, true);
  assert.deepEqual(small, { width: 500, height: 192, position: { x: 200, y: 121 } });
  assert.equal(dimensions(tile, 988, 12, 100, 472, 200, false).width, 484);
  const max = dimensions(tile, 988, 12, 100, 4000, 9000, false);
  assert.deepEqual(max, { width: 1000, height: 1200, position: { x: 0, y: 121 } });
});

test("only a live, unambiguous mod switch can send an action to the launcher", async () => {
  const component = {kind: "toggle", title: "Night", mod: "night-traffic.asi"};
  const mod = { name: component.mod, on: false, id: 45 };
  const known = { game: { running: false }, addons: {installed: { mods:[mod], broken:null } } };
  const calls = [];
  const app = { facts:{known}, run: async (...args) => { calls.push(args); } };
  const get = editing => {
    const view = componentView(app,component,editing);
    view.sync();
    return view.element.all(item=>item.getAttribute("role")==="switch")[0];
  };
  const click = input => input.dispatchEvent(new Event("click"));
  const preview = get(true);
  assert.ok(preview.disabled);
  click(preview);
  const real = get(false);
  assert.equal(real.disabled,false);
  known.game.running=true;
  click(real);
  known.game.running=false;
  known.addons.installed.mods=[];
  click(real);
  known.addons.installed.mods=[mod,{...mod,id:46}];
  click(real);
  assert.deepEqual(calls,[]);
  known.addons.installed.mods=[{...mod,id:91}];
  click(real);
  click(real);
  assert.deepEqual(calls,[["addons.switchMod",{id:91,on:true}]]);
});

test("a stale MCP suggestion cannot replace a layout after a component or size edit", () => {
  const draft={name:"Night",id:"demo",tiles:[resized],previous:[snapshot]};
  for (const change of [{width:800},{component:{...snapshot.component, fields:["avg"]}}]) {
    const current=saveNamed(defaults(),"Night",[{...snapshot,...change}]);
    const preview=previewProposal(current,draft);
    assert.equal(preview.conflict,true);
    assert.equal(preview.layout.saved.length,2);
    assert.deepEqual(preview.layout.saved[0],current.saved[0]);
  }
});

test("sharing preserves a basename and design, never the switch state or a command", () => {
  const toggle={...makeTile("widget2"),component:{kind:"toggle",title:"Traffic",mod:"night-traffic.asi"}};
  const text=exportLayout("Example",[snapshot,toggle]);
  assert.equal(JSON.parse(text).version,2);
  assert.deepEqual(importLayout(text).tiles,[snapshot,toggle]);
  for(const key of ["on","path","script","id"]) {
    assert.equal(importLayout(text.replace('"mod":',JSON.stringify(key)+':true,"mod":')),undefined);
  }
  assert.equal(importLayout(text.replace('night-traffic.asi','../outside.dll')),undefined);
});
