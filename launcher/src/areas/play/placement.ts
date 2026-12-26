import type { Id, Position, Tile } from "./layout.ts";

export type Movement = "magnetic" | "free" | "rows";
interface Item { id: Id; width: number; height: number; position?: Position }
interface Box { left: number; top: number; width: number; height: number }
const clamp = (n: number, max: number) => Math.min(Math.max(0, n), Math.max(0, max));

// Coordinates describe the preferred location. Never save a temporary adjustment made for a smaller window.
export function arrange(items: Item[], width: number, gap: number): Map<Id, Box> {
  const placed = new Map<Id, Box>();
  const pinned = items.filter((item) => item.position);
  const automatic = items.filter((item) => !item.position);
  let x = 0, y = 0, bottom = 0;
  for (const item of [...pinned, ...automatic]) {
    const { id, position, height } = item;
    const w = Math.min(item.width, width);
    if (!position && x + w > width + 1) {
      x = 0;
      y = bottom + gap;
    }
    const travel = width - w;
    const left = position ? Math.round(position.x * travel / 1000) : Math.min(x, travel);
    let top = position?.y ?? y;
    for (const box of [...placed.values()].sort((a, b) => a.top - b.top)) {
      if (left + w + gap <= box.left + 1 || left + 1 >= box.left + box.width + gap) continue;
      if (top + height + gap <= box.top) break;
      top = Math.max(top, box.top + box.height + gap);
    }
    placed.set(id, { left, top, width: w, height });
    if (!position) {
      x += w + gap;
      bottom = Math.max(bottom, top + height);
    }
  }
  return placed;
}

// Within eight pixels, an edge wins over the fine grid. Option/Alt releases both.
function magnetic(value: number, anchors: number[]) {
  const nearest = anchors.reduce((a, b) => Math.abs(b - value) < Math.abs(a - value) ? b : a, 0);
  return Math.abs(value - nearest) <= 8 ? nearest : Math.round(value / 16) * 16;
}

export function locate(box: Box, width: number, gap: number, others: Box[], snap: boolean): Position {
  const travel = width - box.width;
  const xs = [0, travel, travel / 2];
  const ys = [0];
  for (const other of others) {
    xs.push(other.left, other.left + other.width - box.width, other.left + other.width + gap, other.left - box.width - gap);
    ys.push(other.top, other.top + other.height - box.height, other.top + other.height + gap, other.top - box.height - gap);
  }
  const left = clamp(snap ? magnetic(box.left, xs) : box.left, travel);
  const top = clamp(snap ? magnetic(box.top, ys) : box.top, 6000);
  return { x: travel > 0 ? Math.round(1000 * left / travel) : 0, y: Math.round(top) };
}

const gapOf = (board: HTMLElement) => Math.round(parseFloat(getComputedStyle(board).columnGap)) || 12;

function bounds(node: HTMLElement): Box {
  return { left: node.offsetLeft, top: node.offsetTop, width: node.offsetWidth, height: node.offsetHeight };
}

// A tile can grow when a session ends, a help section opens, or the window or language changes.
export function positionBoard(board: HTMLElement, tiles: Tile[]): () => void {
  if (!tiles.some((tile) => tile.position || tile.width) || typeof ResizeObserver === "undefined") return () => {};
  board.classList.add("placed");
  const items = [...board.querySelectorAll<HTMLElement>("[data-home]")].map((node) => ({
    node, tile: tiles.find((item) => item.id === node.dataset.home)!,
  }));
  function refresh() {
    const width = board.clientWidth;
    if (!width) return;
    const shown = items.filter(({ node }) => !!node.offsetHeight);
    const arranged = arrange(shown.map(({ tile, node }) => ({
      id: tile.id, position: tile.position, width: node.offsetWidth, height: node.offsetHeight,
    })), width, gapOf(board));
    let height = 0;
    for (const { tile, node } of shown) {
      const box = arranged.get(tile.id)!;
      node.style.left = box.left + "px";
      node.style.top = box.top + "px";
      height = Math.max(height, box.top + box.height);
    }
    board.style.height = shown.length ? height + "px" : "";
  }
  // Defer writes out of ResizeObserver delivery so the board can change height in WebKit.
  let frame = 0;
  const observer = new ResizeObserver(() => {
    if (!frame) frame = requestAnimationFrame(() => { frame = 0; refresh(); });
  });
  observer.observe(board);
  for (const { node } of items) observer.observe(node);
  refresh();
  return () => { observer.disconnect(); cancelAnimationFrame(frame); };
}

// Pointer capture works in the native web view even when the OS intercepts file drops.
export function draggable(element: HTMLElement, mode: Movement, select: () => void, place: (point: Position) => void): void {
  let drag: { pointer: number; x: number; y: number; box: Box; point?: Position } | undefined;
  let moved = false;
  const board = () => element.parentElement!;
  const target = (box: Box, snap: boolean) => {
    const others = [...board().querySelectorAll<HTMLElement>("[data-home]")].filter((node) => node !== element).map(bounds);
    return locate(box, board().clientWidth, gapOf(board()), others, snap);
  };
  function end() {
    element.classList.remove("home-moving");
    element.style.transform = "";
    drag = undefined;
  }
  element.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || !e.isPrimary || (e.target as Element).closest(".home-resize, .home-pencil")) return;
    moved = false;
    const r = element.getBoundingClientRect();
    drag = { pointer: e.pointerId, x: e.clientX - r.left, y: e.clientY - r.top, box: bounds(element) };
    element.setPointerCapture(e.pointerId);
  });
  element.addEventListener("pointermove", (e) => {
    if (!drag || drag.pointer !== e.pointerId) return;
    const r = board().getBoundingClientRect();
    const scale = r.width / board().clientWidth;
    const left = (e.clientX - r.left - drag.x) / scale;
    const top = (e.clientY - r.top - drag.y) / scale;
    const box = drag.box;
    if (!moved && Math.hypot(left - box.left, top - box.top) < 5) return;
    moved = true;
    const point = target({ ...box, left, top }, mode === "magnetic" && !e.altKey);
    drag.point = point;
    element.classList.add("home-moving");
    const dx = (board().clientWidth - box.width) * point.x / 1000 - box.left;
    element.style.transform = "translate(" + dx + "px," + (point.y - box.top) + "px)";
    const scroll = element.closest("main");
    const rect = scroll?.getBoundingClientRect();
    if (scroll && rect) {
      if (e.clientY < rect.top + 34) scroll.scrollTop -= 16;
      if (e.clientY > rect.bottom - 34) scroll.scrollTop += 16;
    }
  });
  element.addEventListener("pointerup", (e) => {
    if (!drag || drag.pointer !== e.pointerId) return;
    const point = drag.point;
    end();
    if (point) place(point);
  });
  element.addEventListener("lostpointercapture", end);
  element.addEventListener("pointercancel", end);
  element.addEventListener("click", (e) => {
    if ((e.target as Element).closest(".home-resize, .home-pencil")) return;
    if (!moved || e.detail === 0) select();
    moved = false;
  });
  element.addEventListener("keydown", (e) => {
    if ((e.target as Element).closest(".home-resize, .home-pencil")) return;
    const step = mode === "magnetic" && !e.altKey ? 16 : 1;
    const box = bounds(element);
    if (e.key === "ArrowLeft") box.left -= step;
    else if (e.key === "ArrowRight") box.left += step;
    else if (e.key === "ArrowUp") box.top -= step;
    else if (e.key === "ArrowDown") box.top += step;
    else return;
    e.preventDefault();
    e.stopPropagation();
    place(target(box, false));
  });
}
