/* How large is what an AI sees, and does it ever change? node training/ranges.mjs <game> [rounds] */
import {gameOf, dice, bit} from "./env.mjs"; import {Sight} from "../web/play/engine/partner.js";
const [id, rounds = 60] = process.argv.slice(2), {about, rules, make} = await gameOf(id), random = dice(7), machine = make(), sight = new Sight(about);
const names = n => n.reduce((s, x) => s | 1 << bit(x), 0), low = new Float32Array(sight.size).fill(99), high = new Float32Array(sight.size).fill(-99), out = new Float32Array(sight.size);
for (let r = 0; r < +rounds; r++) { if (!rules.begin(machine, random)) continue; let b = rules.score(machine.ram);
  for (let step = 0; step < 300; step++) { for (const side of [0, 1]) { sight.look(machine.ram, side, 0, out); out.forEach((v, i) => { low[i] = Math.min(low[i], v); high[i] = Math.max(high[i], v); }); }
    const [p, q] = [0, 1].map(s => names(random() < .7 ? rules.teach(machine.ram, s) : about.actions[random() * about.actions.length | 0])); for (let i = 0; i < 4; i++) machine.run(p, q);
    const now = rules.score(machine.ram); if (rules.judge(b, now).over) break; b = now; } }
let odd = 0; for (let i = 0; i < sight.size; i++) if (high[i] - low[i] < .02 || high[i] > 2.5 || low[i] < -2.5) { odd++; }
console.log(id, "size", sight.size, "odd", odd);
for (const p of sight.parts) { const i = p.to; process.stdout.write(`${i}:${low[i].toFixed(1)}..${high[i].toFixed(1)} `); }
console.log("\nconstant or large:", [...low.keys()].filter(i => high[i] - low[i] < .02 || high[i] > 2.5 || low[i] < -2.5).join(" "));
