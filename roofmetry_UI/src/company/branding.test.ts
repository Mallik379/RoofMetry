import { expect, test } from 'vitest'
import { contrastWithWhite, isTooLight, lettersOn, readAmount, readColour } from './branding.ts'

test('reads a colour with or without #', () => {
  expect(['#14532D', '14532d', ' #14532d '].map(readColour)).toEqual(Array(3).fill('#14532d'))
  expect(['', '#fff', 'green', '#12345g', '#1234567'].map(readColour)).toEqual(Array(5).fill(null))
})

test('knows when white text cannot be read on a colour', () => {
  expect(contrastWithWhite('#ffffff')).toBeCloseTo(1)
  expect(contrastWithWhite('#000000')).toBeCloseTo(21)
  expect(['#ffe100', '#cccccc', '#ff8800'].map(isTooLight)).toEqual([true, true, true])
  expect(['#14532d', '#1b1d1a', '#1f4e79'].map(isTooLight)).toEqual([false, false, false])
})

test('puts black letters on light colours, as the PDF does', () => {
  expect(['#ffe100', '#ffffff', '#14532d'].map(lettersOn)).toEqual(['#000000', '#000000', '#ffffff'])
})

test('reads an amount', () => {
  expect(['3', '66.7', '1,000'].map((t) => readAmount(t, 20_000))).toEqual([3, 66.7, 1000])
  expect(['', '0', '-3', '3,5', 'three', '21'].map((t) => readAmount(t, 20))).toEqual(Array(6).fill(null))
})
