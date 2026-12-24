# Build the rewind tree, then the core

*Corrected after testing: Libbet cannot leave the player stuck, its first floor is too trivial to be the stage 1 test, and PyBoy's speed, save/load time and state size are now measured rather than unknown.*

**Yes, build it, but not as "the first AI that uses save states on a Game Boy", because that already exists.** What the research did not find is a live, clickable tree of an AI's attempts, where every death is a leaf and a human can step into any branch, play, and hand control back. Make that the product, with a small, honest experiment on whether rewinding helps as the evidence behind it. **Prototype first on PyBoy, capped at about 15–25 hours of human working time, then write the Rust core as the main part of the project.** The prototype costs under a tenth of the total and tests the one thing no test ROM can: whether watching the tree grow is fun. The core is still worth writing, for learning, for cheap in-process snapshots and for a browser build, but not for raw speed or novelty. Use three freely licensed games in order: Libbet, Big2Small, then Tobu Tobu Girl. Expect roughly 170–340 human hours to a public release (an estimate), with search on an ordinary PC as the dependable part and a trained policy that plays without rewinding as a stretch goal likely to fail.

*How to read the numbers: linked figures are published by the source. Anything marked **[EST]** is a planning estimate made for this report or its research notes. "Not found" means the searches did not surface it, not that it does not exist. The research itself was reading only: nothing was built or run for it. Since then, PyBoy's speed, save/load time and state size have been measured on one Windows 11 PC, Libbet's rules have been checked in its v0.08 source code, and a Libbet prototype has been started. Figures from that PC are marked **[MEASURED]**; they come from one informal run and are not published results.*

## The algorithm is taken, but the visible tree looks open

Rewinding to earlier states and exploring again is an established method. Go-Explore keeps an archive of coarse game situations called "cells", each with a save state. It reloads a promising cell, explores from there and stores anything new or better ([Go-Explore 2019](https://arxiv.org/pdf/1901.10995)). Tom Murphy's 2013 NES bot was already returning to checkpoints and trying replacement inputs ([playfun paper](http://tom7.org/mario/mario.pdf)).

**It has also been done on the Game Boy, more than once.** A 2025 master's thesis at UCM (Madrid) replaced normal episode resets in Pokémon Red with loading a saved state, weighted by score ([thesis PDF](https://docta.ucm.es/bitstreams/75cdc7ee-cf3f-48c0-b45a-ff84ad9fc5c3/download)). The hobby project zelda-neat runs a real Go-Explore archive on Zelda: Oracle of Seasons in PyBoy, with one state per discovered room. It records each cell's parent and the inputs between them ([zelda-neat](https://github.com/ThiraSoft/zelda-neat)). The agent that beat Pokémon Red relies on "swarming": when one agent reaches an objective, all the others load its state ([The Swarm](https://drubinstein.github.io/pokerl/docs/chapter-3/swarm/)).

The closest match overall is on another console. One developer's Rust NES project has a custom core, microsecond save states, a Go-Explore solver and a PPO (reinforcement learning) trainer. Its search beat all of Super Mario Bros with 31,202 inputs, while **its learned policy clears only World 1-1, 65% of the time** ([neural-entertainment-system](https://github.com/mstits/neural-entertainment-system)). That gap between "search found a route" and "the AI learned to play" is the most useful warning in the research.

The interface is where space remains. pokemon-harness lets a user rewind and branch an LLM agent ([README](https://github.com/maxkskhor/pokemon-harness)), but shows checkpoints as a flat list ([source](https://github.com/maxkskhor/pokemon-harness/blob/pokemon-harness/ui/src/checkpoints/Checkpoints.tsx)). zelda-neat stores the data a tree needs, but documents no viewer. The TASVideos speedrun community lists a "Branches Tree" as a wanted feature ([feature list](https://tasvideos.org/EmulatorResources/Features)).

| Angle | Closest existing work | Honest claim |
|---|---|---|
| Live rewind tree | pokemon-harness, neural-entertainment-system | Strongest angle. New as an experience, not as an algorithm |
| Human and AI share one timeline | pokemon-harness; [playfun](http://tom7.org/mario/mario.pdf), which learns goals from a human recording | No direct equivalent found |
| "You were doomed 2.3 seconds before you died" | [Planarian](https://arxiv.org/abs/2609.35366), [OPTS-TTPO](https://arxiv.org/abs/2609.40035) | A good feature, not a research first |
| Does rewinding help, at equal compute? | UCM thesis (Pokémon only) | Modest novelty on other Game Boy games. Worth publishing even if negative |
| A Rust core built for forking | [boytacean](https://github.com/joamag/boytacean), [EmuRust](https://arxiv.org/html/2603.12145v2) | Good engineering, weak headline |

**These openings rest on not finding something in a one-day search** that did not cover YouTube, Reddit, Discord or itch.io. Repeat it there before publishing any "first" claim. The window may also be short, since pokemon-harness was still being updated in December 2026.

## A 15–25 hour prototype should come before the Rust core

The case for writing the core first is real. It is the richest learning experience here, it is fun in itself, and a prototype means writing some AI code twice. If the emulator is the only part that appeals, skip the prototype and enjoy building one.

For the combined project, the prototype wins on three counts. It tests the riskiest assumption early, because a tree of attempts could turn out dull or unreadable on the chosen game. It shows what the core's snapshot interface must provide before that design is fixed. It also protects motivation: one developer's first emulator took about 100 hours spread over more than a year with long gaps ([Gamebert](https://robertheaton.com/gamebert/)), and the AI should not sit behind a gap like that.

**Use PyBoy for the prototype.** It saves and loads states to memory buffers and exposes memory, tile maps and sprites ([PyBoy API](https://docs.pyboy.dk/api/pyboy.html)). It is LGPL-3.0, so use it as a dependency and do not copy its code. **Keep boytacean as the fallback core.** It is Apache-2.0 Rust with save states, a Python library and a web front end ([README](https://github.com/joamag/boytacean)). Forking it would replace most of stages 2 and 3 below if the custom core stalls.

Speed does not settle the question, because the available figures measure different things. All are published except the first row, which was measured for this project:

| Source | Figure | Conditions | How to use it |
|---|---|---|---|
| Local run **[MEASURED]** | About 10,500 frames/s without rendering; about 10,400 with | PyBoy 2.9.1, Python 3.13, Libbet gameplay, Windows 11, one process, no sound, one informal run | Not reached again: [about 5,000 on a busy PC](#pyboys-speed-measured-again) |
| [PyBoy README](https://github.com/Baekalfen/PyBoy) | 1,014x real time without rendering; 625x with | Hardware not stated; not stated whether the less accurate `fast_mode` was on | About 60,000 fps on paper. A ceiling, not a plan |
| [Pokémon Red paper](https://arxiv.org/abs/2502.19920) | About 9,403 steps/s | PyBoy in an RL environment, Ryzen 7 2700X, random actions; one step appears to be one frame | Best published guide to PyBoy in real use |
| [Boytacean benchmarks](https://github.com/joamag/boytacean/blob/master/doc/benchmarks.md) | 6,720–8,223 fps | v0.13.1, Ryzen 5 5600X, Windows 11, one instance, no audio | Best guide to a Rust core on Windows |
| Same document | 16,318–18,492 fps | Apple M5 Pro, no audio | Different hardware; do not compare with the row above |
| [EmuRust paper](https://arxiv.org/html/2603.12145v2) | 239K steps/s against PyBoy's 167K | 32 CPU cores, random actions, "step" not defined in frames | Only the 1.4x ratio is usable; not convertible to fps |
| [gbxcule](https://github.com/bkase/gbxcule) | 17,200 steps/s against 5,366 for PyBoy + PufferLib | GPU, 16,384 environments, 24 frames per step, DGX Spark | Not relevant to an ordinary PC |

Two conclusions follow. PyBoy is fast enough to prototype on, and a Rust rewrite alone does not buy a dramatic speedup. **No published save/restore timing was found for any Game Boy emulator**, although every rewind depends on it, so it was measured locally. In PyBoy, saving to a memory buffer took about 9.5 ms and loading about 2.9 ms (medians of 500 repetitions), for a state of 153,532 bytes **[MEASURED]**. One save therefore costs about as much time as emulating 100 frames, and one load about 30.

### PyBoy's speed, measured again

An earlier version of this repository's README gave half the speed for the same PyBoy version on the same PC: 4,992 frames/s, 21 ms to save and 5.9 ms to load. A third measurement gave 5,325 frames/s and 20.9 ms. So the possible causes were tried one at a time, on 24 December 2026, while the PC was busy with other programs **[MEASURED]**:

| Setting | Median frames/s | Best |
|---|---|---|
| As `rewind-tree measure` runs it | 3,814 | 4,668 |
| Without the project's hook into the game | 3,912 | 4,996 |
| Drawing the picture | 3,868 | 4,602 |
| One frame per call instead of 1,000 | 3,864 | 4,668 |
| Emulating the sound | 2,795 | 3,097 |

Only sound matters, and all the measurements above were made without it. What does matter is the load on the PC. In this one run the same save took between 14 and more than 28 ms, and frames/s changed almost as much from one minute to the next. The PC has fast and slow processor cores, and on a busy PC it was not even clear which were faster. Speed and save time also differ by the same factor, 2.1 and 2.2, which points to the PC and not to a setting. So other work on the PC can explain the gap, but this is **not proven**: 10,500 frames/s could not be reached again, because the PC was never idle. Take about 5,000 frames/s as the speed to plan with, and compare only numbers that were measured side by side. The conclusions here do not depend on it: one save still costs as much time as about 100 frames.

That strengthens the case for a custom core with cheap snapshots, and means the prototype should not save more often than it needs to. The NES project publishes about 1.8 µs to save and 1.1 µs to restore ([benchmarks](https://github.com/mstits/neural-entertainment-system)). Its machine, emulator and state size all differ, so this shows what a small in-process snapshot can achieve, not a like-for-like ratio.

A Rust core is no longer impressive by itself either: EmuRust's coding agent translated PyBoy into about 2,000–2,500 lines of Rust for $0.43, with PyBoy as a reference to test against ([paper](https://arxiv.org/html/2603.12145v2)). Your prototype gives your own core the same kind of reference.

## A small flat state makes rewinding nearly free

**Aim for memory accesses timed to the CPU's machine cycle, plus a renderer that draws one scanline at a time.** Finer pixel-level timing mainly serves demos with mid-line tricks. The dmg-acid2 rendering test itself says a simple line-based renderer is enough ([dmg-acid2](https://github.com/mattcurrie/dmg-acid2)). Have the CPU call `read`, `write` and `idle` functions that each advance one machine cycle. You can later switch the other components to "catch up only when needed" without touching the CPU. That change made GameRoy, another Rust emulator, about four times faster overall ([GameRoy post](https://rodrigodd.github.io/2023/09/02/gameroy-jit.html)). Support plain ROMs, MBC1 and MBC5 cartridges, which covers the three chosen games.

**Climb the test ROMs in this order.** Start with the per-instruction SM83 JSON tests, which hold 1,000 cases per opcode ([SM83 tests](https://github.com/SingleStepTests/sm83)). Next run Blargg's `cpu_instrs`, `instr_timing` and `halt_bug`, then dmg-acid2, then Blargg's `mem_timing`. Finish with the Mooneye tests for MBC1, MBC5, timer, interrupts and sprite DMA ([Mooneye](https://github.com/Gekkio/mooneye-test-suite)). Stop there for homebrew. Mooneye's video tests, Mealybug and `oam_bug` are optional. Blargg's ROMs state no licence ([repository](https://github.com/retrio/gb-test-roms)), so download them during testing and do not commit them.

**Then put everything that can change in one fixed-size struct with no pointers.** Work RAM and video RAM are 8 KiB each ([Pan Docs](https://gbdev.io/pandocs/Memory_Map.html)). With the small remaining regions and chip state, the total is about 17 KiB, or about 25 KiB with the 8 KiB of cartridge RAM that Big2Small and Tobu Tobu Girl declare (calculated). Keep the ROM, screen image and audio buffers outside it. The nearest published timing is the NES project's 21 KB state: **about 1.8 µs to save and 1.1 µs to restore** ([benchmarks](https://github.com/mstits/neural-entertainment-system)). At 8,000 fps a frame takes 125 µs, so copying a state is cheap.

Memory is the real limit: a million raw 25 KiB states need about 26 GB (calculated). Use two storage schemes. For the search, keep raw snapshots in a preallocated pool, one per archived cell, and store parent plus inputs for every other node. For player rewind, store a full state every 45–120 frames with small differences between. In binjgb, differences against a base state shrank a 51 KiB state to about 712 bytes per frame on one game ([binjgb rewind](https://binji.github.io/posts/binjgb-rewind)).

**Determinism is a feature you must test, not assume.** Real RAM is random at power-on ([Pan Docs](https://gbdev.io/pandocs/Power_Up_Sequence.html)), and SameBoy seeds its random fill from the clock by default ([source](https://github.com/LIJI32/SameBoy/blob/master/Core/random.c)). Fill RAM from a recorded seed, apply inputs at one fixed point per frame, and store hidden values such as the full 16-bit timer counter. Then check that restoring a mid-run snapshot and replaying the inputs gives an identical state hash. Tiny timing slips matter to the AI too. The NES project's winning run matches an independent emulator only through level 4-3. Its author traced this to stepping a fixed cycle count half a cycle longer than a real frame, so inputs slowly drifted late ([README](https://github.com/mstits/neural-entertainment-system)). Tie each AI step to the actual frame boundary.

For the desktop app, `eframe`/`egui` plus `cpal` for audio is the simplest lasting choice, and `eframe` also targets the web ([egui](https://github.com/emilk/egui)). Avoid `bincode` for save files, as it is officially unmaintained ([RustSec](https://rustsec.org/advisories/RUSTSEC-2025-0141.html)).

## Three homebrew games replace commercial ROMs

One research note proposed Super Mario Land. **That is a commercial ROM and cannot ship with a public demo**, so the plan uses homebrew whose source is public, which also makes memory addresses easier to find. For Libbet, they were found in the published ROM by matching instruction patterns from the source, without rebuilding the game. The cell designs below are proposals from the research, not tested results.

| Game and role | Licence | Cell (what counts as "a different situation") | Goal signal | Why it suits |
|---|---|---|---|---|
| [Libbet](https://github.com/pinobatch/libbet), easy | zlib, whole program | Floor, position, which tiles have tracks | Tracks made; exit opens at 90% | 32 KB, no mapper; small boards. The game never leaves you stuck, so the prototype adds a "no falls" rule to make mistakes count |
| [Big2Small](https://github.com/mdsteele/big2small), middle | GPL-3.0-or-later | Puzzle number plus hash of the [puzzle-state block](https://github.com/mdsteele/big2small/blob/main/src/puzzstate.asm) | Solved or not; fewer moves breaks ties | 40 puzzles; no random-number use found in its source |
| [Tobu Tobu Girl](https://github.com/SimonLarsen/tobutobugirl), hard showcase | MIT code, CC BY 4.0 assets | Level, height band, x and y in 16-pixel steps, whether an enemy is in reach | New maximum height; reaching the portal | Real-time danger, and a climb viewers grasp at once |

Good cells matter more than a clever algorithm. In Go-Explore, cells built from game knowledge solved Montezuma's Revenge level 1 in **58 million frames, against 640 million for shrunken-screen cells** ([Tables 3–4](https://arxiv.org/pdf/1901.10995)). Leave timers, scores and animation out of the cell, or the archive fills with near-duplicates. Use remaining time only to choose between two routes to the same cell. For Tobu Tobu Girl, height alone is a trap: climbing fast can leave no enemy to bounce on, which is why the cell needs the "enemy in reach" flag.

**Start with search, with no neural network.** Choose cells with weight 1/√(times seen + 1) and explore 100 random actions per return, repeating the previous action 95% of the time ([Go-Explore 2021](https://arxiv.org/pdf/2004.12919)). Drop the repeat for the two puzzle games, where each press is a separate move (a design judgement). End a branch on death, on about 100–300 actions without a new cell, or on about five returns to the same cell **[EST]**. If you later train a policy, reward one-time events and new maximum height, never repeatable quantities. Pokémon Red agents farmed a healing reward 399 times on average ([paper](https://arxiv.org/html/2502.19920)).

The central experiment compares three ways of choosing where to rewind: a fixed number of seconds, the archive's weighted choice, and an escalating rule that doubles the distance after repeated failures in one area. No Game Boy comparison of these was found. The "real mistake" feature can reuse playfun's idea of testing a state with random futures: walk back from a death until some of, say, 40 random futures survive. Word it accurately on screen, as "none of 40 random futures survived from here", because a skilled player might have.

Three cautions apply. **Libbet does not punish mistakes by itself.** The research notes first said its moves could leave you stranded, and its source shows otherwise. Every tile without a round trip from the entrance is marked as a trap door ([source](https://github.com/pinobatch/libbet/blob/master/src/floormodel.z80)), and falling through one returns you to the entrance with your score kept ([source](https://github.com/pinobatch/libbet/blob/master/src/main.z80)). Normal play therefore cannot get stuck, and a mistake costs only time. The prototype adds its own "no falls" challenge, in which a fall ends the attempt. Describe that on screen as the project's rule, not the game's.

**Rewinding can also re-roll luck.** Libbet shuffles its floors using a frame counter ([source](https://github.com/pinobatch/libbet/blob/master/src/main.z80)), and Tobu Tobu Girl spawns enemies randomly ([source](https://github.com/SimonLarsen/tobutobugirl/blob/master/game.c)). Start each Libbet search after the shuffle, and report results on several seeds.

**Libbet may also be too easy.** Its six floors are 2×2, 2×7, 4×4, 6×4, 6×6 and 8×6 tiles ([source](https://github.com/pinobatch/libbet/blob/master/src/main.z80)), possibly small enough to solve exhaustively (untested). That makes Libbet a good check on correctness, but no proof that the archive helps; Tobu Tobu Girl must carry that claim.

On licensing, keep each ROM as a separate file with its licence, author, source link and hash, and show credits inside the demo. Big2Small also needs its matching source available ([GPL FAQ](https://www.gnu.org/licenses/gpl-faq.html#SourceAndBinaryOnDifferentSites)). Do not ship Nintendo's boot ROM or put "Game Boy" in the project's name. The legal research covered mainly US law and is not legal advice.

## Eight stages, each with a stop rule

All hours are **human working time for one developer, without counting on an AI assistant, and all are [EST]**. Core-writing hours follow the research notes' milestone estimates; for comparison, finished solo projects report roughly 60 hours ([swotGB](https://mitxela.com/projects/swotGB/about)) to 100 hours ([Gamebert](https://robertheaton.com/gamebert/)) for a basic emulator. Thresholds are proposed starting points.

| Stage | Build | Human hours | Go if | Otherwise |
|---|---|---|---|---|
| 0. Measure | PyBoy on Windows: frames/s, save/load time and state size (all now measured), replay check | 3–5 | 100 of 100 replays give identical RAM; over 2,000 frames/s per process (met: about 5,000 to 10,500 **[MEASURED]**) | Try boytacean's Python library |
| 1. Prototype | Archive search on Libbet under the "no falls" rule, two baselines, a crude tree picture | 12–20 | A floor of 4×4 or larger that contains a trap door is cleared without a fall on 8 of 10 seeds, more often than by random play without rewinding under the same rule, **and you want to keep watching** | Redesign the cell once, then try Big2Small; if still dull, build a plain emulator |
| 2. Rust core | CPU, timer, interrupts, joypad, MBC1/MBC5, scanline video, window | 45–85 | SM83, Blargg CPU tests and dmg-acid2 pass; all three games playable | At 100 hours without dmg-acid2, fork boytacean |
| 3. Rewind engine | Snapshots, player rewind, headless parallel runner, Mooneye timing, idle skipping | 40–90 | Restored runs hash identically; snapshot costs under 5% of frame time; Libbet solutions replay in a second emulator | Fix before any AI result is trusted |
| 4. Living tree | Click any node to watch or resume; take over and hand back; "real mistake" marker | 40–80 | 3 of 5 new users can rescue the AI without help | Cut to watch-and-resume only |
| 5. Rewind study | Three rewind rules and baselines on Big2Small and Tobu Tobu Girl | 20–40, plus overnight runs | Tobu Tobu Girl level 1 cleared by search on most seeds | Publish the null result; use Big2Small as the showcase |
| 6. Release | Browser demo, credits, benchmarks, write-up | 10–20 | Licences checked; "not found" search repeated | Release desktop only |
| 7. Stretch | Policy for one Tobu Tobu Girl level, played without rewinds | 30–60 | Beats raw input replay under 25% sticky actions on fresh seeds | Stop at the time cap and report it |

Stages 0–6 total about **170–340 hours, or roughly 4–10 months at 8–10 hours a week**. Audio adds 15–30 hours and can wait. Stages 1, 2, 4 and 5 each leave something worth showing.

**Stage 1 result [MEASURED].** Without falling, the archive that favours high scores cleared 9 of 10 floors at 4×4 and 8 of 10 at 6×4, against 5 and 6 for random play that restarts after a fall. That meets the technical half of the go/no-go test, after the one allowed cell-choice redesign; whether the tree is worth watching is still for a person to judge. Undoing a single move did as well (9 and 9), and a later study with 242 layouts found it faster than both archives, so Libbet does not show that an archive is worth having ([results](results/rewind-study.md)). That question moved to Big2Small, where saved positions did win, though not mainly because of dead ends ([results](results/big2small.md)). Figures and limits are in the [README](../README.md).

**Stage 1 should not be judged on Libbet's first floor.** It is a 2×2 tutorial, so clearing it says almost nothing about the search. The test uses larger floors with trap doors, because without one there is nothing to fall into and the "no falls" rule changes nothing.

**Search is affordable.** At an assumed 20,000–40,000 frames/s across eight processes, 58 million frames take under an hour **[EST]**. One process reached about 5,000 to 10,500 **[MEASURED]**; eight at once have not been timed, and frequent saves would lower the rate. That shows cost, not likely success, because Atari and Game Boy frames are not equally hard. **Training a dependable policy is where the project can sink.** The original Go-Explore needed 16 GPUs for 2.4 days to turn its Montezuma routes into a robust policy ([appendix A.8](https://arxiv.org/pdf/1901.10995)). The NES project tried a similar backward method twice on a level it had already learned another way. From a cold start, the policy cleared it only 2% of the time when always taking its top-choice action, though 50–63% when its actions were sampled ([README](https://github.com/mstits/neural-entertainment-system)). Hence stage 7 is last and capped.

**The study needs fair rules set in advance.** Give every method the same number of emulator frames and at least 10 seeds. Compare against random play with no rewinding, restarts from the latest checkpoint only, and an archive with uniform choice. Then replay the results with "sticky actions", where each input has a 25% chance of being replaced by the previous one. In one Atari test, that cut a memorised-sequence method from 6,909 to 308 points while a learned agent lost only about a tenth of its score ([Machado et al.](https://arxiv.org/pdf/1709.06009)). Label three claims separately: search found a route, a policy trained using rewinds, and a policy that plays from a cold start with none. Only the third means "it learned the game".

The other main risks are practical. Rewinding must also restore the AI's own memory and reward tracker; the UCM thesis first produced files of about 1 GB each doing this ([section 5.3.4](https://docta.ucm.es/bitstreams/75cdc7ee-cf3f-48c0-b45a-ff84ad9fc5c3/download)). Scope creep towards Pokémon Red is another: its winning team used four RTX 4090 machines ([Running](https://drubinstein.github.io/pokerl/docs/chapter-3/running/)). Confidence is high for stages 0–3, moderate for 4–6 and low for 7.

## Conclusion

The research changes what the project is about. An AI that rewinds is a known idea with working hobby examples, and a coding agent has already translated a Game Boy emulator into Rust for pocket change. What remains scarce is making the search legible: letting someone see where an attempt went wrong, disagree, and prove it by playing from that exact moment. That goal also gives the custom core a purpose, since stepping into any of thousands of branches needs snapshots that are small, exact and instant.

The first decision comes after stage 1, not after months of emulator work. If the crude Libbet tree makes you want to click on it, write the core with confidence. If it does not, you have spent about 20 hours finding that out, and a well-tested Rust emulator is still a satisfying project without the AI.
