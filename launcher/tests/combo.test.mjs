// The drop-down list itself.
import assert from "node:assert/strict";
import { test } from "node:test";
import { Element } from "./dom.mjs";

const { combo } = await import("../src/controls/combo.ts");

// The rest of what an open list needs of a browser.
Object.assign(globalThis, { innerWidth: 800, innerHeight: 600, addEventListener: () => {}, removeEventListener: () => {} });
const box = { left: 0, top: 0, bottom: 20, width: 200 };
Object.assign(Element.prototype, { getBoundingClientRect: () => box, showPopover: () => {}, remove: () => {}, scrollIntoView: () => {} });
Element.prototype.after = function (next) {
  this.next = next;
};
document.documentElement = new Element("html");

/** The neural renderer with a saved value, what was picked, and a way to press keys. */
function renderer(value) {
  const picks = [];
  const choices = ["Off", "On"];
  const control = combo({ key: "AmdNrQuickNr", choices, labelledBy: "", describedBy: "", pick: (choice) => picks.push(choice) });
  control.show(value, choices);
  const [button] = control.element.all(({ className }) => className === "combo");
  const press = (...keys) => keys.forEach((key) => button.dispatchEvent(Object.assign(new Event("keydown"), { key })));
  return { button, picks, press };
}

test("a late scroll event leaves the list open until the button actually moves", (t) => {
  const events = new EventTarget();
  t.mock.method(globalThis, "addEventListener", events.addEventListener.bind(events));
  t.mock.method(globalThis, "removeEventListener", events.removeEventListener.bind(events));
  const { button, picks, press } = renderer("Off");
  let top = 100;
  button.getBoundingClientRect = () => ({ ...box, top, bottom: top + 20 });
  press("F4", "ArrowDown");
  events.dispatchEvent(new Event("scroll"));
  assert.equal(button.getAttribute("aria-expanded"), "true");
  top -= 50;
  events.dispatchEvent(new Event("scroll"));
  assert.equal(button.getAttribute("aria-expanded"), "false");
  assert.deepEqual(picks, []);
});

test("a list that is opened and left again keeps the value, also one it does not have", () => {
  for (const value of ["On", "Native Mochi"]) {
    for (const end of ["Tab", "Enter", "Escape"]) {
      const { picks, press } = renderer(value);
      press("F4", end);
      assert.deepEqual(picks, [], `${value}, ${end}`);
    }
  }
});

test("the keys pick from the list, whatever is saved", () => {
  for (const [value, keys, wanted] of [
    ["Off", ["ArrowDown"], "On"],
    ["Off", ["F4", "ArrowDown", "Tab"], "On"],
    ["Native Mochi", ["ArrowDown"], "Off"],
    ["Native Mochi", ["ArrowUp"], "Off"],
    ["Native Mochi", ["F4", "ArrowDown", "Enter"], "Off"],
    ["Native Mochi", ["F4", "End", "Tab"], "On"],
    ["Native Mochi", ["o"], "Off"],
    ["Native Mochi", ["a"], "On"],
    // Two letters that no choice starts with.
    ["Native Mochi", ["x", "y"], undefined],
  ]) {
    const { picks, press } = renderer(value);
    press(...keys);
    assert.deepEqual(picks, wanted ? [wanted] : [], `${value}: ${keys.join(" ")}`);
  }
});
