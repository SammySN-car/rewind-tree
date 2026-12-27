/* What two players of one game over the internet say to each other. Nothing of the game is ever
   among it: only buttons, checksums and a few words, each with a number of its own.

   Whoever is at the other end may send anything. So a message counts only if its length and
   every number in it are possible, and `read` gives null for all others. */

/* Two pages play together only if this is the same: a checksum of all files here that both need to be
   alike. tests/test_together.py counts it, and says what to write here after a change. */
export const VERSION = 0xDD541067;
export const MOST = 64;      // frames of buttons in one message
export const LARGEST = 17 + 2 * MOST;   // bytes that any message has at most

const HELLO = 1, START = 2, PRESS = 3, CHECK = 4, BACK = 5, ASK = 6, PAUSE = 7, BYE = 8;
const SUM = 32, BUTTONS = 0x3FFF, FRAMES = 1 << 30;
const CLOCK = [1.5e9, 4.2e9];          // seconds that can be a time of day
/* Why both go back in time. */
export const WHY = {asked: 1, restart: 2, repair: 3};

function made(type, length, fill = () => {}) {
  const view = new DataView(new ArrayBuffer(length));
  view.setUint8(0, type);
  fill(view);
  return view.buffer;
}
const small = value => Math.max(-127, Math.min(127, Math.round(value)));

/* `game` and `core` are checksums, as both sides must have the same. */
export const hello = ({game, core}) => made(HELLO, 5 + 2 * SUM, view => {
  view.setUint32(1, VERSION);
  new Uint8Array(view.buffer, 5).set(game);
  new Uint8Array(view.buffer, 5 + SUM).set(core);
});
/* The first player begins, and says which time of day it is in the game. */
export const start = clock => made(START, 5, view => view.setUint32(1, clock));
/* The buttons `held` of the frames from `first` on. `need` is the first frame whose buttons are
   missing from the other side, `now` the frame that comes next here, `lead` how far that seems to
   be ahead, in eighths of a frame, and `room` how many frames too early the other's buttons come. */
export const press = ({turn, first, need, now, lead, room, held}) =>
  made(PRESS, 17 + 2 * held.length, view => {
    view.setUint8(1, turn);
    view.setUint32(2, first);
    view.setUint32(6, need);
    view.setUint32(10, now);
    view.setInt8(14, small(8 * lead));
    view.setInt8(15, small(room));
    view.setUint8(16, held.length);
    held.forEach((bits, i) => view.setUint16(17 + 2 * i, bits));
  });
/* The checksum of the whole machine after a frame. */
export const check = ({turn, frame, sum}) => made(CHECK, 10, view => {
  view.setUint8(1, turn);
  view.setUint32(2, frame);
  view.setUint32(6, sum);
});
/* The first player says that both go back to a frame. What was said before that is void, so
   every way through time has a number, its `turn`. */
export const back = ({turn, frame, why}) => made(BACK, 7, view => {
  view.setUint8(1, turn);
  view.setUint32(2, frame);
  view.setUint8(6, why);
});
/* The second player asks for that. */
export const ask = why => made(ASK, 2, view => view.setUint8(1, why));
export const pause = on => made(PAUSE, 2, view => view.setUint8(1, on ? 1 : 0));
export const bye = () => made(BYE, 1);

const readers = {
  [HELLO]: [5 + 2 * SUM, view => ({type: "hello", version: view.getUint32(1),
    game: new Uint8Array(view.buffer.slice(5, 5 + SUM)),
    core: new Uint8Array(view.buffer.slice(5 + SUM))})],
  [START]: [5, view => {
    const clock = view.getUint32(1);
    return clock > CLOCK[0] && clock < CLOCK[1] && {type: "start", clock};
  }],
  [CHECK]: [10, view => {
    const frame = view.getUint32(2);
    return frame < FRAMES && {type: "check", turn: view.getUint8(1), frame, sum: view.getUint32(6)};
  }],
  [BACK]: [7, view => {
    const frame = view.getUint32(2), why = view.getUint8(6);
    return frame < FRAMES && Object.values(WHY).includes(why)
      && {type: "back", turn: view.getUint8(1), frame, why};
  }],
  [ASK]: [2, view => {
    const why = view.getUint8(1);
    return (why === WHY.asked || why === WHY.restart) && {type: "ask", why};
  }],
  [PAUSE]: [2, view => view.getUint8(1) < 2 && {type: "pause", on: view.getUint8(1) === 1}],
  [BYE]: [1, () => ({type: "bye"})],
};
function readPress(view) {
  if (view.byteLength < 17) return null;
  const count = view.getUint8(16), held = [];
  if (count > MOST || view.byteLength !== 17 + 2 * count) return null;
  const [first, need, now] = [2, 6, 10].map(at => view.getUint32(at));
  if (Math.max(first, need, now) >= FRAMES) return null;
  for (let i = 0; i < count; i++) {
    const bits = view.getUint16(17 + 2 * i);
    if (bits & ~BUTTONS) return null;   // there are no others, least of all somebody else's
    held.push(bits);
  }
  return {type: "press", turn: view.getUint8(1), first, need, now, lead: view.getInt8(14) / 8,
    room: view.getInt8(15), held};
}

/* A message as an object, or null if it is none. Buttons come on the quick way, where some get
   lost, and everything else on the sure one. */
export function read(data, sure) {
  if (!(data instanceof ArrayBuffer) || !data.byteLength || data.byteLength > LARGEST) return null;
  const view = new DataView(data), type = view.getUint8(0);
  if (type === PRESS) return sure ? null : readPress(view);
  const [length, reader] = readers[type] ?? [];
  return sure && length === data.byteLength && reader(view) || null;
}
