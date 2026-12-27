/* A Neo Geo Pocket game saves into its own cartridge, a flash chip. Its emulator hands out no
   memory for that, but its states end with what the game has written there: blocks with their
   addresses, in the form of the `.ngf` files of other emulators. So that is taken out of a state,
   and put into that of a machine which was just switched on. */

const words = text => [...text].map(letter => letter.charCodeAt(0));
const PART = words("FLSH"), NAME = words("flashdata");
const HEAD = 32 + 4 + 1 + NAME.length + 4;   // the part's name and length, then those of its data
const viewOf = data => new DataView(data.buffer, data.byteOffset, data.length);
const found = (data, what, at) => what.every((value, i) => data[at + i] === value);

/* A chip has one of these sizes. A short file lacks the end, where the game wants to save. */
const CHIPS = [512 << 10, 1 << 20, 2 << 20, 4 << 20];
export const chipFor = size =>
  CHIPS.includes(size) ? size : Math.max(size, size > CHIPS[2] ? CHIPS[3] : CHIPS[2]);

/* Whether this is such a list of blocks, as a whole. */
export const isFlash = data => data?.length > 8 && viewOf(data).getUint16(0, true) === 0x53
  && viewOf(data).getUint32(4, true) === data.length;

/* What the game has written, or nothing. */
export function flashOf(state) {
  const view = viewOf(state);
  let at = 32;   // each part has a name of 32 bytes and its length
  while (at + HEAD < state.length && !found(state, PART, at))
    at += 36 + view.getUint32(at + 32, true);
  const data = state.slice(at + HEAD);
  return isFlash(data) && found(state, NAME, at + 37) ? data : new Uint8Array();
}
/* `state` is of a machine that has written nothing. It ends with the length of the list. */
export function withFlash(state, flash) {
  const all = new Uint8Array(state.length + HEAD + flash.length), view = viewOf(all);
  all.set(state);
  view.setUint32(20, all.length, true);
  view.setUint32(state.length - 4, flash.length, true);
  all.set(PART, state.length);
  view.setUint32(state.length + 32, HEAD - 36 + flash.length, true);
  all.set([NAME.length, ...NAME], state.length + 36);
  view.setUint32(state.length + HEAD - 4, flash.length, true);
  all.set(flash, state.length + HEAD);
  return all;
}
