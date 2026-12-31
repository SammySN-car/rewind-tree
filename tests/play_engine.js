/* An engine for tests/test_play_page.py: it speaks like web/play/engine/client.js, but
   draws invented games and keeps its few words in localStorage. */

const SIZES = {GB: [160, 144], GBA: [240, 160], DS: [256, 384], PSX: [320, 240]};
// The page itself knows the buttons of the first three.
const BUTTONS = {PSX: {b: "✕", a: "○", x: "△", y: "□", l: "L1", r: "R1", start: "Start",
  select: "Select", l2: "L2", r2: "R2"}};
const canvas = document.createElement("canvas");
const pen = canvas.getContext("2d", {willReadFrequently: true});
function draw(system, frame, touch) {
  const [w, h] = SIZES[system], high = system === "DS" ? 192 : h;
  if (canvas.width !== w || canvas.height !== h) [canvas.width, canvas.height] = [w, h];
  const colours = {GB: ["#dfe6dc", "#8d9a8f", "#46524c"], DS: ["#7fc0d8", "#7fb096",
    "#295a4b"], GBA: ["#8a7a70", "#4b5c78", "#1a343b"], PSX: ["#1c1a24", "#54432f", "#8a5a2c"]}[system];
  pen.fillStyle = colours[0];
  pen.fillRect(0, 0, w, h);
  pen.fillStyle = "#ffeebe";
  pen.beginPath();
  pen.arc(w * 0.7, high * 0.3, high * 0.11, 0, 7);
  pen.fill();
  for (const row of [1, 2]) {
    pen.fillStyle = colours[row];
    for (let x = 0; x < w; x += 2) {
      const y = high * (0.45 + 0.2 * row + 0.06 * Math.sin((x + frame * row / 2) / 30 + row));
      pen.fillRect(x, y, 2, high - y);
    }
  }
  if (system === "DS") {
    pen.fillStyle = "#e2dec6";
    pen.fillRect(0, 192, 256, 192);
    pen.fillStyle = "#4a76b8";
    if (touch) pen.fillRect(touch.x - 6, 192 + touch.y - 6, 12, 12);
  }
  pen.fillStyle = `rgb(${frame & 255}, ${frame >> 8 & 255}, 77)`;
  pen.fillRect(0, 0, 1, 1);
}
const cover = (system, frame) => { draw(system, frame); return canvas.toDataURL(); };

const FREE = [["lantern", "Lantern Hill", "GB", "Climb a hill before the lights go out."],
  ["kites", "Kite Season", "GBA", "Fly between the houses and land where you began."],
  ["tide", "Low Tide", "DS", "Draw a way over the sand with your finger."],
  ["night-walk", "Night Walk", "GB", "Find the way home.", {kind: "story", short: "horror",
    warning: "This is a horror game. It is not for children."}]];
// A shop with many games, for the shelves and the search.
if (localStorage.getItem("many"))
  for (let i = 1; i <= 24; i++)
    FREE.push([`many-${i}`, `Number ${i}`, ["GB", "GBA"][i % 2], `It is game ${i} of many.`,
      {kind: i <= 14 ? "action" : "racing", ...i % 6 ? {} : {players: 2, together: "coop"},
        ...i === 6 ? {partner: {as: "teammate"}} : {},
        ...i === 7 ? {does: {main: "b", b: "jump", a: "throw"}} : {}}]);
const PARTNER = {as: "teammate", how: "Choose 2 Players in the menu."};
const BYTES = {"night-walk": 20 << 20};
const credit = line => ({author: "A. Nobody", licence: "MIT", line,
  licence_url: "https://example.org/licence", source_url: "https://example.org/"});
const base = {playable: true, problem: null, last_played: null, seconds_played: 0,
  icon: null, patch: null, base: null};
const read = () => JSON.parse(localStorage.getItem("fake") ?? "{}");
const write = all => localStorage.setItem("fake", JSON.stringify(all));
const change = (id, more) => {
  const all = read();
  write({...all, [id]: {...all[id], ...more}});
};
window.engine = {log: [], calls: [], fail: {}, delay: 0, lacks: "", active: null};
const call = (name, ...values) => {
  engine.calls.push([name, ...values]);
  if (engine.fail[name]) throw new Error(engine.fail[name]);
};

export async function support() { return engine.lacks; }
export async function storage() { return {used: 3_400_000, available: 2_000_000_000}; }
export async function games() {
  const all = read();
  return [...FREE.map(([id, title, system, line, more]) => ({...base, ...more, id, title, system,
    file: `fake/${id}.gb`, bytes: BYTES[id] ?? 4000, cover: cover(system, 90), own: false, needs_file: false, credit: credit(line),
    ...all[id]})),
    ...Object.entries(all).filter(([, game]) => game.own).map(([id, game]) =>
      ({...base, id, cover: cover(game.system, 200), needs_file: !game.kept, ...game}))];
}
export async function saves() {
  return [0, 1, 2].map(n =>
    ({n, when: new Date(2025, 0, 9 - n, 9, 30).toISOString(), unfinished: n === 1}));
}
export async function inspect(file, patch, progress, {signal} = {}) {
  signal?.addEventListener("abort", () => call("stopped", file.name));
  call("inspect", file.name, patch?.name ?? null);
  for (const part of [0.2, 0.6]) {
    progress?.({text: "Reading", part});
    await new Promise(done => setTimeout(done, engine.delay));
  }
  const words = await file.text();
  if (words.startsWith("endless")) await new Promise(() => {});
  if (words.startsWith("free")) {
    const [id, title, system] = FREE.find(([id]) => id === words.trim().split(" ")[1]);
    return {ok: true, id, title, system, problem: null, warning: null};
  }
  if (words.startsWith("broken"))
    return {ok: false, problem: "This file is cut off. Copy it again from where you had it."};
  const system = {gb: "GB", gbc: "GB", gba: "GBA", nds: "DS", exe: "PSX"}[file.name.split(".").pop()];
  return {ok: true, id: `own-${words.trim()}${patch ? "-patched" : ""}`, system, problem: null,
    title: file.name.replace(/\.\w+$/, "") + (patch ? " (patched)" : ""),
    warning: patch?.name.endsWith(".ips")
      ? "An IPS patch cannot tell whether this is the right original." : null};
}
export async function remember(id, on) {
  call("remember", id, on);
  change(id, {kept: on});
}
export async function forget(id) {
  call("forget", id);
  const all = read();
  delete all[id];
  write(all);
}
export async function exportSave(id, n, when) {
  call("export", id, n ?? null, ...when ? [when] : []);
  return new Blob(["save"]);
}
export async function importSave(id, file) { call("import", id, await file.text()); }

export async function open(what) {
  call("open", typeof what === "string" ? what : what.file.name);
  let id = what, about = read()[id] ?? FREE.map(([id, title, system]) =>
    ({id, title, system})).find(game => game.id === id);
  if (typeof what !== "string") {
    const found = await inspect(what.file, what.patch);
    ({id} = found);
    about = {title: found.title, system: found.system,
      own: !FREE.some(([free]) => free === id), bytes: what.file.size};
  }
  const {title, system} = about, [width, height] = SIZES[system];
  change(id, {...about, last_played: new Date().toISOString(), seconds_played: 60});
  const seen = {frame: read()[id].frame ?? 0, paused: false, rewinding: false, speed: 1,
    sound: true, touch: null, moments: [], second: "nobody", waits: null};
  seen.newest = seen.frame;
  const tell = message => { if (!seen.closed) channel.onmessage?.(message); };
  const status = () => tell({type: "status", paused: seen.paused, rewinding: seen.rewinding,
    speed: seen.speed, sound: seen.sound, second: seen.second,
    waits: seen.waits, frame: seen.frame, oldest: 0, newest: seen.newest,
    history_bytes: 0});
  const show = () => {
    draw(system, seen.frame, seen.touch);
    const data = new ArrayBuffer(12 + 4 * width * height), head = new DataView(data);
    head.setUint8(0, 1);
    head.setUint8(1, +seen.rewinding);
    head.setUint16(2, width, true);
    head.setUint16(4, height, true);
    head.setUint32(8, seen.frame, true);
    new Uint8Array(data, 12).set(pen.getImageData(0, 0, width, height).data);
    tell(data);
  };
  const thumb = frame => tell({type: "thumb", frame, png: cover(system, frame)});
  const act = {
    pause: ({on}) => { seen.paused = on; }, speed: ({value}) => { seen.speed = value; },
    sound: ({on}) => { seen.sound = on; }, rewind: ({on}) => { seen.rewinding = on; },
    touch: ({x, y}) => { seen.touch = x === null ? null : {x, y}; },
    second: ({who, level}) => {
      seen.second = /ai|both/.test(who) ? `${who} ${level}` : who;
      seen.waits = /ai|both/.test(who) ? true : null;
    },
    seek: ({frame}) => { [seen.frame, seen.paused] = [frame, true]; show(); },
    moment: ({do: what}) => {
      if (what === "save" && engine.fail.moment)
        return tell({type: "note", text: engine.fail.moment});
      if (what === "save") seen.moments.push({n: seen.moments.length + 1, auto: false,
        frame: seen.frame, when: new Date().toISOString(), picture: canvas.toDataURL()});
      tell({type: "moments", list: seen.moments});
      if (what === "save") tell({type: "note", text: "Moment kept."});
    },
  };
  const channel = {
    send(message) {
      engine.log.push(message);
      act[message.type]?.(message);
      status();
    },
    close() {
      if (seen.closed) return;
      seen.closed = true;
      clearInterval(clock);
      if (engine.active?.seen === seen) engine.active = null;
      if (read()[id]) change(id, {frame: seen.frame});
      return engine.farewell ?? null;
    },
  };
  let due = performance.now(), clock = 0, ticks = 0;
  const begin = () => {
    tell({type: "ready", title, system, buttons: BUTTONS[system], width, height, fps: 60, resumed: seen.frame > 0,
      id, ...FREE.find(([free]) => free === id)?.[4]?.players > 1
        ? {players: 2, partner: PARTNER} : {}});
    tell({type: "moments", list: []});
    for (let frame = 0; frame <= seen.frame; frame += 300) thumb(frame);
    show();
    status();
    due = performance.now();
    clock = setInterval(() => {
      for (let n = 0; performance.now() >= due && n < 4; n++) {
        due += 1000 / 60;
        if (seen.rewinding) seen.frame = Math.max(0, seen.frame - 2);
        else if (seen.paused) continue;
        else {
          seen.newest = seen.frame += seen.speed;
          if (seen.frame % 300 < seen.speed) thumb(seen.frame);
        }
        show();
        if (++ticks % 6 === 0) status();
      }
    }, 4);
  };
  engine.active = {seen, tell, id};
  setTimeout(() => tell({type: "progress", text: "Unpacking the emulator", part: 0.4}), 0);
  setTimeout(begin, engine.delay + 5);
  return channel;
}
