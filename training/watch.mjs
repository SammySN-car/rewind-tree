/* How long is there nothing to see when two AIs play and nobody presses a button?

     node training/watch.mjs <game> [level or file.bin] [minutes] [seeds, as in 1,2,3]

   It plays as the page does, from switching on, and tells the longest time without a round and
   how often the machine had to be switched on again. */

import {fileURLToPath} from "node:url";
import {dice, gameOf} from "./env.mjs";
import {playerOf} from "./match.mjs";
import {Company} from "../web/play/engine/company.js";

const [id, level = "3", minutes = 15, seeds = "1,2,3"] = process.argv.slice(2);
const {about, make} = await gameOf(id), file = /^\d$/.test(level)
  ? fileURLToPath(new URL(`../web/play/partners/${id}-${level}.bin`, import.meta.url)) : level;
const network = playerOf(file, about);
if (/^\d$/.test(level)) network.sure = about.sure?.[level - 1] ?? 1;
const least = seconds => seconds.toFixed(1).padStart(6);

for (const seed of seeds.split(",")) {
  const {core, blind} = make(), {fps} = core;
  const company = new Company({about, network, sides: [0, 1], fps, random: dice(Number(seed))});
  core.plug(2);
  company.arrived({frame: 0, born: 0});
  let on = false, played = 0, still = 0, longest = 0, at = 0, rounds = 0, again = 0;
  for (let frame = 0; frame < minutes * 60 * fps; frame++) {
    const held = company.next(core.ram(), 0, frame);
    core.blind = blind;
    core.run({held, touch: -1, clock: 1.7e9 + Math.floor(frame / fps)}, false);
    const plays = company.waits === false;
    if (plays && !on) rounds++;
    still = plays ? 0 : still + 1;
    if (still > longest) [longest, at] = [still, frame];
    played += plays;
    on = plays;
    if (!company.stuck) continue;
    again++;
    core.start(null, 1.7e9);
    company.arrived({frame: frame + 1, born: frame + 1});
  }
  console.log(`${id} ${level} seed ${seed}: at most${least(longest / fps)} s without a round (at `
    + `${(at / fps / 60).toFixed(1)} min), ${rounds} rounds in `
    + `${Math.round(100 * played / fps / 60 / minutes)} % of the time, switched on again ${again} times`);
}
