# Freely licensed Game Boy homebrew for a save/rewind exploration AI, and the legal points

State as of 23 December 2026. Method: licence files, READMEs, build files and source headers were read directly from the repositories. No ROM was opened, run or deliberately downloaded. ROM sizes come from GitHub file listings. Nothing here was tested in an emulator at that stage. **Corrected since:** Libbet's source was re-read and its published ROM examined, which changed the Libbet entries on dead ends, floor sizes and RAM addresses. This is general information, not legal advice.

"Verified" means the licence text or README statement was read directly. "Unverified" means it was not found or could not be opened.

## Which open-source DMG-compatible homebrew games exist?

### Takeaway
There is a good supply. Homebrew Hub's database holds about 1,379 entries, and roughly 100 games in it list a licence or a repository. Ten games are worth shortlisting, two more are usable with caveats. µCity must be dropped because it is Color-only.

### Cited Findings

**Source of the candidate list**
- The Homebrew Hub database is a public GitHub repository with one folder and one `game.json` per entry (platform, licence, repository, files). It was last updated on 12 December 2026 — [gbdev/database](https://github.com/gbdev/database)
- In that database `platform: GB` means the *minimum* requirement, so dual-mode (DMG + Color) games are also marked `GB` — [CONTRIBUTING.md](https://github.com/gbdev/database/blob/master/CONTRIBUTING.md)
- The database's licence field is contributor-supplied and can be wrong or incomplete. Example: it lists 5-Mazes as CC-BY-SA 4.0 ([database entry](https://github.com/gbdev/database/tree/master/entries/5-mazes)), while GitHub detects an MIT licence in the game's repository ([repo](https://github.com/godai78/5-Mazes)). Always check the repository itself.

**Ranked shortlist (rank = overall suitability, combining AI fit and licence safety)**

| # | Game | Genre | Code licence | Asset licence | Mapper / ROM / cart RAM | DMG? | Prebuilt ROM |
|---|---|---|---|---|---|---|---|
| 1 | Libbet and the Magic Floor | Puzzle | zlib (verified) | Same; README applies zlib to the whole program (verified) | ROM only / 32 KB / none | Yes (SGB + Color extras) | Yes, v0.08 |
| 2 | Tobu Tobu Girl | Arcade platformer | MIT (verified) | CC BY 4.0, stated explicitly for images, text, sound, music (verified) | MBC1+RAM+battery / 256 KB / 8 KB | Yes | Yes, itch.io |
| 3 | Big2Small | Sokoban-like puzzle | GPL-3.0-or-later (verified) | Not separately stated; site says some art/music is CC0 or public domain | MBC5+RAM+battery / 64 KB / 8 KB | Yes (dual) | Yes, v1.0.0 |
| 4 | 2048-gb | Puzzle / score | zlib (verified) | Not separately stated; tiles by "beware" | MBC1+RAM+battery / 32 KB / header RAM code 1 | Yes | Yes (author's site, Homebrew Hub) |
| 5 | Sushi Nights | Grappling-hook platformer | MIT (verified) | Not separately stated; assets made by the credited team | Mapper unverified / 128 KB / unverified | Yes (.gb) | Yes, itch.io |
| 6 | Waternet | Pipe puzzle | MIT (verified) | Not separately stated; README says author made tiles and music | MBC5+RAM+battery / 32 KB / 8 KB | Yes (dual) | Yes, v1.0 |
| 7 | Geometrix | Match-3 score | GPL-3.0-or-later (verified) | Not separately stated | MBC5+RAM+battery / 32 KB / 8 KB | Yes (dual) | Yes, in repo |
| 8 | CrossConnect | Numberlink puzzle | MIT (verified) | Third-party font WitchFont8: terms **unverified** | MBC5+RAM+battery / 32 KB / 8 KB | Yes (dual) | Yes, v1.0 |
| 9 | Shock Lobster | Runner / combat score | zlib (verified) | **Mixed** third-party art, fonts, music; one track CC BY 4.0, others not stated in README | MBC1+RAM+battery / 32 KB / 8 KB | Yes | Yes, v3 |
| 10 | Carazu | Platformer | GPL-3.0 (verified) | Not separately stated | MBC1+RAM+battery in source; ROM size conflicts, see below | Yes (DMG header) | Yes, Homebrew Hub |
| 11 | Skeleton Crew | Micro RPG | MIT (verified) | Music by Nikku4211: terms **unverified** | Mapper unverified / 64 KB / has battery save | Yes | Yes, itch.io |
| 12 | Slime Trials | Swinging platformer | MIT (verified) | **Problem**: music modified from a paid asset pack | MBC5+RAM+battery / 128 KB / header RAM option 4 | Yes | Yes, itch.io |

**Evidence per game**
- **Libbet**: zlib — [LICENSE](https://github.com/pinobatch/libbet/blob/master/LICENSE). "Copyright 2002, 2012 Martin Korth; 2018, 2024 Damian Yerrick… subject to the terms of the zlib License" — [README](https://github.com/pinobatch/libbet#legal). The port of Korth's "Magic Floor" was made with Korth's permission — [note_from_nocash.md](https://github.com/pinobatch/libbet/blob/master/05-burndown/note_from_nocash.md). Cartridge type `ROM`, and the build writes `libbet.map` and `libbet.sym` — [makefile](https://github.com/pinobatch/libbet/blob/master/makefile). Repo active in July 2026; release v0.08 is a 32,768-byte .gb — [releases](https://github.com/pinobatch/libbet/releases)
- **Tobu Tobu Girl**: "source code… MIT", "All assets (images, text, sound and music) are licensed under CC BY 4.0" — [README](https://github.com/SimonLarsen/tobutobugirl#license); itch.io repeats both licences, name-your-own-price — [itch.io](https://tangramgames.itch.io/tobutobugirl). Link flags `-yt3 -yo16 -ya1` (MBC1+RAM+battery, 16 banks, 1 RAM bank) — [Makefile](https://github.com/SimonLarsen/tobutobugirl/blob/master/Makefile). A dual-mode Deluxe version has the same licences and a committed `tobudx.sym` symbol file — [tobutobugirl-dx](https://github.com/SimonLarsen/tobutobugirl-dx)
- **Big2Small**: GPLv3 or later — [README](https://github.com/mdsteele/big2small#license). Header: `CART_COMPATIBLE_DMG_GBC`, MBC5+RAM+battery, 64 KB, 8 KB SRAM — [header.asm](https://github.com/mdsteele/big2small/blob/main/src/header.asm). 40 puzzles; art thanks to ArMM1998 and Pixel Pete — [game site](https://mdsteele.games/big2small/)
- **2048-gb**: zlib — [LICENSE](https://github.com/Sanqui/2048-gb/blob/master/LICENSE). "Tile graphics made by beware"; author links a prebuilt ROM that "may not be the latest build" — [README](https://github.com/Sanqui/2048-gb). MBC type 3; build writes `2048.sym` — [Makefile](https://github.com/Sanqui/2048-gb/blob/master/Makefile). The original web game is MIT — [2048 LICENSE](https://github.com/gabrielecirulli/2048/blob/master/LICENSE.txt)
- **Sushi Nights**: MIT, (c) 2021 Zalo — [LICENSE](https://github.com/Zal0/SushiNights/blob/master/LICENSE). Free ROM of about 128 KB, "No generative AI was used" — [itch.io](https://zalo.itch.io/sushi-nights)
- **Waternet**: MIT — [LICENSE](https://github.com/joyrider3774/waternet/blob/main/LICENSE). README: author created tiles and music; needs an "MBC5 type cartridge with at least 32KB Rom + 8k RAM + BATTERY"; shown running on an original Game Boy; the *cartridge label* art uses third-party images (avoid reusing the label) — [README](https://github.com/joyrider3774/waternet)
- **Geometrix**: GPL v3 or later, "compatible with all models of Game Boy" — [readme](https://github.com/AntonioND/geometrix). The database marks it `GBC`, but the header flag is `$80` "DMG+GBC compatible" — [init.asm](https://github.com/AntonioND/geometrix/blob/master/source/engine/init.asm). GitHub copy is archived; the README points to [Codeberg](https://codeberg.org/SkyLyrac/geometrix)
- **CrossConnect**: MIT — [LICENSE](https://github.com/QuinnPainter/CrossConnect/blob/main/LICENSE). "Intended for the Game Boy Color, but is also playable on the regular Game Boy"; font is WitchFont8 by Lavenfurr — [README](https://github.com/QuinnPainter/CrossConnect). The linked font page returned HTTP 404 when checked.
- **Shock Lobster**: zlib — [LICENSE](https://github.com/tbsp/shock-lobster/blob/master/LICENSE). README credits LuckyCassette art, MinimalPixel and Electrox fonts, and music by DeerTears, Tomas Danko (CC BY 4.0) and Tronimal — [README](https://github.com/tbsp/shock-lobster). MBC `0x03`, SRAM `0x02` — [project.mk](https://github.com/tbsp/shock-lobster/blob/master/project.mk)
- **Carazu**: "Licensed under GPLv3" — [README](https://github.com/mholtkamp/carazu). **Conflict**: the source header declares 64 KB ([main.asm](https://github.com/mholtkamp/carazu/blob/master/src/main.asm)), but the Homebrew Hub ROM is 262,144 bytes ([entry](https://github.com/gbdev/database/tree/master/entries/carazu)). The public ROM may not match the public source.
- **Skeleton Crew**: MIT — [LICENSE](https://github.com/chrislewisdev/skeleton-crew/blob/main/LICENSE). Music by Nikku4211; "Other code/art assets were produced myself" — [README](https://github.com/chrislewisdev/skeleton-crew)
- **Slime Trials**: MIT repo — [LICENSE](https://github.com/Canite/SlimeTrials/blob/main/LICENSE). Music and effects are "slightly modified from the Metroid Asset Pack by Beatscribe" — [itch.io](https://canight.itch.io/slime-trials). A search result lists Beatscribe's Metroid-style pack at a $7.50 minimum; its licence terms were not found, and the page returned HTTP 404 when opened directly — [asset pack](https://beatscribe.itch.io/metroid-style-music-and-sfx-asset-pack)

**Considered and not shortlisted**
- **µCity**: Game Boy Color only. "A direct port… to the monochrome Game Boy isn't possible" — [README](https://github.com/AntonioND/ucity). GPL-3.0-or-later per [database](https://github.com/gbdev/database/tree/master/entries/ucity).
- **Porklike GB** (roguelike): the best genre fit, but not fully free. "The source of the Gameboy port is… MIT licensed. All game content is owned by the original copyright holders" — [README](https://github.com/binji/porklike.gb). The port was made "with permission from Krystian Majewski" — [itch.io](https://binji.itch.io/porklikegb). The original page states no licence and says enemy art is used with the artist's permission — [Porklike](https://krystman.itch.io/porklike).
- **Adjustris** (falling blocks): CC0 for the software — [README](https://github.com/tbsp/Adjustris), cartridge type `$13`, DMG only — [header.asm](https://github.com/tbsp/Adjustris/blob/master/src/header.asm). Held back because of the Tetris look-and-feel risk (see legal section).
- **Tuff**: assembly code MIT, but "all graphics, characters, sounds and maps… All rights reserved" (the README also contains GPL text, so it is internally inconsistent) — [README](https://github.com/BonsaiDen/Tuff.gb).
- **flappy-boy-asm**: no licence file found in the repository — [repo](https://github.com/bitnenfer/flappy-boy-asm).
- **Bustfree!** (brick breaker): MIT, but "in a very early state" — [README](https://github.com/adamsmasher/bustfree).
- **Dawn Will Come** (GB Studio): code MIT, art and music CC BY 4.0 — [README](https://github.com/eishiya/DawnWillCome); the ROM is 2 MB — [database](https://github.com/gbdev/database/tree/master/entries/dawn-will-come).
- **GB Corp.**: MIT and well commented, but it is an idle game — [README](https://github.com/drludos/GBcorp).

### Inferences
- No fully free, verified roguelike was found. Skeleton Crew is the nearest DMG alternative. Porklike would need written permission first.
- "MIT/zlib/GPL file in the repo, assets not mentioned" is normal in this scene. The usual reading is that the licence covers everything the author owned, but it cannot license third-party art or music the author only borrowed.

### Gaps
- Mapper types for Sushi Nights and Skeleton Crew were not confirmed (set by engine defaults).
- WitchFont8, Electrox, MinimalPixel, Lucky Bestiary and Nikku4211's music terms are unverified.
- The itch.io ROMs may be newer than the repository source. No hashes were compared.
- Only about 25 of the ~100 candidate games were opened in detail.

## How easy is it to find RAM addresses?

### Takeaway
Easy for almost all of them, because source is available and most builds emit a symbol or map file. The symbol file is usually not shipped with the ROM. Either build it yourself and check the build matches the ROM you use, or find the addresses in the published ROM by matching instruction patterns from the source. The second way worked for Libbet without rebuilding the game.

### Cited Findings
- **Libbet**: named variables such as `floor_map`, `floor_width`, `floor_height`, `max_score`, `cur_score` — [floormodel.z80](https://github.com/pinobatch/libbet/blob/master/src/floormodel.z80), and `cur_floor` — [main.z80](https://github.com/pinobatch/libbet/blob/master/src/main.z80). Their addresses in the published v0.08 ROM have since been found by matching instruction patterns from this source, with no rebuild (done for this project, not a published list).
- **Big2Small**: one 256-byte-aligned block holds the whole puzzle state, plus move counter, selected animal and legal-move bitfield (`Ram_PuzzleState_puzz`, `Ram_PuzzleNumMoves_bcd16`, `Ram_SelectedAnimal_u8`, `Ram_MoveDirs_u8`) — [puzzstate.asm](https://github.com/mdsteele/big2small/blob/main/src/puzzstate.asm). Each puzzle also stores a par value — [puzzle.inc](https://github.com/mdsteele/big2small/blob/main/src/puzzle.inc). The Makefile produces a symbol file — [Makefile](https://github.com/mdsteele/big2small/blob/main/Makefile)
- **Tobu Tobu Girl**: C globals for `player_x`, `player_y`, `remaining_time`, `kills`, `level`, `entity_x[]`, `entity_type[]` — [gamestate.h](https://github.com/SimonLarsen/tobutobugirl/blob/master/gamestate.h); `progress` runs from 0 to 112 per level — [game.c](https://github.com/SimonLarsen/tobutobugirl/blob/master/game.c)
- **Sushi Nights**: `current_level`, `sushi_collected`, `clients_collected`, `num_clients`, `countdown`, `level_complete` — [StateGame.c](https://github.com/Zal0/SushiNights/blob/master/src/StateGame.c)
- **Waternet**: `level[]`, `moves`, `selectionX/Y`, `randomSeed` — [commonvars.h](https://github.com/joyrider3774/waternet/blob/main/source/src/commonvars.h)
- **Geometrix**: `BoardStatus`, `ScoreCounter`, `SwapCounter`, `TimeCounter`, `GameEnd`, `GameResult` — [room_game.asm](https://github.com/AntonioND/geometrix/blob/master/source/room_game.asm)
- **CrossConnect**: build writes .map and .sym — [rules.mk](https://github.com/QuinnPainter/CrossConnect/blob/main/gbsdk/rules.mk); level solutions are in `levelgen/levels/` — [README](https://github.com/QuinnPainter/CrossConnect)

### Inferences
- 2048-gb and Carazu use old RGBDS syntax (`HOME` sections; Carazu's script calls `xlink`). They will probably need an old RGBDS version or small fixes to rebuild.
- Tobu Tobu Girl needs GBDK 2.96a and a Java tool, and its README says it was only tested on Linux. For that game, finding addresses by comparing RAM snapshots may be quicker than rebuilding.
- If your own build is not byte-identical to the published ROM, addresses can shift. Shipping your own build along with its symbol file avoids the problem, as does finding the addresses in the published ROM itself. Either way, they hold only for that exact ROM, so check its hash.

### Gaps
- No build was attempted, so symbol output is read from build scripts, not confirmed. Addresses have been found only for Libbet, not for Big2Small or Tobu Tobu Girl.

## How suitable is each game for the AI, and which should be easy, middle and hard?

### Takeaway
Recommended path: **Libbet (easy), Big2Small (middle), Tobu Tobu Girl (hard showcase)**. Use 2048-gb as a one-day smoke test before Libbet. Sushi Nights is the best alternative showcase if a fixed, non-random level is preferred.

### Cited Findings

**Goals and randomness, from source**
- **Libbet**: roll or jump between shades and leave tracks; the exit opens once 90% of possible tracks are made — [README](https://github.com/pinobatch/libbet), [floormodel.z80](https://github.com/pinobatch/libbet/blob/master/src/floormodel.z80). Six named floors, starting with the tutorial "Closet" — [debrief.z80](https://github.com/pinobatch/libbet/blob/master/src/debrief.z80). Their sizes are 2×2, 2×7, 4×4, 6×4, 6×6 and 8×6 tiles, so the first is trivial — `floor_sizes` in [main.z80](https://github.com/pinobatch/libbet/blob/master/src/main.z80). Every tile without a round trip from the entrance is marked as a trap door — `find_reachable` and `find_deadends` in [floormodel.z80](https://github.com/pinobatch/libbet/blob/master/src/floormodel.z80). Falling through one returns the player to the entrance with the score kept, or ends the floor if that move completed 100% of the tracks, so normal play cannot get stuck — main loop in [main.z80](https://github.com/pinobatch/libbet/blob/master/src/main.z80). Floors are shuffled; the seed is mixed with a frame counter when each floor starts — [main.z80](https://github.com/pinobatch/libbet/blob/master/src/main.z80).
- **Big2Small**: guide an elephant, goat and mouse to their food; 40 puzzles — [game site](https://mdsteele.games/big2small/). No random-number use was found in its source (text search of [src](https://github.com/mdsteele/big2small/tree/main/src)).
- **Tobu Tobu Girl**: climb by stomping enemies; touching one wrongly kills you; time limit starts at 32 units with +4 clock pickups; the portal spawns at progress 112; four levels; enemies spawn randomly — [game.c](https://github.com/SimonLarsen/tobutobugirl/blob/master/game.c), [game.h](https://github.com/SimonLarsen/tobutobugirl/blob/master/game.h). The random seed is taken from the divider register at the title screen — [title.c](https://github.com/SimonLarsen/tobutobugirl/blob/master/title.c).
- **2048-gb**: the random value is mixed with the divider register on every screen refresh and used to place new tiles — [2048.asm](https://github.com/Sanqui/2048-gb/blob/master/2048.asm).
- **Sushi Nights**: nine levels, each with a countdown of 30 to 100 seconds; collect sushi, deliver to all clients — [StateGame.c](https://github.com/Zal0/SushiNights/blob/master/src/StateGame.c). No random-number use was found in its own game code (engine not checked).
- **Waternet**: normal levels use a fixed seed from mode, difficulty and level number, so each level is always the same; boards run from 6×6 to 14×14 — [level.c](https://github.com/joyrider3774/waternet/blob/main/source/src/level.c).
- **Geometrix**: three modes (remove all, swap limit, time limit) with combo multipliers up to 9 — [readme](https://github.com/AntonioND/geometrix). The seed is a sum of uninitialised RAM at power-on — [init.asm](https://github.com/AntonioND/geometrix/blob/master/source/engine/init.asm).
- **Shock Lobster**: avoid obstacles, manage energy and skills, push a high score — [README](https://github.com/tbsp/shock-lobster). Seed comes from saved high scores — [intro.asm](https://github.com/tbsp/shock-lobster/blob/master/src/intro.asm).
- **Carazu**: 25 level maps, including three secret ones — [maps](https://github.com/mholtkamp/carazu/tree/master/maps). No random-number use found in source.
- **Skeleton Crew**: explore a dungeon, level up, beat one boss; random encounters and enemy targeting — [README](https://github.com/chrislewisdev/skeleton-crew), [battle.c](https://github.com/chrislewisdev/skeleton-crew/blob/main/src/battle.c)
- **Slime Trials**: 16 levels; hook, keys and doors; death counter — [itch.io](https://canight.itch.io/slime-trials)

### Inferences (judgement from rules and source, not from play or testing)

The Libbet row was corrected after a closer reading of its source. An earlier version wrongly said its moves could strand the player.

| Game | Reward signal | Episode | Trap / deception | Rewind demo appeal | Role |
|---|---|---|---|---|---|
| 2048-gb | Dense score | Hundreds of moves | Greedy merging fails later | Low to medium | Smoke test |
| **Libbet** | Clear: tracks made, 90% opens exit | Short, tens of moves per floor | Mild: trap doors only send you back to the entrance, score kept; you cannot get stuck | Low to medium in normal play; higher with an added "no falls" rule. Small board, easy to draw | **Easy, first** |
| **Big2Small** | Sparse: solved or not | Tens of moves | Animals block each other; hazards | High: branching tree is easy to draw | **Middle** |
| Waternet | Dense (connected cells), sparse finish | Tens to hundreds | Mild | Medium, static look | Alternative middle |
| CrossConnect | Sparse; solutions known | Tens of moves | Strong: early lines block later ones | Medium to high | Alternative middle |
| Geometrix | Dense score | Fixed swap or time budget | Combos need set-up | Medium | Score benchmark |
| Shock Lobster | Dense score | Minutes | Resource planning | Medium, needs explaining | Optional |
| Sushi Nights | Sparse deliveries, timer | 30 to 100 s per level | Momentum; wrong swing wastes time | Very high: overlaid swing paths | Alternative showcase |
| Carazu | Sparse level exit | About a minute (estimate) | Backtracking, secrets | High | Reserve platformer |
| Skeleton Crew | Very sparse (boss) | Long | Grinding vs progress | Medium | Stretch goal |
| Slime Trials | Sparse door/key | Short per level | Strong | Very high | Private tests only until music is cleared |
| **Tobu Tobu Girl** | Height (`progress`) is a ready-made signal; the portal is the goal | About a minute per level | Going up fast can leave no enemy to bounce on | Very high: many ghost climbs, falls, rewinds | **Hard showcase** |

- Why Libbet first: tiny state, no mapper, no cart RAM, and a floor is small enough that a plain exhaustive search may find the true best answer to compare the AI against.
- What Libbet lacks is a real penalty for mistakes. The prototype adds its own "no falls" challenge, where a fall ends the attempt. That is this project's rule, not the game's. Do not use the 2×2 first floor as evidence that a search works.
- Why Big2Small second: apparently deterministic, all state in one memory block, 40 graded puzzles, and success is unambiguous.
- Why Tobu Tobu Girl for the showcase: the clearest licence of any action game found, continuous timing, real danger, and a vertical climb that viewers understand at once.
- **Randomness and rewinding**: a complete save state includes the random seed and divider register, so the same inputs replay the same way. But waiting a frame before acting can change the outcome (clearest in 2048-gb). A rewinding agent can therefore "re-roll luck". Report this openly, and also test final policies from fresh, varied seeds without rewinding.
- **Geometrix** seeding from uninitialised RAM means the emulator should fill RAM with a fixed or recorded pattern.
- Start episodes from a saved state taken after the menus. It removes menu exploration and boot logos.

### Gaps
- No difficulty, episode length or state-space figure is given here. All need a short pilot. Libbet's floor sizes are known from its source, but not how hard each floor is.
- Whether every Libbet floor or Big2Small puzzle can be exhaustively solved in practical time is untested.

## Can the ROMs be redistributed in a repository or browser demo, and with what attribution?

### Takeaway
Yes for the three recommended games and 2048-gb, if notices are kept. Tobu Tobu Girl is the cleanest action game; Libbet is the cleanest overall. Big2Small, Geometrix and Carazu also require access to matching source. Slime Trials and Porklike should not be redistributed without asking.

### Cited Findings

| Game | Redistribute? | What to include |
|---|---|---|
| Libbet | Yes | zlib allows use, alteration and redistribution, including commercially; keep the notice with source, do not misrepresent the origin, mark altered versions — [LICENSE](https://github.com/pinobatch/libbet/blob/master/LICENSE) |
| 2048-gb | Yes | Same zlib terms — [LICENSE](https://github.com/Sanqui/2048-gb/blob/master/LICENSE) |
| Tobu Tobu Girl | Yes | MIT text and copyright line; plus CC BY 4.0 credit, licence link and note of changes for assets — [README](https://github.com/SimonLarsen/tobutobugirl#license), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Big2Small, Geometrix | Yes | GPL-3.0 text, copyright notices, and matching source — [Big2Small LICENSE](https://github.com/mdsteele/big2small/blob/main/LICENSE) |
| Carazu | Only a ROM you build yourself from the public source | As above; the public ROM and source appear to differ in size |
| Waternet, Sushi Nights | Yes, under the repo's MIT licence | MIT text and copyright line |
| CrossConnect | Probably; check the font first | MIT text; credit WitchFont8 |
| Shock Lobster | Probably; check fonts and music first | zlib text, plus all README credits including CC BY 4.0 |
| Skeleton Crew | Ask about the music first | MIT text; credit Nikku4211 |
| Slime Trials | **Hold**, ask the author | Music derives from a third-party pack |
| Porklike GB | **Hold**, ask both rights holders | Game content is expressly not MIT |

- GPL-3.0 section 6(d) lets you offer the ROM from a server with source on a different server, "provided you maintain clear directions next to the object code saying where to find the Corresponding Source", and you must keep it available — [Big2Small LICENSE, §6d](https://github.com/mdsteele/big2small/blob/main/LICENSE), confirmed by the [GNU GPL FAQ](https://www.gnu.org/licenses/gpl-faq.html#SourceAndBinaryOnDifferentSites)
- GPL section 5 says including a covered work in an "aggregate" with separate works does not extend the GPL to them — [Big2Small LICENSE, §5](https://github.com/mdsteele/big2small/blob/main/LICENSE). The FAQ says "the interpreted program, to the interpreter, is just data" — [GNU GPL FAQ](https://www.gnu.org/licenses/gpl-faq.html)
- Being hosted on Homebrew Hub grants you nothing: each entry "is released under different license terms and copyright holders" — [database README](https://github.com/gbdev/database#license)

### Inferences
- Keep each ROM as a separate file in its own folder with its licence, author, source link, version or commit, and SHA-256. Do not embed GPL ROMs inside your compiled emulator or WebAssembly file. That keeps the "separate works" argument strong.
- For GPL games, fork the source or save a copy at the exact commit, so the source stays available even if the original disappears.
- Show credits in the browser demo itself, not only in the repository. Put a Tobu Tobu Girl credit in video descriptions too, since recordings show CC BY artwork and play CC BY music.
- Save states contain pieces of game graphics and data. Treat published state files, screenshots and training datasets under the game's licence.
- If an AI-altered or patched ROM is shipped, label it as modified (zlib, CC BY and GPL all expect this).
- Suggested credit line: "Tobu Tobu Girl © 2017 Tangram Games. Code: MIT. Art, text, sound and music: CC BY 4.0. Music by potato-tan. Unmodified ROM." (The composer is credited on [itch.io](https://tangramgames.itch.io/tobutobugirl).)
- A friendly message to each author before launch costs little and settles most asset questions.

### Gaps
- Whether loading a GPL ROM in a permissively licensed emulator raises any GPL issue has not been tested in a court case found here. The FAQ supports "no", but it is the FSF's view.

## What legal points matter for the emulator itself?

### Takeaway
Writing an emulator is on solid US ground. The real risks are shipping someone else's code or data: Nintendo's boot ROM, commercial ROMs, or Nintendo branding. All three are easy to avoid.

### Cited Findings

**Emulators and reverse engineering (US)**
- *Sega v. Accolade* (9th Cir. 1992): disassembling copyrighted code to reach unprotected functional parts for compatibility was fair use — [US Copyright Office summary](https://www.copyright.gov/fair-use/summaries/segaenters-accolade-9thcir1992.pdf)
- *Sony v. Connectix* (9th Cir. 2000): copying the PlayStation BIOS during reverse engineering was fair use, where the final emulator "does not itself contain infringing material" — [US Copyright Office summary](https://www.copyright.gov/fair-use/summaries/sony-connectix-9thcir2000.pdf)

**Boot ROM**
- The original DMG boot ROM is a 256-byte program inside the CPU that shows the logo, compares it with its own stored copy, then starts the game at address `$0100` — [Pan Docs, Power-Up Sequence](https://gbdev.io/pandocs/Power_Up_Sequence.html)
- Nintendo claims copyright in "hardware chip microcode", among other things — [Nintendo Australia IP page](https://nintendo.com/au/legal/nintendo-intellectual-property/). The page does not mention boot ROMs by name.
- SameBoy (v1.0.5, 2 November 2026) includes its own open-source DMG and Color boot ROMs — [README](https://github.com/LIJI32/SameBoy), [BootROMs folder](https://github.com/LIJI32/SameBoy/tree/master/BootROMs)
- They are under the Expat (MIT) licence: keep the copyright and permission notice. Only the iOS and HexFiend folders are excepted; the iOS one adds an app-store restriction — [LICENSE](https://github.com/LIJI32/SameBoy/blob/master/LICENSE)

**Nintendo logo**
- Bytes `$0104`–`$0133` of the cartridge header hold a bitmap of the Nintendo logo; the original boot ROM locks up if it does not match — [Pan Docs, Cartridge Header](https://gbdev.io/pandocs/The_Cartridge_Header.html)
- SameBoy's boot ROM supports "games with a non-Nintendo logo in the header" — [README](https://github.com/LIJI32/SameBoy). Its DMG version still draws whatever logo is in the header, plus an ® symbol — [dmg_boot.asm](https://github.com/LIJI32/SameBoy/blob/master/BootROMs/dmg_boot.asm)

**Trademarks and naming**
- Nintendo lists "Game Boy" among its most recognised trademarks and says its names and logos may not be used without permission — [Nintendo Australia IP page](https://nintendo.com/au/legal/nintendo-intellectual-property/). US trademark listings show GAME BOY as a live registration, seen only through third-party sites — [Justia](https://trademarks.justia.com/741/93/game-74193744.html)
- US nominative fair use generally allows naming a product when it cannot easily be identified otherwise, only as much of the mark as needed is used, and nothing suggests sponsorship. Courts differ on how the test is applied — [Nominative use](https://en.wikipedia.org/wiki/Nominative_use), [Playboy v. Welles](https://law.justia.com/cases/federal/appellate-courts/F3/279/796/506072)

**What actually gets taken down**
- In 2018 GitHub removed a browser Game Boy Advance emulator after Nintendo's notice. The complaint was "unauthorized copies of Nintendo's video game software": the site offered titles such as Advance Wars and Zelda — [TorrentFreak](https://torrentfreak.com/nintendo-asks-github-to-remove-game-boy-emulator-180723/)
- Nintendo's August 2026 notices removed 401 Switch emulator repositories — [God is a Geek](https://godisageek.com/2026/08/nintendo-401-switch-emulator-repos-dmca/). The legal basis was breaking encryption with proprietary keys (17 U.S.C. § 1201) — [the notice](https://github.com/github/dmca/blob/master/2026/08/2026-08-17-nintendo.md)
- Nintendo's position is that downloading its ROMs is illegal "whether or not you own an authentic copy" — [Nintendo Australia IP page](https://nintendo.com/au/legal/nintendo-intellectual-property/)

**Clones of commercial games**
- *Tetris Holding v. Xio* (D.N.J. 2012): game rules are not protected, but copying Tetris's piece shapes, board and look infringed copyright and trade dress — [court opinion](https://docs.justia.com/cases/federal/district-courts/new-jersey/njdce/3:2009cv06115/235418/61), [Loeb summary](https://www.loeb.com/en/insights/publications/2012/06/tetris-holding-llc-v-xio-interactive-inc)

### Inferences
- **Boot ROM**: do not ship Nintendo's. Either start directly at `$0100` with the documented register values, or bundle SameBoy's boot ROM with its licence. For training, skip boot entirely.
- **Logo**: most homebrew ROMs, including those here, must contain the logo bytes to run on real hardware. *Sega v. Accolade* is encouraging for functional use of this kind, but no ruling specific to the Game Boy logo was found. Practical step: start demos after boot so the logo never appears in the interface, videos or thumbnails.
- **Name**: do not put "Nintendo", "Game Boy" or "GB"-style branding in the project name, logo or domain. Use a neutral name and a plain description, such as "an AI that explores by rewinding; works with original Game Boy homebrew". Add: "Not affiliated with, endorsed by or sponsored by Nintendo. Game Boy is a trademark of Nintendo."
- **Commercial ROMs**: none in the repository, commit history, tests, screenshots, saved states, videos or datasets. An open "load your own ROM" button invites more risk than a fixed list of cleared games. For a public demo, use the fixed list.
- **Encryption**: the 2026 takedowns rest on Switch encryption keys. Nothing found suggests DMG cartridges use encryption, so that theory looks like a poor fit here. It does not make the project immune to a notice.
- **Adjustris**: its CC0 dedication covers the author's own rights, not The Tetris Company's. This is why it is off the shortlist. 2048, Numberlink and match-3 games look lower risk.

### Gaps
- Findings are mainly US law. Rules differ elsewhere (EU, UK, India and others were not researched).
- No court decision was found on the Game Boy boot ROM or header logo specifically.
- Trademark status was not checked on the USPTO's own system.
- Read only through search-result summaries, not opened in full: the *Tetris v. Xio* opinion and Loeb summary, *Playboy v. Welles*, the Wikipedia nominative-use page, the Justia trademark listing, and the August 2026 news report of 401 repositories. The Nintendo notice itself was opened.
- Get a lawyer's view before selling the project, adding commercial games, or using Nintendo branding.
