// Edge scroll rule, in mouse mode. **Pure computation, no DOM.**
//
// Like `zoom.js`, this module touches neither `document`, nor `window`, nor
// any browser API whatsoever. It tests itself under Node (`node --test
// 'tests/web/**/*.test.mjs'`), and the rule stays readable in one piece.
//
// **The problem.** In zoomed mode, the PC pointer can only reach the visible
// part of the desktop. To go elsewhere, the visible part has to move. We do
// not want that move to happen by accident: as long as the pointer is far
// from the edges, nothing moves, even at 3 % from the edge.
//
// **The rule.** A narrow band along each edge of the zone. The pointer inside
// it slides the image, at constant speed, as long as it stays there. No jump,
// no acceleration.

/** Trigger band for a mouse, in screen pixels. **Default.** */
export const MOUSE_EDGE_BAND = 4;

/**
 * Trigger band for a finger, in screen pixels. **Default.**
 *
 * Wider than the one of the mouse: a finger does not land on the pixel, and
 * the edge of the band is also the physical edge of the phone.
 *
 * Like the speed, the band is set in the Settings pane of the panel. One
 * single setting per device: the `localStorage` is already specific to the
 * browser, so the phone keeps its value and the PC keeps its own. That is
 * also why the DEFAULT depends on the device, and not the setting.
 */
export const TOUCH_EDGE_BAND = 16;

/**
 * Fraction of the zone travelled per second, on each axis. **Default.**
 *
 * Adjustable in the panel, Settings pane, and remembered per device. This
 * constant is now no more than the starting point.
 *
 * Expressed as a fraction of the ZONE, not in desktop pixels: the speed
 * perceived on screen is then the same at every zoom.
 *
 * **Half a zone per second.** A quarter was the first setting; the phone
 * trial of 2026-09-11 judged it too slow.
 *
 * On the axis where the image FILLS the zone, going from one edge of the
 * desktop to the other takes `2 × (scale − 1)` seconds: the useful travel is
 * `(scale − 1)` zone widths, not `scale`, because the last width is the one
 * we already see. That is 2 s at 2×, 6 s at 4×, 14 s at 8×.
 *
 * On the OTHER axis, the one that carries the letterbox, the travel is
 * shorter: 7 s instead of 14 s at 8× in a square zone, and **exactly zero**
 * in portrait at 2× — the image still fits in height there, so there is
 * nothing to discover. The speed, itself, is the same on both axes: it is the
 * distance to travel that differs, not the pace.
 *
 * At 1× the travel is zero everywhere — the image fits in the zone, and
 * `View` refuses to move it.
 */
export const ZONES_PER_SECOND = 0.5;

/**
 * Maximal duration taken into account for one frame, in seconds.
 *
 * A tab put in the background receives no more frames. On its return, the
 * elapsed time can be several seconds, and the image would jump from one end
 * of the desktop to the other. We cap it: at worst, the scroll is slow.
 */
export const MAX_DT = 0.1;

/** Is the number usable in a geometry computation? */
function usable(v) {
  return typeof v === "number" && Number.isFinite(v);
}

/**
 * Move to apply to the IMAGE, in screen pixels.
 *
 * The sign is the one of `View.panBy`: to discover what lies on the left, the
 * image slides to the RIGHT, so `dx` is positive.
 *
 * The two axes are independent: a pointer in a corner scrolls both at once.
 *
 * Nothing here knows the `View`. That is deliberate: `View.panBy` already
 * clamps the result, so a desktop that can no longer slide on that side does
 * not move, without this function having to know it.
 *
 * @param {object} o
 * @param {number} o.x                abscissa of the pointer in the zone, in px CSS
 * @param {number} o.y                ordinate of the pointer in the zone, in px CSS
 * @param {number} o.zoneWidth        width of the zone, in px CSS
 * @param {number} o.zoneHeight       height of the zone, in px CSS
 * @param {number} o.band             width of the band, in px CSS
 * @param {number} o.dt               time elapsed since the previous frame, in s
 * @param {number} [o.zonesPerSecond] zones travelled per second and per axis
 * @returns {{dx: number, dy: number, atEdge: boolean}}
 *
 * `atEdge` tells whether the pointer is in a band, **independently of the
 * elapsed time**. The caller uses it to know whether it must ask for another
 * frame. Without it, the very first frame of a cycle — the one where `dt` is
 * 0 — would return a zero move, and the loop would stop before it had
 * started: the scroll would never start.
 */
export function edgeScroll({ x, y, zoneWidth, zoneHeight, band, dt,
                             zonesPerSecond = ZONES_PER_SECOND }) {
  const nothing = { dx: 0, dy: 0, atEdge: false };
  if (![x, y, zoneWidth, zoneHeight, band, dt, zonesPerSecond].every(usable)) {
    return nothing;
  }
  if (band <= 0 || zoneWidth <= 0 || zoneHeight <= 0) return nothing;

  // Bands of `band` pixels wide, at the four edges. A pointer that has LEFT
  // the zone stays in its band: on a phone, the finger often passes the edge
  // by a few pixels before the gesture stops.
  const left = x < band;
  const right = x > zoneWidth - band;
  const top = y < band;
  const bottom = y > zoneHeight - band;
  const atEdge = left || right || top || bottom;
  if (!atEdge || dt <= 0) return { dx: 0, dy: 0, atEdge };

  const duration = Math.min(dt, MAX_DT);
  // A zero or negative speed would stop the scroll without saying so.
  // `settings.js` already clamps it; here we refuse, rather than go backwards.
  if (zonesPerSecond <= 0) return { dx: 0, dy: 0, atEdge };
  const speedX = zonesPerSecond * zoneWidth * duration;
  const speedY = zonesPerSecond * zoneHeight * duration;

  // A point in BOTH bands of one axis — zone narrower than two bands — does
  // not scroll: the two directions cancel each other out.
  const dx = (left ? speedX : 0) - (right ? speedX : 0);
  const dy = (top ? speedY : 0) - (bottom ? speedY : 0);
  return { dx, dy, atEdge };
}
