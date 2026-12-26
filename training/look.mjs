/* What an AI would see, and whether rounds begin: node training/look.mjs <game> [folder for pictures] */
import {writeFileSync} from "node:fs";
import {deflateSync, crc32} from "node:zlib";
import {dice, gameOf} from "./env.mjs";
import {Sight} from "../web/play/engine/partner.js";

export function png(dots, width, height) {
  const raw = Buffer.alloc(height * (4 * width + 1)), from = Buffer.from(dots.buffer);
  for (let y = 0; y < height; y++)
    from.copy(raw, y * (4 * width + 1) + 1, 4 * width * y, 4 * width * (y + 1));
  const part = (kind, data) => {
    const whole = Buffer.concat([Buffer.from(kind), data]), out = Buffer.alloc(whole.length + 8);
    out.writeUInt32BE(data.length);
    whole.copy(out, 4);
    out.writeUInt32BE(crc32(whole), whole.length + 4);
    return out;
  };
  const head = Buffer.alloc(13);
  head.writeUInt32BE(width);
  head.writeUInt32BE(height, 4);
  head.set([8, 6], 8);
  return Buffer.concat([Buffer.from("89504e470d0a1a0a", "hex"), part("IHDR", head),
    part("IDAT", deflateSync(raw)), part("IEND", Buffer.alloc(0))]);
}

if (process.argv[1]?.endsWith("look.mjs")) {
  const [id, folder] = process.argv.slice(2);
  const {about, rules, make} = await gameOf(id), machine = make(), random = dice(5);
  const sight = new Sight(about), view = new Float32Array(sight.size);
  console.log(sight.size, "numbers,", about.actions.length, "actions");
  for (let i = 0; i < 6; i++) {
    const start = performance.now(), begun = rules.begin(machine, random);
    machine.run(0, 0, true);
    const {core} = machine;
    if (folder) writeFileSync(`${folder}/${id}-${i}.png`, png(core.picture(), core.width, core.height));
    sight.look(machine.ram, 0, 0, view);
    console.log(begun, Math.round(performance.now() - start), "ms", JSON.stringify(rules.score(machine.ram)),
      "largest", Math.max(...view).toFixed(2), Math.min(...view).toFixed(2));
  }
}
