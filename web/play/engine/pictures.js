/* Small PNG files, made without a canvas, as not every browser has one in a worker, and
   packing. `CHORES` can be done anywhere: usually by `history.js`. */

import {crc32} from "./sums.js";

/* Data through one of the browser's own compressors. */
export async function through(stream, data) {
  const writer = stream.writable.getWriter();
  // Damaged data is reported by both ends.
  const written = Promise.all([writer.write(data), writer.close()]).catch(() => {});
  const result = new Uint8Array(await new Response(stream.readable).arrayBuffer());
  await written;
  return result;
}

function chunk(kind, data) {
  const whole = new Uint8Array(data.length + 12), view = new DataView(whole.buffer);
  view.setUint32(0, data.length);
  whole.set([...kind].map(letter => letter.charCodeAt()), 4);
  whole.set(data, 8);
  view.setUint32(data.length + 8, crc32(whole.subarray(4, data.length + 8)));
  return whole;
}

/* A data: address. `pixels` has one number for each dot: red, green, blue, opacity. */
export async function png(pixels, width, height) {
  const row = 4 * width, bytes = new Uint8Array(pixels.buffer, pixels.byteOffset, row * height);
  const lines = new Uint8Array((row + 1) * height);   // each begins with its filter: none
  for (let y = 0; y < height; y++)
    lines.set(bytes.subarray(y * row, (y + 1) * row), y * (row + 1) + 1);
  const head = new Uint8Array(13), view = new DataView(head.buffer);
  view.setUint32(0, width);
  view.setUint32(4, height);
  head.set([8, 6], 8);   // bits, and that there is an opacity
  const data = await through(new CompressionStream("deflate"), lines);
  const file = new Blob([Uint8Array.of(137, 80, 78, 71, 13, 10, 26, 10), chunk("IHDR", head),
    chunk("IDAT", data), chunk("IEND", new Uint8Array())], {type: "image/png"});
  return new FileReaderSync().readAsDataURL(file);
}

/* The mean of the dots that fall together. */
export function smaller(pixels, width, height, wide) {
  if (wide >= width) return {pixels, width, height};
  const high = Math.floor(height * wide / width), out = new Uint32Array(wide * high);
  for (let y = 0; y < high; y++) {
    const top = Math.floor(y * height / high), end = Math.floor((y + 1) * height / high);
    for (let x = 0; x < wide; x++) {
      const left = Math.floor(x * width / wide), right = Math.floor((x + 1) * width / wide);
      let red = 0, green = 0, blue = 0;
      for (let v = top; v < end; v++) {
        for (let u = left; u < right; u++) {
          const dot = pixels[v * width + u];
          red += dot & 255;
          green += dot >> 8 & 255;
          blue += dot >> 16 & 255;
        }
      }
      const count = (end - top) * (right - left);
      out[y * wide + x] = 0xFF000000 | blue / count << 16 | green / count << 8 | red / count;
    }
  }
  return {pixels: out, width: wide, height: high};
}

export const CHORES = {
  /* The checksum at the end of this format shows damage. */
  pack: ({data}) => through(new CompressionStream("gzip"), data),
  unpack: ({data}) => through(new DecompressionStream("gzip"), data),
  picture({pixels, width, height, wide}) {
    const small = smaller(pixels, width, height, wide ?? width);
    return png(small.pixels, small.width, small.height);
  },
};
