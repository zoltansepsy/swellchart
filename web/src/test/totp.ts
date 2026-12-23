import { createHmac } from 'node:crypto'

const ALPHABET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'
const STEP_MS = 30_000

function base32(text: string): Uint8Array {
  const bytes: number[] = []
  let bits = 0
  let value = 0
  for (const char of text.toUpperCase().replace(/[\s=]/g, '')) {
    const digit = ALPHABET.indexOf(char)
    if (digit < 0) throw new Error(`Not base32: ${char}`)
    value = ((value << 5) | digit) & 0xfff
    bits += 5
    if (bits >= 8) {
      bits -= 8
      bytes.push((value >> bits) & 0xff)
    }
  }
  return new Uint8Array(bytes)
}

/** The 6-digit code of an authenticator app (RFC 6238: SHA-1, 30 s), for the end-to-end run. */
export function totp(secret: string, atMs: number): string {
  const counter = new DataView(new ArrayBuffer(8))
  counter.setBigUint64(0, BigInt(Math.floor(atMs / STEP_MS)))
  const mac = createHmac('sha1', base32(secret)).update(new Uint8Array(counter.buffer)).digest()
  const offset = mac[mac.length - 1]! & 0x0f
  const code = mac.readUInt32BE(offset) & 0x7fffffff
  return String(code % 1_000_000).padStart(6, '0')
}
