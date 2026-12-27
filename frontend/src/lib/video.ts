export type Packet =
  | { kind: 'size'; width: number; height: number }
  | { kind: 'config' | 'key' | 'delta'; time: number; data: Uint8Array }

/** One packet of scrcpy: a 12 byte header with the kind in its first bits, then the video data. */
export function readPacket(buffer: ArrayBuffer): Packet {
  const view = new DataView(buffer)
  const flags = view.getUint8(0)
  if (flags & 0x80) return { kind: 'size', width: view.getUint32(4), height: view.getUint32(8) }
  return {
    kind: flags & 0x40 ? 'config' : flags & 0x20 ? 'key' : 'delta',
    time: Number(view.getBigUint64(0) & 0x1fffffffffffffffn),
    data: new Uint8Array(buffer, 12),
  }
}

/** The codec name that WebCodecs wants, read from the sequence parameters of an Annex B stream. */
export function codecOf(config: Uint8Array): string {
  for (let i = 0; i + 6 < config.length; i++) {
    if (config[i] === 0 && config[i + 1] === 0 && config[i + 2] === 1 && (config[i + 3]! & 0x1f) === 7) {
      return `avc1.${[4, 5, 6].map((n) => config[i + n]!.toString(16).padStart(2, '0')).join('')}`
    }
  }
  throw new Error('H.264 parameters not found')
}
