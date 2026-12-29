/** Where the image lies on the screen. Everything that converts positions uses these. */

export interface Point {
  x: number
  y: number
}

export interface Size {
  width: number
  height: number
}

/** A point p of the image is at p × scale + (x, y) on the screen, measured from the
 * top left corner of the viewer. Scale 1 shows one image pixel as one screen pixel. */
export interface View {
  scale: number
  x: number
  y: number
}

export const MAX_SCALE = 16
const FIT_MARGIN = 24
/** So much of the image always stays in sight, in screen pixels. */
const KEEP = 80

export const toScreen = (view: View, p: Point): Point => ({
  x: p.x * view.scale + view.x,
  y: p.y * view.scale + view.y,
})

export const toImage = (view: View, p: Point): Point => ({
  x: (p.x - view.x) / view.scale,
  y: (p.y - view.y) / view.scale,
})

export function fitScale(image: Size, screen: Size): number {
  const width = Math.max(screen.width - 2 * FIT_MARGIN, 50)
  const height = Math.max(screen.height - 2 * FIT_MARGIN, 50)
  return Math.min(width / image.width, height / image.height, MAX_SCALE)
}

export function centred(image: Size, screen: Size, scale: number, middle?: Point): View {
  const m = middle ?? { x: image.width / 2, y: image.height / 2 }
  return { scale, x: screen.width / 2 - m.x * scale, y: screen.height / 2 - m.y * scale }
}

export const fitView = (image: Size, screen: Size): View =>
  centred(image, screen, fitScale(image, screen))

/** Keeps the zoom between "fit to screen" and 16×, and some of the image in sight. */
export function limited(view: View, image: Size, screen: Size): View {
  const keep = (at: number, length: number, room: number) =>
    Math.min(Math.max(at, KEEP - length), room - KEEP)
  return {
    scale: view.scale,
    x: keep(view.x, image.width * view.scale, screen.width),
    y: keep(view.y, image.height * view.scale, screen.height),
  }
}

/** Zooms so that the image point under `at` (screen) stays under it. */
export function zoomAt(view: View, at: Point, scale: number, image: Size, screen: Size): View {
  const next = Math.min(Math.max(scale, fitScale(image, screen)), MAX_SCALE)
  const p = toImage(view, at)
  const zoomed = { scale: next, x: at.x - p.x * next, y: at.y - p.y * next }
  // All the way out always ends in the same, centred view.
  if (next === fitScale(image, screen)) return fitView(image, screen)
  return limited(zoomed, image, screen)
}

/** The next step of the zoom buttons: 25%, 50%, 100%, 200% and so on. */
export function nextScale(scale: number, direction: 1 | -1): number {
  const step = Math.log2(scale)
  const near = 1e-6
  return 2 ** (direction > 0 ? Math.floor(step + near) + 1 : Math.ceil(step - near) - 1)
}

/** Shows a part of the image as large as sensible, with room around it. */
export function viewOf(points: Point[], image: Size, screen: Size): View {
  const xs = points.map((p) => p.x)
  const ys = points.map((p) => p.y)
  const [left, right, top, bottom] = [
    Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys),
  ]
  const wanted = Math.min(
    (screen.width * 0.5) / Math.max(right - left, 1),
    (screen.height * 0.5) / Math.max(bottom - top, 1),
  )
  const scale = Math.max(Math.min(wanted, 8), fitScale(image, screen))
  return centred(image, screen, scale, { x: (left + right) / 2, y: (top + bottom) / 2 })
}
