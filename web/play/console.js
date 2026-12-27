/* How each console looks: the frame of its picture, the colours and places of its buttons,
   and what its own screen did to a picture.

   `case` is around the picture and `trim` its thin line. `faces` are the colours of a, b, x
   and y, or one for all. `pad` says where these stand: "slope" is two of them with the right
   one higher, "row" two side by side, "cross" four, "six" two rows of three, "one" a single
   large one. `line` is how wide a television showed one line of the picture, where one is as
   high as a dot; without it a dot is square. `screen` is "tv", "lcd" or "monitor", and without
   it nothing is drawn over the picture. `tint` are the darkest and lightest colour of a screen
   that had no others. A monitor has a lamp in the colour of `trim`, where the others have a line.
   `whole` is for pictures of so few dots that one larger than another is seen. */

const TV = {screen: "tv", line: 2048 / 7}, ATARI = {screen: "tv", line: 1920 / 7};
const LCD = {screen: "lcd"};
/* The picture of a computer filled a screen of 4 by 3, however many dots it had. */
const monitor = lines => ({screen: "monitor", line: lines * 4 / 3});
const SIGNS = {"✕": "Cross", "○": "Circle", "△": "Triangle", "□": "Square"};

export const LOOKS = {
  GB: {...LCD, name: "Game Boy", case: "#6d6c78", trim: "#b03a72", faces: "#a02a62",
    pad: "slope", tint: ["#1d3a1e", "#a3b52c"]},
  GBA: {...LCD, name: "Game Boy Advance", case: "#3f3a86", trim: "#8f89d8",
    faces: "#d9d6ea", pad: "slope"},
  DS: {...LCD, name: "Nintendo DS", case: "#c5cad1", trim: "#8d949f", faces: "#f3f4f6",
    pad: "cross"},
  NES: {...TV, name: "Nintendo Entertainment System", case: "#28282b", trim: "#d02a35",
    faces: "#c4222d", pad: "row"},
  SNES: {...TV, name: "Super Nintendo", case: "#c7c4cf", trim: "#6a5fa8",
    faces: {a: "#c3243b", b: "#e2b007", x: "#2f5fc4", y: "#1c8a50"}, pad: "cross"},
  MD: {...TV, name: "Mega Drive", case: "#17171a", trim: "#c23b3b", faces: "#2c2c32",
    pad: "six"},
  SMS: {...TV, name: "Master System", case: "#1b1b1e", trim: "#e03a34", faces: "#303036",
    pad: "row"},
  GG: {...LCD, name: "Game Gear", case: "#23252c", trim: "#3f7fd6", faces: "#3a3d48",
    pad: "row", line: 192},
  SG: {...TV, name: "SG-1000", case: "#d9d4c6", trim: "#2a5aa6", faces: "#2a5aa6",
    pad: "row"},
  PCE: {...TV, name: "PC Engine", case: "#e9e5da", trim: "#e0592a", faces: "#5c5a57",
    pad: "row"},
  PSX: {...TV, name: "PlayStation", case: "#b9bbc0", trim: "#5b5e68",
    faces: {a: "#e2574f", b: "#6d9ee0", x: "#38b58f", y: "#dd86b4"}, pad: "cross", line: 320},
  A26: {...ATARI, name: "Atari 2600", case: "#6b3f1f", trim: "#e2902f", faces: "#d6401f",
    pad: "one"},
  A78: {...ATARI, name: "Atari 7800", case: "#2a2a2d", trim: "#b9bcc2", faces: "#d6401f",
    pad: "row"},
  LYNX: {...LCD, name: "Atari Lynx", case: "#3b3e45", trim: "#e2a02f", faces: "#5a5f6b",
    pad: "row"},
  NGP: {...LCD, name: "Neo Geo Pocket", case: "#33477f", trim: "#c7ccda", faces: "#c7ccda",
    pad: "row"},
  WS: {...LCD, name: "WonderSwan", case: "#2c7f86", trim: "#a9dfe0", faces: "#d8eeee",
    pad: "row"},
  VB: {...LCD, name: "Virtual Boy", case: "#16090b", trim: "#e0162b", faces: "#b3122a",
    pad: "slope"},
  PM: {...LCD, name: "Pokémon mini", case: "#5fb7a5", trim: "#f2d23c", faces: "#f2d23c",
    pad: "slope"},
  SV: {...LCD, name: "Watara Supervision", case: "#8f9297", trim: "#3a62a8",
    faces: "#3a62a8", pad: "row", tint: ["#23382c", "#b9c06a"]},
  W4: {name: "WASM-4", case: "#306850", trim: "#e0f8cf", faces: "#86c06c", pad: "row",
    whole: true},
  ARDU: {name: "Arduboy", case: "#1c1d20", trim: "#e8e9ec", faces: "#c9ccd2", pad: "slope",
    whole: true},
  JNB: {...monitor(256), name: "Jump 'n Bump", case: "#d9d0b8", trim: "#4fbf3a",
    faces: "#5f9e3c", pad: "one"},
  DOOM: {...monitor(200), name: "Doom engine", case: "#25262a", trim: "#f0a020",
    faces: {a: "#55585f", b: "#a82a1e", x: "#55585f", y: "#55585f"}, pad: "cross"},
};

const parts = colour => [1, 3, 5].map(at => parseInt(colour.slice(at, at + 2), 16));
const light = colour => {
  const [r, g, b] = parts(colour).map(value => value / 255)
    .map(value => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
/* Black or white, whichever is easier to read on it. */
export const on = colour => light(colour) > 0.179 ? "#000000" : "#ffffff";

/* The frame, the colours, and every button at its place. */
export function dress(play, pads, system, buttons) {
  const look = LOOKS[system], {faces} = look, side = pads.querySelector(".faces");
  const set = (element, name, value) => element.style.setProperty(name, value);
  set(play, "--case", look.case);
  set(play, "--on-case", on(look.case));
  set(play, "--trim", look.trim);
  play.dataset.pad = look.pad;
  play.dataset.screen = look.screen;
  play.dataset.made = look.name;
  const find = name => pads.querySelector(`[data-hold=${name}]`);
  const six = look.pad === "six", [left, right] = pads.querySelectorAll(".pad");
  // Six buttons stand together under one thumb. Else l and r are for the first fingers.
  if (six) side.prepend(find("l"), find("x"), find("r"));
  else {
    left.prepend(find("l2"), find("l"));
    right.prepend(find("r2"), find("r"));
    // Only four at a cross need x and y there. What a console has besides two is small.
    for (const name of ["y", "x"])
      (look.pad === "cross" ? side : right).prepend(find(name));
  }
  for (const name of ["l", "r", "a", "b", "x", "y", "l2", "r2"]) {
    const button = find(name), face = side.contains(button);
    button.classList.toggle("small", !face);
    button.classList.toggle("face", face);
    const colour = faces[name] ?? (typeof faces === "string" ? faces : look.case);
    set(button, "--colour", colour);
    set(button, "--on-colour", on(colour));
  }
  for (const [name, text] of Object.entries(buttons)) {
    find(name)?.classList.toggle("long", text.length > 2);
    if (find(name)) find(name).ariaLabel = SIGNS[text] ?? text;
    find(name)?.classList.toggle("sign", text in SIGNS);
  }
}

/* What the console's own screen did to a picture, drawn over it once it is large. */
export function overlay(system, plain) {
  const {screen, tint} = LOOKS[system] ?? {};
  const tile = (across, down) => {
    const [w, h] = [across, down].map(size => Math.max(1, Math.round(size)));
    const canvas = Object.assign(document.createElement("canvas"), {width: w, height: h});
    const c = canvas.getContext("2d");
    c.fillStyle = screen === "tv" ? "#00000059" : "#00000030";
    const thick = size => Math.max(1, Math.round(size / (screen === "tv" ? 3 : 5)));
    if (h > 2) c.fillRect(0, h - thick(h), w, thick(h));
    if (screen === "lcd" && w > 2) c.fillRect(w - thick(w), 0, thick(w), h - thick(h));
    return canvas;
  };
  return (c, small) => {
    if (!screen) return;
    const {width, height} = c.canvas;
    if (tint && plain) {   // from grey to between the two colours
      const [dark, bright] = tint.map(parts);
      c.globalCompositeOperation = "multiply";
      c.fillStyle = `rgb(${bright.map((value, i) => value - dark[i])})`;
      c.fillRect(0, 0, width, height);
      c.globalCompositeOperation = "lighter";
      c.fillStyle = tint[0];
      c.fillRect(0, 0, width, height);
      c.globalCompositeOperation = "source-over";
    }
    c.fillStyle = c.createPattern(tile(width / small.width, height / small.height), "repeat");
    c.fillRect(0, 0, width, height);
  };
}
