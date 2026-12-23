# Playtest: five Pokémon games

On 23 December 2026, five Claude agents each played one game from a new save with
`python -m rewind_tree.play`. Each looked at screenshots, chose its own button
presses and could rewind to any earlier step. Each had a budget of about 100 to 110
calls. The games were the user's own files; no ROMs, saves or screenshots from them
are in this repository.

| Game | Furthest point | Team | Game time | Battles lost |
|---|---|---|---|---|
| FireRed | Route 3, with the Boulder Badge | Bulbasaur Lv14 | 62 min | 0 |
| Emerald | Rustboro City | Mudkip Lv13, Wingull Lv5 | 71 min | 0 |
| Platinum | City north of Route 202 (Jubilife) | Chimchar Lv9 | 40 min | 1, then rewound and won |
| SoulSilver | Cherrygrove City, rival beaten | Cyndaquil Lv8 | 50 min | none reported |
| Black | Striaton City, at the gym door | Tepig Lv10, Lillipup Lv2 | 73 min | 0 |

Game time is emulated time and includes branches that were abandoned.

## What rewinding was used for

- **A lost battle (Platinum).** Chimchar lost to Barry's Piplup using only Scratch.
  Rewound to the start of the fight, it opened with Leer and won.
- **A costly win (FireRed).** A trainer was beaten with 3 of 39 HP left and another
  close by. Replaying the turn 37 frames later won with 24 HP.
- **Bad luck (SoulSilver).** Waiting before retrying did not avoid being poisoned in
  two tries; running away did.
- **Wrong turns and menu answers** in FireRed, Platinum, SoulSilver and Black.
- **Never, except for testing (Emerald).**

These are single examples, not measurements. There was no comparison run without
rewinding, so this does not show how much rewinding helps. The agents may also know
these games from training.

## What it showed about the tool

- Repeating the same moves from the same step gave identical states in FireRed,
  Platinum, SoulSilver and Black. In Emerald 4 of 528,448 bytes differed, because the
  cartridge clock follows the PC's clock. Pictures and party were still identical.
- Map, position and party values read from memory agreed with the screen in both GBA
  games. The battle flag can lag the picture by a moment.
- Fixed since: moves running on into a battle (GBA only), overlapping calls in one
  session, empty moves, unlabelled picture sheets, and 2 MB saves per DS step (now
  usually a tenth of that).
- Still open: Emerald's clock, stopping at battles on DS, and reading positions on DS.
