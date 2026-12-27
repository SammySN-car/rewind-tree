/* Who plays better? Two networks play rounds, each on both sides:

     node training/match.mjs <game> <first.bin> <second.bin> [rounds] [seconds]

   After a file, "@0.5" makes that one less sure of what it does, and "@2" surer. Instead of a file, "own:3" is the game's own AI of level 3 where it has one, "chance" presses
   anything, and "nobody" nothing. Teammates win nothing against each other: there it is told
   how a round went for both. `--json` says it for programs. */

import {readFileSync} from "node:fs";
import {bit, dice, gameOf} from "./env.mjs";
import {Network, Sight, buttonsOf, turnedIn} from "../web/play/engine/partner.js";

export function playerOf(name, about) {
  if (name === "nobody") return {run: () => null};
  if (name === "chance" || name.startsWith("own:")) return null;
  const [file, sure = 1] = name.split("@"), data = readFileSync(file);
  const network = new Network(new Sight(about), about,
    data.buffer.slice(data.byteOffset, data.byteOffset + data.length));
  return Object.assign(network, {sure: Number(sure)});
}

/* Plays one round and returns what `rules.about` says at its end. */
export function round({about, rules, machine, players, random, seconds = 120, own = 0, see}) {
  if (!rules.begin(machine, random, own)) return null;
  const sights = [0, 1].map(() => new Sight(about)), last = [0, 0];
  const view = new Float32Array(sights[0].size), held = [0, 1].map(turned => buttonsOf(about, turned, bit));
  let before = rules.score(machine.ram), sum = [0, 0];
  for (let step = 0; step < seconds * 60 / about.skip; step++) {
    for (const side of [0, 1]) {
      if (side && own) continue;
      const network = players[side];
      if (!network) last[side] = random() * about.actions.length | 0;
      else {
        const worth = network.run(sights[side].look(machine.ram, side, last[side], view));
        if (!worth) continue;
        const most = Math.max(...worth), sure = network.sure;
        const chances = Array.from(worth, one => Math.exp(sure * (one - most)));
        let left = random() * chances.reduce((all, one) => all + one, 0);
        last[side] = Math.max(0, chances.findIndex(one => (left -= one) < 0));
      }
    }
    const [first, second] = last.map((action, side) => held[turnedIn(machine.ram, about, side)][action]);
    for (let i = 0; i < about.skip; i++) {
      machine.run(first, own ? 0 : second, !!see);
      see?.(machine, step);
    }
    const now = rules.score(machine.ram), {reward, over} = rules.judge(before, now);
    sum = sum.map((all, side) => all + reward[side]);
    before = now;
    if (over) break;
  }
  return {about: rules.about(before), sum};
}

if (process.argv[1]?.endsWith("match.mjs")) {
  const words = process.argv.slice(2).filter(word => word !== "--json");
  const [id, first, second, rounds = 40, seconds = 120] = words;
  const {about, rules, make} = await gameOf(id), machine = make(), random = dice(77);
  const names = [first, second], networks = names.map(name => playerOf(name, about));
  const own = Number(second.split("own:")[1] ?? 0), sums = [0, 0], ends = [0, 0, 0, 0];
  let won = 0, lost = 0, even = 0;
  for (let i = 0; i < rounds; i++) {
    const turned = !own && i % 2 === 1;   // the other way round every second time
    const got = round({about, rules, machine, random, seconds, own,
      players: turned ? [...networks].reverse() : networks});
    if (!got) continue;
    const [mine, theirs] = turned ? [got.sum[1], got.sum[0]] : got.sum;
    for (const [i, one] of got.about.entries()) ends[i] += one;
    sums[0] += mine;
    sums[1] += theirs;
    if (Math.abs(mine - theirs) < 0.2) even++;
    else if (mine > theirs) won++;
    else lost++;
  }
  const all = won + lost + even;
  const result = {won: won / all, even: even / all, lost: lost / all, rounds: all,
    worth: sums.map(sum => sum / all), ends: ends.map(sum => sum / all)};
  console.log(process.argv.includes("--json") ? JSON.stringify(result)
    : `${first} against ${second}: won ${won}, even ${even}, lost ${lost} of ${all} rounds; `
      + `a round was worth ${result.worth.map(one => one.toFixed(2)).join(" and ")}, `
      + `and at its end there was ${result.ends.map(one => one.toFixed(2)).join(", ")}`);
}
