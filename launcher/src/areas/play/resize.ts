import { h } from "../../dom.ts";
import { setTip } from "../../controls/tooltip.ts";
import { t } from "../../state/i18n.ts";
import type { Tile } from "./layout.ts";
import type { Movement } from "./placement.ts";

type Dimensions = Pick<Tile, "width" | "height" | "position">;

// Keep the left edge fixed for pinned cards as their horizontal travel changes.
export function dimensions(tile: Tile, board: number, gap: number, left: number, width: number, height: number, snap: boolean): Dimensions {
  const ratio = (width + gap) / (board + gap);
  const fraction = Math.max(250, Math.min(1000, Math.round(1000 * (snap ? Math.round(ratio * 12) / 12 : ratio))));
  const travel = (board + gap) * (1 - fraction / 1000);
  return {
    width: fraction, height: Math.max(80, Math.min(1200, snap ? Math.round(height / 16) * 16 : Math.round(height))),
    position: tile.position && { x: travel > 0 ? Math.min(1000, Math.max(0, Math.round(left / travel * 1000))) : 0, y: tile.position.y },
  };
}

export function resizeGrip(wrapper: HTMLElement, tile: Tile, mode: Movement, commit: (size: Dimensions) => void) {
  const grip = h("button", { class: "home-resize", attrs: { type: "button", "data-editor": "resize", "aria-label": t("home.resize") } });
  setTip(grip, t("home.resize"));
  const board = () => wrapper.parentElement!;
  const gap = () => parseFloat(getComputedStyle(board()).columnGap) || 12;
  const ghost = h("div", { class: "home-outline", attrs: { "aria-hidden": true } }, h("span"));
  let drag: { x: number; y: number; pointer: number; size?: Dimensions } | undefined;
  const measure = (dx: number, dy: number, snap: boolean) => dimensions(tile, board().clientWidth, gap(), wrapper.offsetLeft,
    wrapper.offsetWidth + dx, wrapper.offsetHeight + dy, snap);
  grip.onpointerdown = (e) => {
    if (e.button !== 0 || !e.isPrimary) return;
    e.stopPropagation();
    grip.setPointerCapture(e.pointerId);
    drag = { x: e.clientX, y: e.clientY, pointer: e.pointerId };
  };
  grip.onpointermove = (e) => {
    if (!drag || drag.pointer !== e.pointerId) return;
    const container = board();
    const scale = container.getBoundingClientRect().width / container.clientWidth;
    const size = drag.size = measure((e.clientX - drag.x) / scale, (e.clientY - drag.y) / scale, mode !== "free" && !e.altKey);
    const width = Math.min(container.clientWidth, Math.max(260, Math.round((container.clientWidth + gap()) * size.width! / 1000 - gap())));
    ghost.style.left = Math.min(wrapper.offsetLeft, container.clientWidth - width) + "px";
    ghost.style.top = wrapper.offsetTop + "px";
    ghost.style.width = width + "px";
    ghost.style.height = size.height + "px";
    ghost.firstElementChild!.textContent = width + " × " + size.height;
    if (!ghost.isConnected) container.append(ghost);
  };
  const cancel = () => { ghost.remove(); drag = undefined; };
  grip.onlostpointercapture = grip.onpointercancel = cancel;
  grip.onpointerup = (e) => {
    if (drag?.pointer !== e.pointerId) return;
    const size = drag.size;
    cancel();
    if (size) commit(size);
  };
  grip.onkeydown = (e) => {
    if (!["ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight"].includes(e.key)) return;
    e.preventDefault();
    e.stopPropagation();
    const snap = mode !== "free" && !e.altKey;
    const step = snap ? (board().clientWidth + gap()) / 12 : 4;
    const dx = e.key === "ArrowRight" ? step : e.key === "ArrowLeft" ? -step : 0;
    const dy = e.key === "ArrowDown" ? 16 : e.key === "ArrowUp" ? -16 : 0;
    const size = measure(dx, dy, snap);
    commit(dx ? { ...size, height: tile.height } : { height: size.height, width: tile.width, position: tile.position });
  };
  return grip;
}
