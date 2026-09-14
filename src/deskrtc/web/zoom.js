// Zoom and pan geometry of the video. **Pure computation, no DOM.**
//
// This module touches neither `document`, nor `window`, nor any browser API
// whatsoever. That is the condition to test it under Node (`node --test
// tests/web/`), and above all to keep the zoom state a clean piece of data:
// later it serves to convert a tap on the phone into desktop coordinates.
// `screenToDesktop` is already that function.
//
// Two coordinate spaces:
//
// - **desktop**: pixels of the received video, `desktopWidth × desktopHeight`.
//   The browser reads them on `video.videoWidth` / `video.videoHeight`.
// - **screen**: CSS pixels of the video zone, `zoneWidth × zoneHeight`,
//   measured by `getBoundingClientRect()` of the container, origin at the top
//   left of that container.
//
// The transformation is a similarity: `screen = t + factor × desktop`.
// `factor() = base() × scale`, where `base()` reproduces by hand the
// `object-fit: contain` that we removed from the style sheet.

/** Clamps `v` into `[low, high]`. */
function clamp(v, low, high) {
  return Math.min(high, Math.max(low, v));
}

/**
 * A usable dimension, or the fallback value.
 *
 * A zone of zero size really exists: `getBoundingClientRect()` of a container
 * not laid out yet returns 0, and `videoWidth` is 0 before `loadedmetadata`.
 * Without this guard, `base()` would be 0 and `screenToDesktop` would return
 * `NaN` or `Infinity` for ever.
 */
function dimension(v, fallback) {
  return Number.isFinite(v) && v > 0 ? v : fallback;
}

/** Rounds to `decimals` digits, with no trailing zeros in the string. */
function round(v, decimals) {
  const p = 10 ** decimals;
  // `+ 0` wipes out the `-0` that `Math.round` can produce: "-0px" in a CSS
  // string is not wrong, but it makes the format tests unreadable.
  return Math.round(v * p) / p + 0;
}

export class View {
  /**
   * @param {object} o
   * @param {number} o.desktopWidth   width of the received video, in pixels
   * @param {number} o.desktopHeight  height of the received video, in pixels
   * @param {number} o.zoneWidth      width of the display zone, in CSS px
   * @param {number} o.zoneHeight     height of the display zone, in CSS px
   * @param {number} [o.scaleMax]     maximal zoom, 8 by default
   */
  constructor({ desktopWidth, desktopHeight, zoneWidth, zoneHeight,
                scaleMax = 8 }) {
    this.desktopWidth = dimension(desktopWidth, 1);
    this.desktopHeight = dimension(desktopHeight, 1);
    this.zoneWidth = dimension(zoneWidth, 1);
    this.zoneHeight = dimension(zoneHeight, 1);
    // `scaleMax < 1` would make no sense: the minimum is the whole image.
    this.scaleMax = Math.max(1, dimension(scaleMax, 8));
    /** Multiplier of `base()`. 1 = the whole image, letterbox included. */
    this.scale = 1;
    /** Screen position of the top-left corner of the image, in CSS px. */
    this.tx = 0;
    this.ty = 0;
    this.fit();
  }

  /** Desktop → screen factor at `scale = 1`: the `object-fit: contain`. */
  base() {
    return Math.min(this.zoneWidth / this.desktopWidth,
                    this.zoneHeight / this.desktopHeight);
  }

  /** Current desktop → screen factor. */
  factor() {
    return this.base() * this.scale;
  }

  /** Size of the image on screen, in CSS px. */
  _size() {
    const k = this.factor();
    return { width: k * this.desktopWidth, height: k * this.desktopHeight };
  }

  /**
   * Applies the two position invariants, axis by axis.
   *
   * - image smaller than the zone on this axis: it is **centred** (that is the
   *   letterbox), and the pan cannot take it out of there;
   * - image larger: `t` is clamped so that no gap appears between the edge of
   *   the image and the edge of the zone.
   */
  _clamp() {
    const { width, height } = this._size();
    this.tx = width <= this.zoneWidth
      ? (this.zoneWidth - width) / 2
      : clamp(this.tx, this.zoneWidth - width, 0);
    this.ty = height <= this.zoneHeight
      ? (this.zoneHeight - height) / 2
      : clamp(this.ty, this.zoneHeight - height, 0);
  }

  /** New zone size. The desktop point at the centre stays there. */
  resize({ zoneWidth, zoneHeight }) {
    const centre = this.screenToDesktop(this.zoneWidth / 2,
                                        this.zoneHeight / 2);
    this.zoneWidth = dimension(zoneWidth, this.zoneWidth);
    this.zoneHeight = dimension(zoneHeight, this.zoneHeight);
    this._recenter(centre, this.zoneWidth / 2, this.zoneHeight / 2);
  }

  /** Puts the desktop point `p` under the screen point (x, y), then clamps. */
  _recenter(p, x, y) {
    const k = this.factor();
    this.tx = x - k * p.x;
    this.ty = y - k * p.y;
    this._clamp();
  }

  /**
   * Multiplies the zoom by `factor`, around the screen point (x, y).
   *
   * The desktop point that was under (x, y) stays there — unless the position
   * invariant forbids it (edge reached, or point taken in the letterbox).
   */
  zoomBy(factor, screenX, screenY) {
    this.setScale(this.scale * factor, screenX, screenY);
  }

  /** Like `zoomBy`, in absolute value. */
  setScale(scale, screenX, screenY) {
    const p = this.screenToDesktop(screenX, screenY);
    this.scale = clamp(dimension(scale, 1), 1, this.scaleMax);
    this._recenter(p, screenX, screenY);
  }

  /** Moves the image by (dx, dy) screen pixels, clamped. */
  panBy(screenDx, screenDy) {
    if (!Number.isFinite(screenDx) || !Number.isFinite(screenDy)) return;
    this.tx += screenDx;
    this.ty += screenDy;
    this._clamp();
  }

  /** The whole image, centred. */
  fit() {
    this.scale = 1;
    const { width, height } = this._size();
    this.tx = (this.zoneWidth - width) / 2;
    this.ty = (this.zoneHeight - height) / 2;
    this._clamp();
  }

  /**
   * Screen point → desktop point. Floats, **not clamped**: a point taken in
   * the letterbox falls outside the image, and that is the useful information.
   */
  screenToDesktop(screenX, screenY) {
    const k = this.factor();
    return { x: (screenX - this.tx) / k, y: (screenY - this.ty) / k };
  }

  /** Desktop point → screen point. */
  desktopToScreen(desktopX, desktopY) {
    const k = this.factor();
    return { x: this.tx + k * desktopX, y: this.ty + k * desktopY };
  }

  /**
   * Rectangle of the desktop really visible, in whole desktop pixels, clamped
   * to the image. Serves the "Visible" row of the panel.
   */
  visibleArea() {
    const topLeft = this.screenToDesktop(0, 0);
    const bottomRight = this.screenToDesktop(this.zoneWidth, this.zoneHeight);
    const x0 = Math.round(clamp(topLeft.x, 0, this.desktopWidth));
    const y0 = Math.round(clamp(topLeft.y, 0, this.desktopHeight));
    const x1 = Math.round(clamp(bottomRight.x, x0, this.desktopWidth));
    const y1 = Math.round(clamp(bottomRight.y, y0, this.desktopHeight));
    return { x0, y0, x1, y1, width: x1 - x0, height: y1 - y0 };
  }

  /**
   * Value of `transform` for an element of `desktopWidth × desktopHeight` CSS
   * pixels, with `transform-origin: 0 0`.
   *
   * The factor written here is `factor()`, not `scale`: the element carries
   * the native size of the desktop, and it is the transformation that reduces
   * it to the zone. One single factor, therefore one single source of truth.
   */
  transformCss() {
    return `translate(${round(this.tx, 3)}px, ${round(this.ty, 3)}px)`
      + ` scale(${round(this.factor(), 6)})`;
  }
}
