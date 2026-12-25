/* Checksums of files that come in pieces: SHA-256 names a game, CRC32 and Adler-32 are
   in patches and pictures. */

const CRC = Uint32Array.from({length: 256}, (_, value) => {
  for (let bit = 0; bit < 8; bit++) value = value & 1 ? 0xEDB88320 ^ value >>> 1 : value >>> 1;
  return value;
});
/* Four bytes at a time: table n is for a byte with n more after it. */
const FOUR = [CRC];
for (let n = 1; n < 4; n++) FOUR.push(FOUR[n - 1].map(value => value >>> 8 ^ CRC[value & 255]));

/* Of `bytes`, or going on from the sum of what was before them. */
export function crc32(bytes, before = 0) {
  const [one, two, three, four] = FOUR, whole = bytes.length & ~3;
  let sum = ~before, at = 0;
  while (at < whole) {
    sum ^= bytes[at] | bytes[at + 1] << 8 | bytes[at + 2] << 16 | bytes[at + 3] << 24;
    sum = four[sum & 255] ^ three[sum >>> 8 & 255] ^ two[sum >>> 16 & 255] ^ one[sum >>> 24];
    at += 4;
  }
  while (at < bytes.length) sum = one[(sum ^ bytes[at++]) & 255] ^ sum >>> 8;
  return ~sum >>> 0;
}

export function adler32(bytes) {
  let low = 1, high = 0;
  for (let at = 0; at < bytes.length;) {
    // So many can be added before the sums no longer fit.
    for (const end = Math.min(at + 3800, bytes.length); at < end; at++) high += low += bytes[at];
    low %= 65521;
    high %= 65521;
  }
  return (high << 16 | low) >>> 0;
}

/* The first digits of the roots of the first primes, as SHA-256 wants them. */
const primes = [];
for (let n = 2; primes.length < 64; n++) if (primes.every(prime => n % prime)) primes.push(n);
const digits = root => primes.map(prime => root(prime) % 1 * 2 ** 32 | 0);
const K = Int32Array.from(digits(Math.cbrt)), START = digits(Math.sqrt).slice(0, 8);

export class Sha256 {
  #sums = Int32Array.from(START);
  #words = new Int32Array(64);
  #rest = new Uint8Array(64);
  #length = 0;

  add(bytes) {
    let at = 0;
    const waiting = this.#length % 64;
    this.#length += bytes.length;
    if (waiting) {
      at = Math.min(64 - waiting, bytes.length);
      this.#rest.set(bytes.subarray(0, at), waiting);
      if (waiting + at < 64) return this;
      this.#blocks(this.#rest, 0, 64);
    }
    const end = at + (bytes.length - at & ~63);
    this.#blocks(bytes, at, end);
    this.#rest.set(bytes.subarray(end));
    return this;
  }

  /* Nothing can be added after this. */
  hex() {
    const length = this.#length, end = new Uint8Array((length % 64 < 56 ? 64 : 128) - length % 64);
    end[0] = 128;
    new DataView(end.buffer).setBigUint64(end.length - 8, BigInt(length) * 8n);
    this.add(end);
    return [...this.#sums].map(sum => (sum >>> 0).toString(16).padStart(8, "0")).join("");
  }

  #blocks(bytes, from, to) {
    const w = this.#words, sums = this.#sums;
    let a = sums[0], b = sums[1], c = sums[2], d = sums[3];
    let e = sums[4], f = sums[5], g = sums[6], h = sums[7];
    // Every step ends in "| 0": this is much faster with whole numbers of 32 bits.
    for (let at = from; at < to; at += 64) {
      for (let i = 0, j = at; i < 16; i++, j += 4)
        w[i] = bytes[j] << 24 | bytes[j + 1] << 16 | bytes[j + 2] << 8 | bytes[j + 3];
      for (let i = 16; i < 64; i++) {
        const x = w[i - 15], y = w[i - 2];
        const one = (x >>> 7 | x << 25) ^ (x >>> 18 | x << 14) ^ x >>> 3;
        const two = (y >>> 17 | y << 15) ^ (y >>> 19 | y << 13) ^ y >>> 10;
        w[i] = (w[i - 16] + w[i - 7] | 0) + (one + two | 0) | 0;
      }
      for (let i = 0; i < 64; i++) {
        const turned = (e >>> 6 | e << 26) ^ (e >>> 11 | e << 21) ^ (e >>> 25 | e << 7);
        const one = ((h + turned | 0) + (g ^ e & (f ^ g)) | 0) + (K[i] + w[i] | 0) | 0;
        const back = (a >>> 2 | a << 30) ^ (a >>> 13 | a << 19) ^ (a >>> 22 | a << 10);
        const two = back + (a & b | c & (a | b)) | 0;
        h = g; g = f; f = e; e = d + one | 0; d = c; c = b; b = a; a = one + two | 0;
      }
      a = sums[0] = sums[0] + a | 0;
      b = sums[1] = sums[1] + b | 0;
      c = sums[2] = sums[2] + c | 0;
      d = sums[3] = sums[3] + d | 0;
      e = sums[4] = sums[4] + e | 0;
      f = sums[5] = sums[5] + f | 0;
      g = sums[6] = sums[6] + g | 0;
      h = sums[7] = sums[7] + h | 0;
    }
  }
}
