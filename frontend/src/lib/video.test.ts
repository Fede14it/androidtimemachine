import { expect, test } from 'vitest'
import { codecOf, readPacket } from './video'

const packet = (flags: number, ...data: number[]) => new Uint8Array([flags, 0, 0, 0, 0, 0, 0, 9, 0, 0, 0, data.length, ...data]).buffer

test('reads the kind, time and data of a packet', () => {
  expect(readPacket(packet(0x20, 7))).toEqual({ kind: 'key', time: 9, data: new Uint8Array([7]) })
  expect(readPacket(packet(0x40, 7)).kind).toBe('config')
  expect(readPacket(packet(0, 7)).kind).toBe('delta')
  expect(readPacket(new Uint8Array([0x80, 0, 0, 0, 0, 0, 2, 64, 0, 0, 5, 0]).buffer)).toEqual({ kind: 'size', width: 576, height: 1280 })
})

test('names the codec from the sequence parameters', () => {
  expect(codecOf(new Uint8Array([0, 0, 0, 1, 0x67, 0x42, 0xc0, 0x1f, 1, 2]))).toBe('avc1.42c01f')
  expect(() => codecOf(new Uint8Array(10))).toThrow()
})
