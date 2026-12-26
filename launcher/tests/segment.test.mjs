import assert from "node:assert/strict";
import { test } from "node:test";
import "./dom.mjs";

const { segmented } = await import("../src/controls/radio.ts");

test("only switching between visible segments moves the highlight, even with unequal labels", () => {
  const choices = ["Auto", "4.1 (FSR 4)", "3.1 (FSR 3)"];
  const control = segmented({ key: "FsrVersion", choices, labelledBy: "", describedBy: "", pick: assert.fail });
  const [auto, fsr4, fsr3] = control.element.children;
  control.element.isConnected = true;
  Object.assign(auto, { offsetLeft: 2, offsetWidth: 75 });
  Object.assign(fsr4, { offsetLeft: 79, offsetWidth: 100 });
  Object.assign(fsr3, { offsetLeft: 181, offsetWidth: 100 });
  const writes = [];
  fsr4.style.setProperty = (key, value) => writes.push([key, value]);
  control.show(choices[0], choices);
  assert.equal(auto.dataset.slide, undefined);
  control.show(choices[1], choices);
  assert.equal(fsr4.getAttribute("aria-checked"), "true");
  assert.equal(fsr4.dataset.slide, "");
  control.show(choices[1], choices);
  assert.deepEqual(writes, [["--segment-x", "-77px"], ["--segment-scale", "0.75"]]);
  control.show(choices[2], [choices[0], choices[2]]);
  assert.equal(fsr4.dataset.slide, undefined);
  assert.equal(fsr3.dataset.slide, undefined);
  assert.equal(fsr3.getAttribute("aria-checked"), "true");
});
