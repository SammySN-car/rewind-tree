/* What this page says about the free games beyond their list: where they stand, and what
   somebody should know before one starts. */

export const KINDS = {
  story: "Stories and adventures", action: "Action", puzzle: "Puzzles and planning",
  music: "Music", more: "More games",
};
const FLASHING = "It has flashing lights, which can cause seizures in people with "
  + "photosensitive epilepsy.";
const ABOUT = {
  "infinity": {kind: "story"},
  "dawn-will-come": {kind: "story", short: "horror",
    warning: "This is a horror game. It is not for children."},
  "europa-rescue": {kind: "story"},
  "feline": {kind: "story"},
  "annalog": {kind: "story"},
  "duckslayer-adventures": {kind: "story"},
  "noonlight-paradox": {kind: "action"},
  "delve": {kind: "action",
    hint: "It cannot save by itself here, but your place and your moments are kept."},
  "tobu-tobu-girl-deluxe": {kind: "action"},
  "the-purple-night": {kind: "action"},
  "nova-the-squirrel": {kind: "action"},
  "miniplanets": {kind: "action"},
  "thwaite": {kind: "action", short: "flashing lights", warning: FLASHING},
  "stargunner": {kind: "action"},
  "rhde": {kind: "puzzle"},
  "concentration-room": {kind: "puzzle"},
  "knight-owls": {kind: "puzzle"},
  "ucity": {kind: "puzzle"},
  "libbet": {kind: "puzzle"},
  "gothicvania-cemetery": {kind: "action"},
  "circuit-dominion": {kind: "puzzle"},
  "bot-manager": {kind: "action"},
  "tree-jumper": {kind: "action"},
  "turtle-bay": {kind: "action"},
  "2048": {kind: "puzzle"},
  "blind-jump": {kind: "story"},
  "labirinth": {kind: "story"},
  "dorotea": {kind: "story", short: "flashing lights",
    warning: FLASHING},
  "scorching-light": {kind: "story", short: "horror",
    warning: "This is a horror game. It is not for children."},
  "super-tilt-bro": {kind: "action"},
  "dusky-dungeon": {kind: "action"},
  "voxelburg": {kind: "action"},
  "the-hat-chooses-the-wizard": {kind: "action"},
  "shock-lobster": {kind: "action"},
  "galactic-quest": {kind: "puzzle"},
  "ucity-advance": {kind: "puzzle"},
  "airaki": {kind: "puzzle"},
  "the-stacks": {kind: "story"},
  "astro-wing-starfighter": {kind: "action"},
  "cheril-perils-classic": {kind: "action"},
  "jet-paco": {kind: "action"},
  "sgt-helmet-training-day": {kind: "action"},
  "suta-suta-counterattack": {kind: "action"},
  "suta-suta-invasion": {kind: "action"},
  "vuengine-platformer-demo": {kind: "action"},
  "waternet": {kind: "puzzle"},
  "beatbeast": {kind: "music", short: "flashing lights", warning: FLASHING},
  "rhythm-land": {kind: "music"},
};
export const about = game => ({kind: "more", ...ABOUT[game.id]});

/* The games of each kind that has any, in the order above. */
export function shelves(games) {
  return Object.entries(KINDS).map(([kind, title]) =>
    ({kind, title, games: games.filter(game => about(game).kind === kind)}))
    .filter(shelf => shelf.games.length);
}
