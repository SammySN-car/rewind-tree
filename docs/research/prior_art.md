# Prior art and competitors: Game Boy emulator + AI that learns by rewinding its mistakes

Checked 23 December 2026. Star counts, licences and "last push" dates come from the GitHub API that day. **[UNVERIFIED]** marks anything seen only in a search summary, or not confirmed at source. "Not found" means my searches did not surface it, not that it does not exist. **[MEASURED]** marks figures taken later on this project's Windows 11 PC, in one informal run.

## 1. Which Game Boy RL/AI projects exist, and do any use save states, backtracking or Go-Explore-style archives?

### Takeaway
The core idea is already taken. The best-known Pokémon Red RL agent depends on Go-Explore-inspired save-state sharing ("swarming"), a 2025 master's thesis added a Go-Explore-style save-state archive to Pokémon Red, a small 2026 repo runs a true Go-Explore archive on a Game Boy Zelda game, and a 2014 Game Boy bot already popped savestates when stuck (that last detail unverified).

### Cited Findings

**Closest matches (save states are part of the method)**
- **drubinstein et al., "pokerl" (2025).** Inspired by Go-Explore, they save the emulator state whenever an agent meets a required objective, and then *every* agent loads that state. They call it "swarming". The tracker resets each time the game is won. — [The Swarm chapter](https://drubinstein.github.io/pokerl/docs/chapter-3/swarm/)
  - The public config exposes `archive_states: True` and `swarm: True`. — [config.yaml](https://github.com/drubinstein/pokemonred_puffer/blob/main/config.yaml)
  - Result: beats Pokémon Red with a policy under 10M parameters. — [pokerl](https://drubinstein.github.io/pokerl/). Caveat from the authors: they could not yet get a stable run with *all* helper scripts disabled, only runs with each script removed individually. They wished they could remove swarming but did not think they could without losing training speed. — [Results](https://drubinstein.github.io/pokerl/docs/chapter-4/results/)
  - Compute: 4 donated machines, each with an RTX 4090, i9-14900K and 128 GB RAM; peak about 10,000 steps/s; the emulator still dominated training time. Before that they paid about $200/month for rented GPUs. — [Running chapter](https://drubinstein.github.io/pokerl/docs/chapter-3/running/)
  - Repo: 215 stars, **no licence file detected**, last push Dec 2025. — [pokemonred_puffer](https://github.com/drubinstein/pokemonred_puffer)
- **Álvarez Iglesias, UCM master's thesis (2025).** PPO on Pokémon Red from pixels only, no RAM, exploration as the sole reward. Training 3 replaces the normal episode reset with loading a random save state, weighted by accumulated score. The author calls it perhaps the change with the biggest effect: agents that used to give up at the first mandatory trainer were forced to retry until they won. — [thesis record](https://docta.ucm.es/entities/publication/839d124e-7f5d-4082-a21b-b336b028c8e1), [PDF, section 5.3.4 and conclusions](https://docta.ucm.es/bitstreams/75cdc7ee-cf3f-48c0-b45a-ff84ad9fc5c3/download)
  - Result: beats the first gym leader and reaches Mt. Moon. Code is MIT, 0 stars. — [repo](https://github.com/AlvarezIglesias/pokemon-red-via-exploration)
  - Practical warning: saving the emulator was easy, but saving the *reward/map tracker* alongside it first produced files of about 1 GB each. — [PDF, section 5.3.4](https://docta.ucm.es/bitstreams/75cdc7ee-cf3f-48c0-b45a-ff84ad9fc5c3/download)
- **ThiraSoft/zelda-neat (Oct-Nov 2026).** Zelda: Oracle of Seasons in PyBoy with a real Go-Explore archive: one save state per discovered room, less-visited rooms favoured. Each cell stores its **parent cell and the inputs from the parent**, so exact paths can be rebuilt. PPO then trains in a "backward algorithm" phase. 0 stars, no licence. — [zelda-neat](https://github.com/ThiraSoft/zelda-neat)
- **Piglet / WideEyes (Dan Shumway, 2014).** Lua AI for any Game Boy/Color game in VisualBoyAdvance; tries random input sequences and prefers those that change memory in novel ways. AGPL-3.0, 45 stars, dormant since Dec 2014. — [repo](https://github.com/danShumway/Piglet), [project page](https://danshumway.github.io/Piglet)
  - Its predecessor WideEyes reportedly reset to the last savestate when stuck and popped it from a list, "correcting its mistakes". **[UNVERIFIED: search summary only; the article returned HTTP 403]** — [Nintendo Life, 2014](https://www.nintendolife.com/news/2014/12/ai_program_can_learn_to_play_game_boy_games_next_stop_the_subjugation_of_humanity)

**RL work without an archive as the core method**
- **PokemonRedExperiments (Whidden).** The project that popularised this; 7,953 stars, MIT, last push Dec 2026. The simplified V2 script reaches Cerulean City. — [repo](https://github.com/PWhiddy/PokemonRedExperiments)
- **"Pokémon Red via Reinforcement Learning" (Pleines, Addis, Rubinstein, Zimmer, Preuss, Whidden, 2025).** PPO baseline that completes the game up to Cerulean City; one training run takes about 36 hours; documents agents exploiting shaped rewards. — [arXiv 2502.19920](https://arxiv.org/abs/2502.19920)
- **PokeRL (April 2026).** Adds anti-loop measures to PPO, and names Go-Explore-style state archives as *future* work. — [arXiv 2604.10812](https://arxiv.org/html/2604.10812v1)
- **PokeGym (PufferAI).** Best run reached badge 3 at 404M steps. MIT, 55 stars, last push June 2024. — [pokegym](https://github.com/PufferAI/pokegym)
- **PufferLib.** MIT, 7,149 stars, very active. — [repo](https://github.com/PufferAI/PufferLib). I found no Pokémon or Game Boy path in its current default branch; Pokémon work sits in separate repos.
- **Non-Pokémon games.** Kirby and Super Mario Land: [PyBoy-RL](https://github.com/lixado/PyBoy-RL) (63 stars, MIT). Link's Awakening: [zelda-reinforcement-learning](https://github.com/msosav/zelda-reinforcement-learning) (15 stars, MIT). Gymnasium wrappers for Kirby, Mario and Pokémon: [gymboy](https://github.com/nobodyPerfecZ/gymboy) (3 stars, MIT).
- **Tesserack.** Runs in the browser (WebGPU + binjgb); uses an LLM to turn a strategy guide into reward "unit tests". 40 stars, no licence. — [repo](https://github.com/sidmohan0/tesserack)
- **stable-retro.** Supports Game Boy/Color and GBA; integrations ship savestates at level starts. MIT (cores have own licences), 1,045 stars, pushed the day I checked. — [repo](https://github.com/Farama-Foundation/stable-retro)

**LLM agents**
- **Claude Plays Pokémon.** Claude Opus 4.7 beat Pokémon Red in May 2026, after over a year of attempts by earlier models. The write-up mentions no save-state reloading. — [LessWrong, 16 May 2026](https://www.lesswrong.com/posts/sehJYg5Yny9fvpbpt/a-year-late-claude-finally-beats-pokemon)
- **Gemini Plays Pokémon.** Beat Pokémon Blue in May 2025 with a stronger harness. — [same post](https://www.lesswrong.com/posts/sehJYg5Yny9fvpbpt/a-year-late-claude-finally-beats-pokemon). Its public repo commits an emulator save state every turn, as a record. — [gemini-plays-pokemon-public](https://github.com/waylaidwanderer/gemini-plays-pokemon-public)
- **maxkskhor/pokemon-harness (May-Dec 2026): the closest LLM competitor.** Pitch: "When an agent gets stuck, rewind to the turn where it went wrong... Then branch from a checkpoint and try a different instruction." Checkpoints pair the game state with the agent's history and notes so both rewind together. MIT, 3 stars. — [repo](https://github.com/maxkskhor/pokemon-harness)
  - A supervisor rolls back automatically after 70 turns without progress or after a blackout, at most 2 times per milestone. — [harness/meta.py](https://github.com/maxkskhor/pokemon-harness/blob/pokemon-harness/harness/meta.py)
  - In its June 2026 FireRed runs, two models reached Route 1 and neither reached Viridian City. — [README](https://github.com/maxkskhor/pokemon-harness)
- **Planarian (Sept 2026).** Gives LLM agents snapshot, rollback and fork. After a game over, the LLM picks which earlier statepoint to return to. It scored 15x the no-snapshot agent on Mario, 1.4x on Flappy Bird and 1.4x on a simplified Minecraft, within 100 steps. These are GameWorld benchmark games, not a Game Boy emulator. — [arXiv 2609.35366](https://arxiv.org/abs/2609.35366)
- **NousResearch/pokemon-agent.** Dashboard can restore a past session's latest save state together with its agent session. MIT, 202 stars. — [repo](https://github.com/NousResearch/pokemon-agent)

### Inferences
- "AI that learns Pokémon Red using save states" is not a novel claim in December 2026.
- Outside Pokémon the Game Boy field is thin: small hobby repos, few published results.
- Pokémon Red is a poor first target for a solo student: long horizon, heavy reward shaping and strong existing results. A short action game or puzzle game gives faster feedback.
- Rewinding must also restore the AI's own memory (LSTM state, reward tracker, LLM notes). Both the UCM thesis and pokemon-harness hit this.

### Gaps
- I did not find total training steps or cost for the pokerl winning run.
- GPT's Pokémon results were not checked at a primary source.
- Low-star repos were judged by README; I ran nothing.

## 2. Which projects use save-state search on emulators for any console, how do they work, and what limits them?

### Takeaway
Save-state search is a mature idea (playfun 2013, Go-Explore 2019-2021, JaffarPlus today), and in 2026 a solo developer used it to beat all of Super Mario Bros. The shared limit is that search yields one input sequence for a deterministic game; turning that into a policy that plays without rewinding is the hard part.

### Cited Findings
- **learnfun/playfun (Tom Murphy VII, 2013, NES).** Learns which RAM bytes "should go up" from a human recording, then picks the next 10 frames by testing them against about 40 candidate futures from saved states. It has explicit **backtracking**: checkpoint periodically, return to an old one, try replacement inputs, keep the best. — [paper](http://tom7.org/mario/mario.pdf)
  - Limits: about 1 hour of computing per 16 seconds of gameplay; "awful" at Tetris, where it pauses forever to avoid losing; World 1-2 of Mario took "thousands of hours of CPU" to get right. — [paper](http://tom7.org/mario/mario.pdf)
- **Go-Explore (Uber AI, 2019-2021, Atari).** Keeps an archive of visited "cells", returns to a promising one (by restoring simulator state or with a goal-conditioned policy), explores from it, then optionally "robustifies" the found trajectories into a policy using a backward algorithm. — [arXiv 2004.12919](https://arxiv.org/abs/2004.12919)
  - Result: Montezuma's Revenge 43,791 after robustification versus 11,618 for the prior state of the art, under sticky actions. — [arXiv 2004.12919](https://arxiv.org/abs/2004.12919)
  - Limits: robustification is computationally expensive, so they ran it on 11 games and skipped 44 others. — [arXiv 2004.12919](https://arxiv.org/abs/2004.12919)
  - The code is archived and licensed for **non-commercial** use only. — [repo](https://github.com/uber-research/go-explore)
- **JaffarPlus (TAS search engine).** Parallel, reward-guided breadth-first search with hash deduplication over 15+ cores, **including Game Boy/Color through QuickerGambatte**. MIT source, but binaries fall under the cores' GPL. 34 stars, last push Oct 2026. — [repo](https://github.com/ToolAssisted-run/jaffarPlus)
  - Limits: each game needs a C++ header plus hand-written rules and rewards; frontier memory is the bottleneck ("Engine ran out of states"). — [search concepts](https://github.com/ToolAssisted-run/jaffarPlus/blob/master/docs/04-search-concepts.md). No learning. I saw only two GBC game integrations (Prince of Persia, A Slime Travel) and one GBA. — [games/](https://github.com/ToolAssisted-run/jaffarPlus/tree/master/games)
- **mstits/neural-entertainment-system (Apr-Dec 2026, NES): the closest overall analogue on another console.** Rust emulator core, microsecond save states (median 1.8 us save, 1.1 us restore), a Go-Explore solver and a PPO trainer, with a "live show" window. MIT, 0 stars, pushed 20 Dec 2026. — [repo](https://github.com/mstits/neural-entertainment-system)
  - The *search* beat all 32 levels of Super Mario Bros as one input tape of 31,202 inputs. The *learned policy* clears only World 1-1, 65% of the time, under a strict no-save-state protocol. — [README](https://github.com/mstits/neural-entertainment-system)
  - An independent emulator (Mesen) reproduces the tape only through level 4-3. — [README](https://github.com/mstits/neural-entertainment-system)
- **Spla4sH/mario-reinforcement (2026, NES).** All 32 Mario levels solved with DQN/PPO, plus a Go-Explore savestate search and behaviour cloning where RL alone failed (for example 2-1, 4-4, 7-4). The author notes that evaluation is deterministic, so not robust to disturbance. — [repo](https://github.com/Spla4sH/mario-reinforcement)
- **advaricorp/snes-rl (Dec 2026, SNES).** PPO with "Go-Explore lite": half of training episodes start from archived save states. Reached most of Donkey Kong Country level 1 in about 20 minutes on an RTX 4090. MIT. — [repo](https://github.com/advaricorp/snes-rl)
- **OPTS-TTPO (Sept 2026).** Branches from restored emulator snapshots *during* policy-gradient training and corrects the bias this causes. Record against PPO on Atari-57: 34 wins, 22 losses, 1 tie. — [arXiv 2609.40035](https://arxiv.org/abs/2609.40035)
- **DK-x86-AI (Nov 2026).** Cycle-exact Donkey Kong arcade emulator plus search; in-memory restore takes 65 ns, about 950-1,090 rollouts/s. — [repo](https://github.com/matttecchio/DK-x86-AI)
- **BizHawk Basic Bot.** Random-input bot that retries from a save-state slot. Its own wiki says "This is a dumb bot and does not learn"; it suggests about 100-frame horizons. — [TASVideos wiki](https://tasvideos.org/Bizhawk/BasicBot)
- **SynchronousGoExplore (2019).** Early community Go-Explore for speedruns on gym-retro. MIT, 46 stars. — [repo](https://github.com/R-McHenry/SynchronousGoExplore)

### Inferences
- Three separate claims get blurred and should be labelled apart: (a) search found a solution, (b) a policy learned from save-state restarts, (c) that policy plays from a cold start with no rewinds. Only (c) is "learned to play".
- playfun's backtracking plus Go-Explore's archive already covers "rewind your mistakes" as an algorithm.
- Game Boy games are deterministic given the same state and inputs, so search is easy to get working and easy to over-claim.

### Gaps
- MCTS-on-emulator hobby repos exist (e.g. [mcts-mario](https://github.com/duetocode/mcts-mario)) but I did not survey them in depth.
- I found no comparison of rewind-based versus ordinary RL on any Game Boy game with equal compute, beyond the thesis's own staged runs.

## 3. Which Game Boy emulators are written in Rust or built for ML/high throughput, with what licences and activity?

### Takeaway
There are plenty of Rust Game Boy emulators and at least two ML-focused fast ones (a public GPU emulator and an unreleased Rust port of PyBoy). "Yet another Rust Game Boy emulator" is not a differentiator; PyBoy remains the default for AI work.

### Cited Findings

**ML or high-throughput**
| Project | What it is | Throughput (as claimed) | Licence / activity |
|---|---|---|---|
| [PyBoy](https://github.com/Baekalfen/PyBoy) | Python/Cython, the standard for GB RL; has a rewind plugin | up to 1,014x real time unrendered, per instance | LGPL-3.0; 5,246 stars; v2.9.1 on 19 Dec 2026 |
| [gbxcule](https://github.com/bkase/gbxcule) | GPU emulator (NVIDIA Warp/CUDA), runs Pokémon Red | 17,200 steps/s at 16,384 envs vs 5,366 for PyBoy+PufferLib (24 frames/step, DGX Spark) | **no licence**; 3 stars; last push Feb 2026; author says he abandoned it before useful RL results ([blog](https://www.bkase.io/posts/cuda-gameboy-emulator)) |
| [EmuRust](https://arxiv.org/html/2603.12145v2) | Rust+PyO3 translation of PyBoy, 2026 paper | 239K vs 167K steps/s for PyBoy on 32 cores (1.4x); 1.5x in PPO training | no public repo found |
| [krocki/gb](https://github.com/krocki/gb) | Minimal C emulator for RL ("Nintendo Learning Environment") | FPGA cluster version reported at about 1 billion frames/s ([Vice](https://www.vice.com/en/article/this-guy-made-a-game-boy-supercomputer-that-can-handle-1-billion-frames-per-second/), **[UNVERIFIED: search summary]**) | Apache-2.0; 172 stars; dormant since 2019 |
| [krocki/nvgb](https://github.com/krocki/nvgb) | "NVIDIA CUDA implementation of Gameboy" | none given | no licence; 4 stars; dormant since 2019 |

- The gbxcule README also claims "24 million FPS, 400,000x realtime". That does not match its own benchmark: 17,200 steps/s x 24 frames is about 413,000 frames/s, or roughly 6,900x real time. Use the steps/s figure. — my arithmetic from the [README](https://github.com/bkase/gbxcule)

**Rust emulators**
| Project | Licence | Stars / last push |
|---|---|---|
| [mohanson/gameboy](https://github.com/mohanson/gameboy) (now redirects to libraries/gameboy) | MIT | 1,430 / May 2026 |
| [mooneye-gb](https://github.com/Gekkio/mooneye-gb) | GPL-3.0 | 969 / Mar 2023 |
| [raphamorim/gameboy](https://github.com/raphamorim/gameboy) | MPL-2.0 | 895 / Oct 2026 |
| [boytacean](https://github.com/joamag/boytacean) (GB+GBA; web build, Python library, save states) | Apache-2.0 | 685 / Dec 2026 |
| [rboy](https://github.com/mvdnes/rboy) | MIT | 666 / Dec 2026 |
| [IronBoy](https://github.com/Chiplis/IronBoy) | none | 418 / Aug 2026 |
| [gb-cycle](https://github.com/pakitovic/gb-cycle) (accuracy-focused, AI-assisted) | Apache-2.0 | 4 / Dec 2026 |
| [safeboy](https://github.com/SnowyMouse/safeboy) (Rust bindings to SameBoy) | not auto-detected | 1 / Dec 2025 |

**Other relevant**
- SameBoy (C): 2,269 stars, last push Nov 2026, Expat (MIT-style) except its iOS and HexFiend directories. — [licence](https://github.com/LIJI32/SameBoy/blob/master/LICENSE)
- Gearboy (C++): GPL-3.0, 1,251 stars, has an embedded MCP server for AI tools. — [repo](https://github.com/drhelius/Gearboy)

### Inferences
- PyBoy is fast enough for a solo project, though not at its headline rate. The README's 1,014x real time is about 60,000 frames/s per instance; a local run of Libbet with PyBoy 2.9.1 reached about 10,500 without rendering **[MEASURED]**, but only about 5,000 in [later runs](../report.md#pyboys-speed-measured-again). EmuRust gained only 1.4x over PyBoy at equal core count.
- Writing a Rust core is justified for learning value, WebAssembly delivery, or cheap snapshots and forks, not raw speed. Reusing boytacean (Apache-2.0) or SameBoy (Expat) would save most of the work.
- New Rust Game Boy emulators appear almost daily, many of them AI-assisted; one by itself will not stand out.

### Gaps
- I found no published benchmark of save/restore/fork speed for Game Boy emulators, which is the metric that matters here. The nearest published one is the NES project's. PyBoy has since been measured locally at about 9.5 ms to save and 2.9 ms to load a 153,532-byte state **[MEASURED]**, and at about twice that in [later runs](../report.md#pyboys-speed-measured-again). The two come from different machines, emulators and state sizes, so they are not a like-for-like comparison.
- EmuRust's step definition (frame skip) was not confirmed, so do not compare its steps/s with gbxcule's.

## 4. Does anything already visualise the branching rewind tree of an AI's attempts, or let a human and AI share a rewind timeline?

### Takeaway
I found the pieces but not the combination: no project draws an AI's save-state attempts as a live, navigable tree, and none lets a human and an AI both branch on the same one. This is the clearest open gap, though it rests on not finding something.

### Cited Findings
- **pokemon-harness** has a replay timeline and checkpoint panel for an LLM agent, with rollback and branching from a checkpoint. — [README](https://github.com/maxkskhor/pokemon-harness). In the source, the checkpoint panel is a **flat list** with thumbnails, not a tree. — [Checkpoints.tsx](https://github.com/maxkskhor/pokemon-harness/blob/pokemon-harness/ui/src/checkpoints/Checkpoints.tsx)
- **neural-entertainment-system** shows the search live as a "hero cam" plus a grid of workers. — [README](https://github.com/mstits/neural-entertainment-system). I saw no tree or timeline view documented.
- **zelda-neat** stores the parent-child data a tree needs, but its README documents no viewer. — [repo](https://github.com/ThiraSoft/zelda-neat)
- **pokerl-map-viz** shows many agents on one shared Pokémon map: positions, not attempt history. MIT, 57 stars. — [repo](https://github.com/PWhiddy/pokerl-map-viz)
- **The TAS community has wanted this.** TASVideos lists a "Branches Tree" that would visualise "all alternative timelines in the current TAS", marked low priority. — [Emulator features page](https://tasvideos.org/EmulatorResources/Features). A forum thread also proposes tree-structured savestates. **[UNVERIFIED: search summary]** — [topic 8958](https://tasvideos.org/Forum/Topics/8958)
- **Human/AI handover exists without a shared timeline.**
  - PokemonRedExperiments lets you play alongside the model and pause it by editing a file. — [README](https://github.com/PWhiddy/PokemonRedExperiments)
  - Cartridge (Tauri/Rust GBA workbench, Dec 2026, AGPL-3.0, 1 star) has checkpoints. — [repo](https://github.com/KhallilB/cartridge). Any human key press reportedly revokes the agent's control. **[UNVERIFIED: search summary]** — [PR #115](https://github.com/KhallilB/cartridge/pull/115)
  - retro-agent (Claude on RetroArch, Dec 2026, MIT) never overwrites a savestate and keeps a listable history. — [repo](https://github.com/ecarter/retro-agent)
- **Outside emulators**, tools for debugging AI agents already offer forking and replay from any step. — [agentoptics/rewind](https://github.com/agentoptics/rewind)

### Inferences
- The rewind-tree interface is a demand-backed gap: TAS makers asked for it, LLM-harness builders are moving toward it, and Go-Explore implementations already generate the data.
- The window may be short. pokemon-harness, Cartridge and retro-agent were all pushed in December 2026.

### Gaps
- I did not search YouTube, Discord, Reddit or itch.io, where demos of this kind might live without a repo.
- BizHawk TAStudio supports branches, but its wiki page returned 404, so I could not confirm how it displays them.

## 5. What would be novel? Candidate angles with closest existing work and an honest assessment

### Takeaway
Nothing novel remains in "save states + AI on a Game Boy" as an algorithm. The best opening is the experience: a live, browser-based rewind tree that the AI grows and a human can step into, backed by a small, honest experiment on whether rewinding helps.

### Cited Findings
Closest works are cited in sections 1-4; the key link is repeated for each angle below.

**Angle A: The living rewind tree.** Every attempt is a branch, deaths are leaves, and you click any node to watch or resume it.
- Closest: [pokemon-harness](https://github.com/maxkskhor/pokemon-harness) (flat checkpoints, LLM only) and [neural-entertainment-system](https://github.com/mstits/neural-entertainment-system) (worker grid, NES).
- Novelty: **medium-high as a product, none as an algorithm.** Best demo value. Feasible solo.

**Angle B: Human and AI share one timeline.** You play and die, the AI branches from just before your mistake and shows a way through; or the AI gets stuck, you play 10 seconds, and it continues from your branch.
- Closest: [Cartridge](https://github.com/KhallilB/cartridge) (handover) and [playfun](http://tom7.org/mario/mario.pdf) (learns goals from a human recording).
- Novelty: **medium-high.** I found no direct equivalent. It extends A and gives a reason to use the tool rather than only watch it.

**Angle C: Find the real mistake.** After a death, search backwards through snapshots for the last state from which survival was still likely, label that decision as the mistake, and practise there.
- Closest: Go-Explore's backward algorithm ([arXiv 2004.12919](https://arxiv.org/abs/2004.12919)), [OPTS-TTPO](https://arxiv.org/abs/2609.40035) (chooses branch points by estimated performance difference) and [Planarian](https://arxiv.org/abs/2609.35366) (an LLM picks the rollback point).
- Novelty: **low-medium as research, medium as an explainable feature** ("you were doomed 2.3 seconds before you died"). I did not do a dedicated literature search on dead-end detection, so do not claim a research first.

**Angle D: An honest "does rewinding help?" study on Game Boy games.** Same compute, with and without save-state restarts, always evaluated from a cold start with no rewinds and random start delays.
- Closest: the [UCM thesis](https://github.com/AlvarezIglesias/pokemon-red-via-exploration) (Pokémon Red only) and [OPTS-TTPO](https://arxiv.org/abs/2609.40035) (Atari).
- Novelty: **medium**, for non-Pokémon Game Boy games. Cheap, credible, and it survives a negative result.

**Angle E: A Rust core built for forking.** Permissively licensed, with tiny snapshots, thousands of branches in memory, native and WebAssembly, and published fork/restore benchmarks.
- Closest: [gbxcule](https://github.com/bkase/gbxcule) (GPU, no licence, abandoned), [EmuRust](https://arxiv.org/html/2603.12145v2) (no public repo found) and [boytacean](https://github.com/joamag/boytacean) (Apache-2.0, has a Python library).
- Novelty: **low-medium.** Good engineering story and useful to A and B, but weak as a headline.

### Inferences
- **Recommendation: A + B as the product, C as its signature feature, D as the evidence, E only as far as A needs it.**
- Suggested positioning: "Watch an AI learn from its mistakes, and step into any of them yourself." Avoid "first AI to use save states on Game Boy", which is false.
- Scope for a solo developer: one or two short games (platformer level or puzzle), CPU only, simple Go-Explore first, learned policy second. Pokémon Red needed 4 RTX 4090 machines and months of work from a team.
- Use freely licensed homebrew ROMs for any public browser demo, since commercial ROMs cannot be distributed with it.

### Gaps
- Novelty ratings are judgements from a one-day search, not a formal review. Before publishing any "first" claim, repeat the search on YouTube, Reddit and Discord, and on papers about dead-end or irreversibility detection in RL.
- No evidence was gathered on how many people would want to use such a tool, beyond the TASVideos wishlist entry.
