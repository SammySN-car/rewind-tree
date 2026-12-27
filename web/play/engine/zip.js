/* The first game in a .zip file, as a file of its own. Everything stays on this device. */

import {crc32} from "./sums.js";

const END = 0x06054B50, ENTRY = 0x02014B50, LOCAL = 0x04034B50;
const LONGEST_END = 22 + 65535, LARGEST = 800 << 20;

const viewOf = async part => new DataView(await part.arrayBuffer());

/* A large free game comes in an archive, as it is much smaller: a disc, a large GBA game, or the
   levels, sounds and pictures for an engine. */
export const unpacked = async file =>
  file.name.endsWith(".zip") ? unzip(file, name => /\.(bin|gba|wad)$/i.test(name)) : file;

/* `wanted` tells by its name whether a file in there is of use. Returns null if none is. */
export async function unzip(file, wanted) {
  const tail = await viewOf(file.slice(-LONGEST_END));
  let end = tail.byteLength - 22;
  while (end >= 0 && tail.getUint32(end, true) !== END) end--;
  if (end < 0) throw new Error("this .zip file is damaged");
  const size = tail.getUint32(end + 12, true), start = tail.getUint32(end + 16, true);
  const list = await viewOf(file.slice(start, start + size));
  for (let at = 0; at + 46 <= list.byteLength && list.getUint32(at, true) === ENTRY;) {
    const [flags, method] = [list.getUint16(at + 8, true), list.getUint16(at + 10, true)];
    const [packed, whole] = [list.getUint32(at + 20, true), list.getUint32(at + 24, true)];
    const check = list.getUint32(at + 16, true);
    const [name, extra, comment] = [28, 30, 32].map(more => list.getUint16(at + more, true));
    const local = list.getUint32(at + 42, true);
    const path = new TextDecoder().decode(new Uint8Array(list.buffer, at + 46,
      Math.min(name, list.byteLength - at - 46)));
    at += 46 + name + extra + comment;
    const short = path.split("/").at(-1);
    if (!wanted(short) || path.startsWith("__MACOSX/")) continue;
    if (flags & 1) throw new Error("the game in this .zip file has a password");
    if (![0, 8].includes(method) || whole > LARGEST)
      throw new Error("this .zip file cannot be opened here. Unpack it first");
    const head = await viewOf(file.slice(local, local + 30));
    if (head.byteLength < 30 || head.getUint32(0, true) !== LOCAL)
      throw new Error("this .zip file is damaged");
    const from = local + 30 + head.getUint16(26, true) + head.getUint16(28, true);
    const data = file.slice(from, from + packed);
    // It says how large it gets, and its checksum. One that gets larger is not believed.
    const parts = [], stream = data.stream();
    let got = 0, sum;
    for await (const part of pieces(method ? stream.pipeThrough(new DecompressionStream("deflate-raw"))
      : stream)) {
      if ((got += part.length) > whole) throw new Error("this .zip file is damaged");
      sum = crc32(part, sum);
      if (method) parts.push(part);
    }
    if (got !== whole || (sum ?? 0) !== check) throw new Error("this .zip file is damaged");
    return method ? new File(parts, short) : new File([data], short);
  }
  return null;
}
/* Not every browser can go through a stream with `for`. */
async function* pieces(stream) {
  const reader = stream.getReader();
  for (;;) {
    const {done, value} = await reader.read().catch(() => {
      throw new Error("this .zip file is damaged");
    });
    if (done) return;
    yield value;
  }
}
