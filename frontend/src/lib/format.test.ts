import { expect, test } from 'vitest'
import { formatBytes, formatDuration } from './format'

test('bytes use binary units', () => {
  expect(formatBytes(0)).toBe('0 B')
  expect(formatBytes(1536)).toBe('1,5 KiB')
  expect(formatBytes(5 * 1024 ** 5)).toBe('5120 TiB')
})

test('durations', () => {
  expect(formatDuration(0.2)).toBe('1 s')
  expect(formatDuration(125)).toBe('2 min 5 s')
  expect(formatDuration(3660)).toBe('1 h 1 min')
})
