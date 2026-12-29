import { expect, test } from 'vitest'
import { fitScale, fitView, limited, nextScale, toImage, toScreen, viewOf, zoomAt } from './view.ts'

const image = { width: 4000, height: 3000 }
const screen = { width: 1000, height: 836 }

test('there and back gives the same point at any zoom and pan', () => {
  for (const scale of [0.05, 0.237, 1, 4, 7.3, 16]) {
    for (const [x, y] of [[0, 0], [-31234.5, 77.25], [812.125, -9000]] as const) {
      const view = { scale, x, y }
      for (const p of [{ x: 0, y: 0 }, { x: 3999.99, y: 0.01 }, { x: 1234.5678, y: 2999 }]) {
        const back = toImage(view, toScreen(view, p))
        expect(back.x).toBeCloseTo(p.x, 6)
        expect(back.y).toBeCloseTo(p.y, 6)
      }
    }
  }
})

test('zooming keeps the point under the pointer', () => {
  let view = fitView(image, screen)
  const at = { x: 420, y: 300 }
  const under = toImage(view, at)
  for (const scale of [0.5, 3, 16, 2]) {
    view = zoomAt(view, at, scale, image, screen)
    expect(view.scale).toBe(scale)
    expect(toImage(view, at).x).toBeCloseTo(under.x, 6)
    expect(toImage(view, at).y).toBeCloseTo(under.y, 6)
  }
})

test('the zoom stays between "fit to screen" and 16×', () => {
  const view = fitView(image, screen)
  const at = { x: 10, y: 10 }
  expect(zoomAt(view, at, 0.0001, image, screen)).toEqual(view)
  expect(zoomAt(view, at, 99, image, screen).scale).toBe(16)
  expect(fitScale({ width: 400, height: 400 }, screen)).toBeCloseTo(788 / 400)
})

test('the image cannot be pushed out of sight', () => {
  const lost = limited({ scale: 1, x: -99999, y: 99999 }, image, screen)
  expect(lost).toEqual({ scale: 1, x: 80 - 4000, y: 836 - 80 })
})

test('the zoom buttons go through 25%, 50%, 100%, 200%', () => {
  expect(nextScale(0.23, 1)).toBe(0.25)
  expect(nextScale(0.25, 1)).toBe(0.5)
  expect(nextScale(1, -1)).toBe(0.5)
  expect(nextScale(1.7, -1)).toBe(1)
})

test('showing one edge puts its middle in the middle', () => {
  const view = viewOf([{ x: 100, y: 200 }, { x: 300, y: 200 }], image, screen)
  expect(view.scale).toBeCloseTo(2.5)
  expect(toScreen(view, { x: 200, y: 200 })).toEqual({ x: 500, y: 418 })
})
