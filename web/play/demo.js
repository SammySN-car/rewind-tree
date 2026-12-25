/* The free puzzle in the first view, playing by itself: it rolls, falls through a trap
   door, and time runs back before it tries again. It uses the emulator of the puzzle
   page, one folder up. */

import {FRAMES_PER_SECOND, Game, firstNode} from "../game.js";
import {newRun, search} from "../search.js";
import {Wake} from "./wake.js";

const $ = id => document.getElementById(id);
const [FLOOR, SEED, RULE] = [2, 165, "undo-4"];   // falls early, and goes back far enough
const LENGTH = 1500;       // frames, then it begins again
const GREYS = [0xFFFFFFFF, 0xFFAAAAAA, 0xFF555555, 0xFF000000];

export async function startDemo() {
  const bytes = async path => {
    const answer = await fetch(new URL(path, import.meta.url));
    if (!answer.ok) throw new Error(`${path}: ${answer.status}`);
    return new Uint8Array(await answer.arrayBuffer());
  };
  const [code, rom] = await Promise.all([bytes("../rewind_gb.wasm"),
    bytes("../../roms/libbet/libbet.gb")]);
  const wasm = await WebAssembly.compile(code), wake = new Wake($("demo-wake"),
    $("demo-screen"));
  const paint = $("demo-screen").getContext("2d"), image = paint.createImageData(160, 144);
  const pixels = new Uint32Array(image.data.buffer);
  const calm = matchMedia("(prefers-reduced-motion: reduce)");

  let game, play, run, back = null, rest = 0, last = 0, due = 0;
  let stopped = calm.matches, seen = true;
  function begin() {
    game = new Game(wasm, rom, FLOOR, SEED);
    run = newRun(firstNode(game));
    play = search(game, run, RULE, SEED, LENGTH);
    back = null;
    rest = 20;
  }
  function show() {
    const {picture} = game.timeline;
    for (let i = 0; i < pixels.length; i++) pixels[i] = GREYS[picture[i]];
    paint.putImageData(image, 0, 0);
  }
  function step() {
    const {timeline} = game;
    if (rest) { rest--; return; }
    if (back) {
      const time = Math.max(back.time, timeline.time - 2);
      timeline.goTo({stretch: timeline.stretch, time});
      if (time > back.time) return;
      timeline.goTo(back);
      back = null;
      rest = 18;
      return;
    }
    const {value, done} = play.next();
    if (done) begin();
    else if (typeof value === "number") timeline.play(value, true);
    else {
      // Only straight back; from another branch there is no way that could be shown.
      const straight = value.stretch === timeline.stretch;
      if (straight) back = value;
      else timeline.goTo(value);
      rest = 14;
    }
  }
  function tick(now) {
    requestAnimationFrame(tick);
    if (stopped || !seen || document.hidden || $("hero").hidden || $("front").hidden) {
      last = now;
      return;
    }
    due += Math.min(now - last, 100) * FRAMES_PER_SECOND / 1000;
    last = now;
    if (due < 1) return wake.draw(now);
    for (; due >= 1; due--) step();
    show();
    const going = !!back && !rest;
    $("demo").classList.toggle("back", going);
    $("demo-badge").hidden = !going;
    if (going) wake.add($("demo-screen"), game.timeline.time / FRAMES_PER_SECOND);
    else wake.end(now);
    wake.draw(now);
  }
  const words = () => { $("demo-stop").textContent = stopped ? "Let it play" : "Stop it"; };
  $("demo-stop").addEventListener("click", () => {
    stopped = !stopped;
    words();
  });
  new IntersectionObserver(([entry]) => { seen = entry.isIntersecting; }).observe($("demo"));
  begin();
  for (let i = 0; i < 200; i++) step();   // not the empty first moments
  show();
  words();
  requestAnimationFrame(tick);
}
