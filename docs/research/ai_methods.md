# AI methods for a Game Boy agent that rewinds to earlier save states

State as of 23 December 2026. Bullets under "Cited Findings" are published claims. Everything under "Inferences" is this researcher's own reasoning or estimate, marked **[EST]** where it is a number. "GE-2019" = the first Go-Explore paper (arXiv 1901.10995). "GE-Nature" = the revised version (arXiv 2004.12919, published in Nature 2021). They use different settings and scores, so do not mix their numbers. **[MEASURED]** marks figures taken later on this project's Windows 11 PC, in one informal run; they are not published results.

## 1. How does Go-Explore work in detail, and what were its results and compute costs?

### Takeaway
Go-Explore keeps an archive of "cells" (coarse game situations), each with a save state, reloads a promising one, explores with random button presses, and stores anything new or better. No neural network is needed until the optional second phase, which turns found trajectories into a noise-tolerant policy and is by far the more expensive half.

### Cited Findings

**Loop and archive**
- Each new cell stores four things: the full trajectory from the start, the environment state, the cumulative score, and the trajectory length — [GE-2019 §2.1.5](https://arxiv.org/pdf/1901.10995)
- An existing cell is overwritten when a new route has a higher score, or the same score with a shorter trajectory. Its "times chosen" counts are then reset, but its "times seen" count is not — [GE-2019 §2.1.5](https://arxiv.org/pdf/1901.10995)
- The method targets two failures of ordinary curiosity-driven RL. "Detachment" is forgetting a promising frontier. "Derailment" is failing to get back to it because of exploration noise — [GE-2019](https://arxiv.org/pdf/1901.10995)
- No neural network was used in the exploration phase; purely random actions sufficed — [GE-2019 §2.1.4](https://arxiv.org/pdf/1901.10995)

**Cells without domain knowledge**
- GE-2019: greyscale, shrink to 11×8 pixels, reduce to 8 intensity levels — [GE-2019](https://ar5iv.labs.arxiv.org/html/1901.10995)
- GE-Nature: width, height and depth are chosen automatically. A randomised search scores each candidate by the normalised entropy of how sample frames spread across cells, divided by a penalty for missing a target cell count. The sample is up to 10,000 recent frames, each unseen frame added with 1% probability — [GE-Nature, Methods](https://arxiv.org/pdf/2004.12919)
- The representation is recomputed during the run and the old archive converted. If the archive ends up above 50K cells, it is recomputed again after one more iteration — [GE-Nature, Ext. Data Fig. 3](https://arxiv.org/pdf/2004.12919)

**Cells with domain knowledge**
- Pitfall: room plus discretised x,y. Montezuma's Revenge: room, x,y, level, and which keys are held (including the room each came from) — [GE-Nature, Methods](https://arxiv.org/pdf/2004.12919)
- x,y grid: 16×16 in GE-2019; 8×16 pixels in GE-Nature — [GE-2019 Table 2](https://arxiv.org/pdf/1901.10995); [GE-Nature Ext. Data Table 1](https://arxiv.org/pdf/2004.12919)
- The authors read these features from pixels, partly because RAM was sometimes unreliable: during room transitions, room number and x,y update at different times and are briefly inconsistent — [GE-2019 App. A.3](https://arxiv.org/pdf/1901.10995)

**Cell selection weights**
- GE-Nature (simple): probability proportional to W = 1/√(C_seen + 1), where C_seen is the number of exploration steps in which the cell was visited — [GE-Nature Ext. Data Table 1](https://arxiv.org/pdf/2004.12919)
- GE-Nature, Montezuma with domain knowledge: W_total = 0.1^(L−l) × (W + W_location), where W_location = (2−h)/10 + k. Here h = number of horizontal neighbours already archived, k = 1 for the cell with most keys at that location, l = cell level, L = highest level reached — [GE-Nature eqs. 4–5](https://arxiv.org/pdf/2004.12919)
- An equivalent neighbour bonus gave no substantial gain on Pitfall — [GE-Nature](https://arxiv.org/pdf/2004.12919)
- GE-2019 (more complex): sum of count subscores w_a·(1/(v+0.001))^0.5 + 0.00001 over "times chosen", "times chosen since new" and "times seen", plus neighbour bonuses. Weights were grid-searched per game — [GE-2019 App. A.5–A.6](https://arxiv.org/pdf/1901.10995)

**Explore step**
- 100 random actions per return in Atari, with 95% probability of repeating the previous action. The agent acts every 4 frames. A batch of 100 cells is explored in parallel — [GE-Nature, Methods](https://arxiv.org/pdf/2004.12919)

**Return by restore versus policy-based return**
- Restoring is far cheaper than replaying. Solving Montezuma level 1 took 58M frames with restore, versus a hypothetical 1.5B if every trajectory had been replayed — [GE-2019 Table 3](https://arxiv.org/pdf/1901.10995)
- Policy-based Go-Explore instead trains a goal-conditioned PPO policy that follows the stored route cell by cell. It needs no save states during return and removes the separate robustification phase, but it is less frame-efficient at returning — [GE-Nature](https://arxiv.org/pdf/2004.12919)
- Sampling actions from that policy eventually found over four times more cells than random actions — [GE-Nature](https://arxiv.org/pdf/2004.12919)
- Policy-based scores (domain knowledge): 97,728 on Montezuma and 20,093 on Pitfall — [GE-Nature](https://arxiv.org/pdf/2004.12919)

**Robustification**
- Uses the "backward algorithm": start near the end of a demonstration, train PPO until it matches the demonstration, then move the start earlier — [GE-Nature SI](https://arxiv.org/pdf/2004.12919)
- Atari runs used 10 demonstrations from 10 separate exploration runs, plus one "virtual" zero-length demonstration (normal start), plus self-imitation learning — [GE-Nature SI](https://arxiv.org/pdf/2004.12919)
- Using one demonstration worked only 40% of the time; using 10 worked in all 5 runs — [GE-2019](https://ar5iv.labs.arxiv.org/html/1901.10995)
- Full-length Pitfall trajectories failed to robustify; they had to be truncated — [GE-2019](https://ar5iv.labs.arxiv.org/html/1901.10995)

**Results**

| Setting | Montezuma's Revenge | Pitfall | Source |
|---|---|---|---|
| GE-2019, no domain knowledge | Level 1 solved in 57 of 100 runs; robust policy mean 43,763 | ~22 rooms, no reward; not robustified | [GE-2019](https://ar5iv.labs.arxiv.org/html/1901.10995) |
| GE-2019, domain knowledge | Robust policy mean 666,474 | Robust policy mean 59,494 | [GE-2019](https://ar5iv.labs.arxiv.org/html/1901.10995) |
| GE-Nature, no domain knowledge | 43,791 | 6,954 | [GE-Nature SI Table 1](https://arxiv.org/pdf/2004.12919) |
| GE-Nature, domain knowledge | 1,731,645 | 102,571 (max is 112,000) | [GE-Nature](https://arxiv.org/pdf/2004.12919) |

- GE-Nature reports superhuman exploration-phase trajectories on all 55 OpenAI Gym Atari games — [GE-Nature](https://arxiv.org/pdf/2004.12919)
- Against Agent57 it won 7 of 11 hard games and lost on Gravitar, Pitfall, Solaris and Venture (no domain knowledge). It was evaluated with sticky actions and Agent57 was not — [GE-Nature SI](https://arxiv.org/pdf/2004.12919)

**Compute costs**

| Phase | Frames | Hardware | Time | Source |
|---|---|---|---|---|
| Exploration, Montezuma level 1, domain knowledge | 58M | 22 CPU cores, no GPU | 0.9 h | [GE-2019 Table 3](https://arxiv.org/pdf/1901.10995) |
| Exploration, Montezuma level 1, no domain knowledge | 640M | same | 10.8 h | [GE-2019 Table 4](https://arxiv.org/pdf/1901.10995) |
| Exploration, full run, no domain knowledge | 1.2B | same | 26.9 h | [GE-2019 A.8](https://arxiv.org/pdf/1901.10995) |
| Exploration, full run, Pitfall domain knowledge | 4.0B | same | 186.3 h | [GE-2019 A.8](https://arxiv.org/pdf/1901.10995) |
| Robustification, Montezuma no domain knowledge | 4.35B | 16 GPUs | 2.4 days | [GE-2019 A.8](https://arxiv.org/pdf/1901.10995) |
| Robustification, Pitfall | 8.2B | 16 GPUs | 4.5 days | [GE-2019 A.8](https://arxiv.org/pdf/1901.10995) |
| GE-Nature exploration | 1B–2B | 44 CPUs, 96 GB RAM | not stated | [GE-Nature SI](https://arxiv.org/pdf/2004.12919) |
| GE-Nature robustification | 10B typical | 8 machines × (11 CPUs, 24 GB, 1 GPU) | not stated | [GE-Nature SI](https://arxiv.org/pdf/2004.12919) |

- Memory: all GE-2019 exploration runs fitted in 50 GB RAM. Final serialised archives averaged 341 MB (Montezuma, no domain knowledge) and 2.8 GB (with) — [GE-2019 A.8](https://arxiv.org/pdf/1901.10995)
- Storing trajectories as linked lists (each cell holds only the actions since its parent) would keep memory growth linear; the authors suggest this but did not use it — [GE-2019 A.8](https://arxiv.org/pdf/1901.10995)
- Official code was archived read-only on 5 January 2024 — [uber-research/go-explore](https://github.com/uber-research/go-explore). The robustified version was tested on Python 3.6 with TensorFlow 1.5.2, Horovod and MPI — [robustified README](https://raw.githubusercontent.com/uber-research/go-explore/master/robustified/README.md)

### Inferences
- The exploration phase suits one student: CPU-only, simple, and useful alone. The robustification phase as published does not.
- Domain-knowledge cells solved level 1 with about 11 times fewer frames (58M vs 640M). For Game Boy, good RAM-based cells probably matter more than any algorithm choice.
- Reimplementing the exploration loop is more sensible than running the official code on modern Windows.
- Start with the simple 1/√(C_seen+1) weight; the grid-searched version is hard to justify for a small project.

### Gaps
- GE-Nature does not give wall-clock hours per run in the sections read.
- No published Go-Explore implementation for Game Boy was found in four differently worded searches. The closest is Pokémon "swarming" (section 2).

## 2. What later work improves on or relates to it, and what does each contribute?

### Takeaway
Learned representations remove hand-made cells but need a GPU and have not clearly beaten good hand-made cells. The two most relevant additions for this project are Pokémon Red "swarming" (PPO with shared save states) and 2026 work on rollback decisions for LLM agents.

### Cited Findings

| Method | What it adds | Evidence | Cost or limit |
|---|---|---|---|
| **Cell-Free Latent Go-Explore** (ICML 2023) | Replaces cells with a learned latent space and density-based goal sampling | Slightly more cells than Go-Explore on Montezuma and Pitfall over 50M frames, in a setting without state resets. Authors say totals were far below full Go-Explore (~5k cells on Montezuma), showing how critical resets and domain knowledge are — [LGE](https://arxiv.org/pdf/2208.14928) | One CPU + one V100 GPU per run — [LGE](https://arxiv.org/pdf/2208.14928) |
| **Time-Myopic Go-Explore** (2022 workshop) | Learns "how many steps apart are these two screens" and adds a cell only if far enough | At Montezuma score 2,500: 248–566 cells versus 2,839 for native. Score at 1M frames: 695 versus 2,303 native on Montezuma, but 2,533 versus 2,130 on Gravitar — [paper, Tables 2–3](https://arxiv.org/pdf/2301.05635) | 8–10 h on one A100 for only 5M frames — [paper](https://arxiv.org/pdf/2301.05635) |
| **Intelligent Go-Explore** (ICLR 2025) | A foundation model picks the state to return to, the action, and what is worth archiving | Success: Game of 24 100% vs 38% classic; BabyAI 84% vs 4%; TextWorld 92% vs 0% — [IGE Table 2](https://arxiv.org/pdf/2405.15143) | $1.04–$2.01 GPT-4 API cost per task; under $2,000 for the paper — [IGE App. E.1](https://arxiv.org/pdf/2405.15143) |
| **Backward algorithm** (2018) | Learns from one demonstration by moving the start point backwards | 74,500 on Montezuma from a 71,500 demonstration; fell to 10,000 average with 25% sticky actions — [Salimans & Chen](https://arxiv.org/pdf/1812.03381) | 128 GPUs for 2 weeks, ~50B frames. Worked much less well on Gravitar and Pitfall — [same](https://arxiv.org/pdf/1812.03381) |
| **Restart distributions** (Tavakoli et al.) | PPO restarted from remembered states: uniform, by TD error, or by episode return | Gains especially in hard-exploration tasks — [paper](https://arxiv.org/pdf/1811.11298) | Changing start states can bias the optimal policy — [same](https://arxiv.org/pdf/1811.11298) |
| **MCTS/UCT with an emulator** | Look-ahead search at every move; can train a fast network by imitation | Beat earlier real-time agents on dense-reward Atari games — [Guo et al. 2014](https://web.eecs.umich.edu/~baveja/Papers/UCTtoCNNsAtariGames-FinalVersion.pdf) | 10,000 trajectories × depth 300 per move; seconds per action, and days per game on a multicore PC to build data — [same](https://web.eecs.umich.edu/~baveja/Papers/UCTtoCNNsAtariGames-FinalVersion.pdf). Scores 0 on Montezuma and Pitfall — [GE-2019 §5](https://arxiv.org/pdf/1901.10995) |
| **MAP-Elites / novelty search** | Keep the best example of each kind of behaviour | Go-Explore's authors call it "an enhanced QD algorithm based on MAP-Elites" — [GE-2019](https://arxiv.org/pdf/1901.10995) | The classical versions evolve controllers; Go-Explore archives states and trajectories instead |

**IGE ablation (useful for deciding where to spend LLM calls)**
- Removing FM *action* selection hurt most in the longer tasks: BabyAI 84→24%, TextWorld 92→0%. Removing FM *state* selection: 84→48% and 92→76%. Removing FM archive filtering: 84→64% and 92→64% — [IGE Table 2](https://arxiv.org/pdf/2405.15143)
- IGE was not tested on Game Boy or Atari. Its tests were Game of 24, BabyAI and TextWorld — [IGE](https://arxiv.org/pdf/2405.15143)

**Pokémon Red (the closest Game Boy evidence)**
- "Swarming": whenever one agent completes a required objective, its save state is recorded and every other agent loads it. The authors credit the Go-Explore paper and say it fixed training data that was too random to learn from — [The Swarm](https://drubinstein.github.io/pokerl/docs/chapter-3/swarm/)
- The authors warn "agents may not generalize", so the save-state tracker is reset each time the game is won — [The Swarm](https://drubinstein.github.io/pokerl/docs/chapter-3/swarm/)
- The project reports beating Pokémon Red by February 2025 with a policy under 10M parameters — [project page](https://drubinstein.github.io/pokerl/). It still relied on scripts for some steps; no stable run with all scripts disabled at once — [Results](https://drubinstein.github.io/pokerl/docs/chapter-4/results/)

**NES precedent for rewind-based play**
- Tom Murphy's 2013 "playfun" searched NES games with save states. It scored moves by running 40 candidate random futures, and every so often returned to a checkpoint and tried to improve the recent input sequence — [paper](http://tom7.org/mario/mario.pdf)
- Caveat: it appeared at SIGBOVIK, a humour venue, so it is not peer-reviewed research. The system and its results are real, but observations are informal — [paper](http://tom7.org/mario/mario.pdf)
- It took about an hour on a high-end desktop to produce 1,000 output frames (16 seconds of play) — [paper](http://tom7.org/mario/mario.pdf)
- Backtracking did not fix the specific problem it was added for (a coin ledge in Mario 1-2); fixing the objective weighting did — [paper](http://tom7.org/mario/mario.pdf)

**2026 rollback work with LLM agents** — see section 5.

### Inferences
- Priority for this project: hand-made cells first, then swarming-style PPO restarts. Learned representations are an optional extension, not a starting point.
- If an LLM is used, the IGE ablation suggests its value lies in choosing actions. That is also the most call-heavy use, so a cheap compromise is to call it only on stuck cells.
- MCTS is a poor main method for long games with sparse rewards, but a short look-ahead is reasonable for local hazards (a jump, a boss).

### Gaps
- LGE's exact Atari cell counts appear only in a plot, so no numbers are quoted.
- The Time-Myopic paper is a workshop paper; no independent replication was found.
- Iterated-width planning (Rollout-IW) was searched for but no source was retrieved.

## 3. Search versus learning, and turning a trajectory into a robust policy

### Takeaway
Search outputs one button sequence that works only from one exact start. Learning outputs a policy that reacts to what it sees. Any claim that "the AI learned to play" needs testing under randomness the search did not see.

### Cited Findings
- "The Brute" is a pure sequence search that exploits Atari's determinism. It beat the best learning method of its time on 45 of 55 games — [Machado et al. 2018](https://arxiv.org/pdf/1709.06009)
- Under 25% sticky actions the Brute collapsed while DQN barely changed: Asterix 6,909→308 (DQN 3,501→3,123); Space Invaders 1,432→148 (DQN 673→687) — [Machado et al. Table 2](https://arxiv.org/pdf/1709.06009)
- Sticky actions: at each step there is a 25% chance the previous action repeats instead of the chosen one — [GE-Nature SI](https://arxiv.org/pdf/2004.12919)
- Random no-op starts (up to 30) are weaker: dynamics stay deterministic and only ~30 starts exist, so memorising remains possible — [GE-Nature SI](https://arxiv.org/pdf/2004.12919)
- Go-Explore's authors argue deterministic training is legitimate if testing is stochastic — [GE-2019](https://arxiv.org/pdf/1901.10995)
- Game Boy games can be deterministic too: Pokémon Red's random numbers depend on player input, so identical inputs give identical results. The authors suggest random button presses at reset as a countermeasure — [Pleines et al.](https://arxiv.org/pdf/2502.19920)
- Backward-algorithm settings in GE-Nature: move the start earlier once 10% of attempts match the demonstration; allowed lag 50 frames; start window 160 frames; discount 0.999 — [GE-Nature Ext. Data Table 1](https://arxiv.org/pdf/2004.12919). The original used a 20% threshold — [Salimans & Chen](https://arxiv.org/pdf/1812.03381)
- Imitating a planner is established: Guo et al. trained a network on UCT's choices. They note a mismatch between the planner's states and those the learner visits — [Guo et al.](https://web.eecs.umich.edu/~baveja/Papers/UCTtoCNNsAtariGames-FinalVersion.pdf)

### Inferences

| Route from trajectory to policy | Compute **[EST]** | Main weakness |
|---|---|---|
| Replay the inputs | none | Breaks with any randomness; not a policy |
| Behaviour cloning on found trajectories | minutes on one GPU | Drifts off the demonstrated path and cannot recover |
| Cloning, then PPO from archive states | hours to days | Needs a reward and tuning |
| Backward algorithm, one short level | hours to days | Can stall at one hard point |
| Backward algorithm, whole game | not realistic on one PC | Published runs used 8–128 GPUs |

- "Search only" is an honest project result if labelled as such. The replay success rate under sticky actions is a cheap, revealing number to report.
- Collecting 10 or more trajectories from independent searches is probably the best cheap way to improve robustification odds, given the 40% versus 100% result.

### Gaps
- No published robustification of a Game Boy trajectory was found, so transfer from Atari is an assumption.

## 4. Cell and reward designs for Game Boy, and known failure modes

### Takeaway
Use a small RAM-derived tuple (level, coarse position, key items) as the cell, with a masked tile-map hash as the fallback for games without a known memory map. Exclude timers, scores and animation from the cell.

### Cited Findings

**What the hardware and emulator expose**
- Background and window tile maps: two 32×32 maps at $9800 and $9C00, one tile index per byte. 160×144 of the 256×256 pixels are visible — [Pan Docs, Tile Maps](https://gbdev.io/pandocs/Tile_Maps.html)
- Sprites: OAM at $FE00–$FE9F, 40 entries of 4 bytes (Y, X, tile, attributes) — [Pan Docs, OAM](https://gbdev.io/pandocs/OAM.html)
- PyBoy exposes save_state/load_state to memory buffers, memory reads, the background tile map, sprites, and `game_area()`, a simplified tile matrix that works without rendering — [PyBoy API](https://docs.pyboy.dk/api/pyboy.html)
- PyBoy's Super Mario Land wrapper gives world, lives, score, time left, and `level_progress` (global X position), plus a `timer_div` start option that randomises when left at None — [wrapper docs](https://docs.pyboy.dk/plugins/game_wrapper_super_mario_land.html)

**Rewards that worked**
- Pokémon Red: +2 per event, +0.005 per new coordinate, a heal reward, and a capped level reward. Removing the navigation reward gave zero milestones; multiplying it by 10 gave 1.04 versus 4.19 baseline — [Pleines et al.](https://arxiv.org/html/2502.19920)
- The popular Pokémon project's V2 replaced a screen-similarity (frame KNN) novelty reward with a coordinate-based one and trains faster with less memory — [PokemonRedExperiments](https://github.com/PWhiddy/PokemonRedExperiments)

**Failure modes with evidence**

| Failure | Evidence |
|---|---|
| Cell explosion | Native archive averaged 7,376 cells versus 381 for a learned one after 1M frames of Gravitar — [Time-Myopic](https://arxiv.org/pdf/2301.05635). A 16-level Pitfall representation ran out of memory — [GE-2019](https://arxiv.org/pdf/1901.10995) |
| Cells too coarse | 11×8×8 cells found no reward in Pitfall — [GE-2019](https://arxiv.org/pdf/1901.10995) |
| Missing key variable | Including key possession improves Montezuma exploration by "several orders of magnitude" — [LGE](https://arxiv.org/pdf/2208.14928) |
| RAM glitches in transitions | Room and x,y briefly disagree — [GE-2019 A.3](https://arxiv.org/pdf/1901.10995) |
| Counters mistaken for progress | playfun's learned objectives included frame counters; the game's frame counter and music cursor helped keep Mario stuck — [playfun](http://tom7.org/mario/mario.pdf) |
| Pausing to avoid losing | playfun paused NES Tetris just before game over and left it paused — [playfun](http://tom7.org/mario/mario.pdf) |
| Dying on purpose | Policy-based Go-Explore sacrificed lives as a shortcut — [GE-Nature SI](https://arxiv.org/pdf/2004.12919). playfun jumped into a pit because lives were not in the objective — [playfun](http://tom7.org/mario/mario.pdf) |
| Exploiting a game bug | Trajectories using a treasure-room bug had to be filtered out — [GE-2019 A.4](https://arxiv.org/pdf/1901.10995) |
| Farming a shaped reward | Healing loops with Leech Seed, 399 heals on average — [Pleines et al.](https://arxiv.org/html/2502.19920); slot machines and A-button spam — [PokeRL project](https://drubinstein.github.io/pokerl/docs/chapter-2/rewards/) |
| Score overflow | Montezuma's score wraps above 1M — [GE-Nature SI](https://arxiv.org/pdf/2004.12919) |
| Dead ends | In negative-reward games the highest-scoring cell may lead inevitably to losses — [GE-Nature](https://arxiv.org/pdf/2004.12919) |

### Inferences

**Suggested cells by game type** (untested proposals)

| Game type | Cell | Leave out |
|---|---|---|
| Platformer (e.g. Super Mario Land) | (world-level, X ÷ 16, Y ÷ 16, power-up state) | score, coins, timer, lives |
| Top-down adventure | (map id, X, Y, key items or event-flag count) | HP, step counters, text boxes |
| Puzzle (Tetris) | (lines cleared, column heights bucketed) | piece animation; weak fit for Go-Explore |
| Unknown game | hash of visible tile map after masking HUD + coarse player-sprite position | animated tiles, all other sprites |

- The raw tile map scrolls, so hash the *visible* window using the scroll registers, not all 32×32 entries.
- To find animated or counter bytes automatically: load one state, press nothing for a few seconds, and mask whatever changes.
- Accept a new cell only after RAM values stay stable for a few frames, which avoids transition glitches.
- Softlock check: a cell chosen many times with no new cells gets a lower weight, and its descendants are deprioritised. The published "times chosen since new" count already measures this.
- Rewards should be tied to one-time events or new coordinates, not repeatable quantities. Remove Start from the action set in games where pausing is useless.

### Gaps
- No published study comparing cell designs on Game Boy games was found.
- Neither Pokémon source read discusses softlocks explicitly.

## 5. Detecting mistakes, choosing the rewind point, and learning when to backtrack

### Takeaway
Published search methods mostly avoid the question: they end a branch on death or after a fixed step budget, then pick any archived state by weight. Explicit "when, where, what to remember" research is recent (2025–2026), mostly on LLM agents or toy grids, with one small Mario result.

### Cited Findings

**Fixed rules**
- Go-Explore explores 100 actions or until the episode ends, then selects again. Montezuma episodes were ended on the first life lost (GE-2019) — [GE-Nature](https://arxiv.org/pdf/2004.12919); [GE-2019 A.3](https://arxiv.org/pdf/1901.10995)
- playfun judges a state by random futures rather than its current score, because Mario can already be doomed while his score looks fine — [playfun](http://tom7.org/mario/mario.pdf)
- playfun typically backtracked several hundred frames. Its author found states where over 30% of random alternatives were better tended to be "stuck, closer to death", but did not use this as a trigger — [playfun](http://tom7.org/mario/mario.pdf)
- A 2026 Pokémon Red project flags loops by tile revisits: a small penalty above three visits per episode and larger above five. Loop episodes fell from 41.2% to 4.7% — [PokeRL, arXiv 2604.10812](https://arxiv.org/pdf/2604.10812)

**Learned signals**
- Reversibility-aware RL learns whether an action can be undone from the time order of events, self-supervised. It was tested on Sokoban and synthetic tasks — [Grinsztajn et al. 2021](https://arxiv.org/pdf/2106.04480)
- "Learning to Undo" (2025) reverts to the previous state when a value estimate breaches a threshold. Cliff falls dropped 99.8% on CliffWalking. Rollback alone gave nearly all the gain, and the reversibility penalty alone was worse than plain Q-learning. Tabular toy tasks only — [arXiv 2510.14503](https://arxiv.org/html/2510.14503v1)

**LLM-agent rollback (2025–2026)**
- *Rollback-Induced Reflection* splits the problem into **when** to roll back, **where** to, and **what** to remember. It combines agent-requested reviews with scheduled ones, using repeated actions, no-effect steps and state cycles as signals. It beat the best baseline by 3.0–6.6 percentage points on average across three benchmarks, none of them video games — [arXiv 2609.18304](https://arxiv.org/pdf/2609.18304)
- *Planarian* let an LLM roll back after bad states such as death. It reports 15× the no-snapshot score in a Mario game and 1.4× in Flappy Bird and simplified Minecraft, within 100 steps — [arXiv 2609.35366](https://arxiv.org/pdf/2609.35366)
- *TextQuests* gave LLMs autosave and restore in 25 text adventures. Progress rose from 47% to 59% (Gemini 2.5 Pro) and 45% to 57% (Claude Sonnet 4.0), but was unchanged at 15% for GPT-4.1 Mini — [arXiv 2507.23701](https://arxiv.org/pdf/2507.23701)
- *AgentRewind* restores the environment with the context and carries a memory of the failed attempt — [arXiv 2608.14380](https://arxiv.org/pdf/2608.14380)

### Inferences

**A practical detector set** (all thresholds are starting guesses **[EST]**)

| Mistake | Signal | Action |
|---|---|---|
| Death | lives fall, or game-over flag | end branch; mark last ~2–5 s as "doomed" |
| Damage | HP falls sharply | note it; do not always rewind |
| No progress | no new cell for N actions (~100–300) | end branch |
| Loop | same cell revisited more than ~5 times | end branch |
| Softlock | cell chosen ~50+ times with no new cell | lower weight strongly |

**Choosing the rewind point** — three options worth comparing in an experiment:
1. *Fixed*: go back k seconds.
2. *Archive-weighted*: the Go-Explore rule.
3. *Escalating*: go back a little, and double the distance after each repeated failure in the same area.

- Do not save in the final moments before death. A cheap check is playfun's idea: run a few short random futures from a candidate state and reject it if all of them die.
- **A sensible research contribution** is comparing these three rules on the same games and frame budget. No such Game Boy comparison was found, though absence from this search is not proof.
- An optional learned version: predict "probability of death or no progress within N steps" from archive data, which comes labelled for free, and rewind when it crosses a threshold.

### Gaps
- Planarian's Mario result covers one game within 100 steps, and no seed count was seen. Treat 15× as indicative only.
- No learned backtracking method was found validated on Atari-scale or Game Boy games.

## 6. Realistic throughput and compute on a CPU-only or single-GPU machine

### Takeaway
Emulation is cheap enough for one-level search overnight on a normal PC. Training a policy across a long game is a multi-day, high-end-hardware task, so limit learning to short segments.

### Cited Findings
- Pokémon Red simulates at 9,403 steps/s with random actions on a Ryzen 7 2700X. At one decision per 24 frames, that is about 392 decisions/s — [Pleines et al.](https://arxiv.org/pdf/2502.19920)
- PyBoy's README claims 1,014× real time without rendering and 625× with, at 60 fps per 1×; benchmark hardware is not stated — [PyBoy](https://github.com/Baekalfen/PyBoy). A mirror of an older README lists 395× and 124× — [Gitee mirror](https://gitee.com/mirrors/PyBoy)
- PyBoy's docs advise the highest practical `tick` count and rendering off for training — [PyBoy API](https://docs.pyboy.dk/api/pyboy.html)
- PPO on Pokémon Red: about 36 hours per training run with 32 workers on clusters. Recurrent (GRU) runs on CPU only averaged 24 days — [Pleines et al.](https://arxiv.org/html/2502.19920)
- PufferLib reports over 6,000 steps/s for Pokémon Red training on a single unnamed desktop — [PufferLib blog](https://pufferai.github.io/build/html/rst/blog.html)
- The game-beating Pokémon project peaked at 10,000 steps/s. Its hardware was four machines, each with an RTX 4090, i9-14900K and 128 GB RAM. One scripted training run took 7 hours; Brock fell in under 30 minutes — [Running](https://drubinstein.github.io/pokerl/docs/chapter-3/running)
- A small-scale example: PokeRL (2026) used four parallel environments on one CPU and GPU for several hundred thousand steps, covering only early tasks — [arXiv 2604.10812](https://arxiv.org/pdf/2604.10812)

### Local measurement
- **[MEASURED]** PyBoy 2.9.1, Python 3.13, one process, no sound, Windows 11: about 10,500 frames/s in Libbet gameplay without rendering and about 10,400 with. `save_state` to a memory buffer took about 9.5 ms and `load_state` about 2.9 ms (medians of 500 repetitions). One state is 153,532 bytes. Later runs were about half as fast: see [PyBoy's speed, measured again](../report.md#pyboys-speed-measured-again).
- One save therefore costs about as much time as emulating 100 frames, and one load about 30 (calculated).

### Inferences
**Search [EST]** — assuming 8 processes at 9,403 frames/s each (75k ideal), derated to about 40k frames/s for save/load, hashing and slower laptops:

| Budget | Time at 40k f/s | Time at 20k f/s | Comparable published milestone |
|---|---|---|---|
| 58M frames | ~0.4 h | ~0.8 h | Montezuma level 1, good cells |
| 640M frames | ~4.4 h | ~8.9 h | Montezuma level 1, pixel cells |
| 1B frames | ~7 h | ~14 h | full domain-knowledge exploration run |

Atari and Game Boy frames are not equally difficult, so these show affordability, not predicted success. For comparison, GE-2019's own figures work out at roughly 12k–18k frames/s on 22 cores.

The local single-process figure is close to the 9,403 frames/s assumed here, but eight processes at once have not been timed. Saving after every action shorter than about 100 frames would take longer than the emulation itself, so save only when a cell is new or improved.

**Learning [EST]** — at 1,000–6,000 decisions/s end to end:

| Budget | Time | Verdict |
|---|---|---|
| 5M decisions | 0.2–1.4 h | fine; short-segment experiments |
| 100M decisions | 4.6–28 h | possible; one or two final runs |
| 2.5B decisions (GE-Nature's 10B frames ÷ 4) | 5–29 days | not realistic |

- The bottleneck is CPU emulation, not the GPU, for small networks. Free cloud GPU sessions usually come with few CPU cores, so keep search on the PC and use the cloud for cloning and network training from saved data.
- Memory: size ≈ number of cells × bytes per state. One PyBoy state is 153,532 bytes **[MEASURED]**, so 50,000 cells need ~7.7 GB uncompressed. Compress states, or store them only for some cells and replay short action lists for the rest.
- Do not rely on the 1,014× claim: it is more than six times the 9,403 frames/s measured in the paper, and nearly six times the 10,500 frames/s measured locally (about 5,000 in [later runs](../report.md#pyboys-speed-measured-again)).

### Gaps
- No published timing for PyBoy save_state/load_state was found. It matters because every return needs a load. It has since been measured locally (see "Local measurement" above), in one informal run on one PC.
- Free cloud GPU quotas were not researched here.
- Whether the 10,000 steps/s peak is per machine or for all four is not stated.

## 7. Fair evaluation

### Takeaway
Compare methods at an equal budget of emulator frames, across several seeds, with uncertainty intervals, and report deterministic and randomised results separately.

### Cited Findings
- Point estimates from a few runs are unreliable. Agarwal et al. recommend interval estimates, performance profiles and the interquartile mean, and provide the `rliable` library — [Agarwal et al. 2021](https://arxiv.org/pdf/2108.13264)
- Sticky actions at 25% are the recommended robustness test because they expose memorised sequences — [Machado et al.](https://arxiv.org/pdf/1709.06009)
- To avoid selection bias, GE-Nature picked its best checkpoint using 100 episodes, then retested it on 1,000 new ones. It averaged 50 exploration runs on focus games and 5 robustification runs — [GE-Nature](https://arxiv.org/pdf/2004.12919)
- Counting skipped frames matters: GE-2019 reports both frames actually run and the hypothetical total if trajectories were replayed — [GE-2019 A.8](https://arxiv.org/pdf/1901.10995)
- The Pokémon Red paper used 5 seeds and 30 episodes per evaluation point; evaluation took as long as training — [Pleines et al.](https://arxiv.org/pdf/2502.19920)
- In-game score can be a poor progress measure; TextQuests uses labelled checkpoints instead — [TextQuests](https://arxiv.org/pdf/2507.23701)

### Inferences

**Baselines, in order of importance**
1. Random play from the start with the same action-repeat setting, no rewinding.
2. Random play that restarts from the *latest* checkpoint only. This isolates the value of the archive.
3. Archive with uniform selection. This isolates the value of the weights.
4. PPO without rewinding, same reward and frame budget.
5. PPO with restarts from archive states.

**Metrics**

| Metric | Applies to |
|---|---|
| Frames to goal (median, with runs that fail counted as censored) | search and learning |
| Success rate at a fixed frame budget | both |
| Furthest checkpoint; distinct cells under one *common* cell definition | both |
| Number of rewinds and frames discarded | rewinding methods |
| Success with sticky actions (0%, 10%, 25%) and random starts | replayed sequences and policies |
| Success on an unseen level | policies only |

**Protocol [EST]**: search methods, at least 10 seeds (they are cheap); PPO, 5 seeds or 3 at minimum with that limit stated; 100 evaluation episodes per policy; bootstrap 95% intervals. Fix the budget and tuning effort for every method before running.

- **Key fairness rule:** a policy tested with rewinding enabled is not comparable to one without. Report "with rewind at test time" as a separate category.
- Never compare archive sizes between methods with different cell definitions.

### Gaps
- No standard Game Boy RL benchmark or leaderboard was found, so results will compare only with the project's own baselines.

## 8. Recommended staged approach

### Takeaway
Build a CPU-only Go-Explore search on one or two simple games first, study rewind rules as the main experiment, and treat policy learning on a short segment as the stretch goal.

### Cited Findings
- Exploration needs no neural network or GPU — [GE-2019](https://arxiv.org/pdf/1901.10995)
- Good cells cut frames to level 1 from 640M to 58M — [GE-2019 Tables 3–4](https://arxiv.org/pdf/1901.10995)
- Save-state sharing made long-horizon PPO workable on a real Game Boy game — [The Swarm](https://drubinstein.github.io/pokerl/docs/chapter-3/swarm/)
- Super Mario Land exposes progress, lives and level through a ready-made PyBoy wrapper — [wrapper docs](https://docs.pyboy.dk/plugins/game_wrapper_super_mario_land.html)

### Inferences

| Stage | Work | Hardware **[EST]** | Move on when |
|---|---|---|---|
| 0. Checks | Measure frames/s, save/load time and state size. Confirm the same state + inputs give identical RAM. The speed, timing and size figures are now measured (section 6) | PC, an hour or two | determinism confirmed |
| 1. Baselines | Random play; random with latest-checkpoint restart | PC, under an hour per run | numbers logged for 10 seeds |
| 2. Archive search | RAM cells, 1/√(C_seen+1) weight, 95% action repeat, 100-action bursts | PC, minutes to overnight | level 1 cleared in most seeds |
| 3. Rewind study (core result) | Compare fixed, archive-weighted and escalating rewind; compare RAM cells with tile-hash cells | PC, several nights | intervals separate, or a clear null result |
| 4. Make it robust (stretch) | 10+ trajectories → cloning → PPO from archive states or backward algorithm, one level, sticky actions on | PC emulation + single GPU, hours to a few days | beats replay and plain PPO at 25% sticky |
| 5. Optional | Learned "doomed state" predictor, or an LLM called only on stuck cells | free GPU, or a small API budget | — |

- **First game:** Super Mario Land. It has a clear progress number, an obvious death signal, and short levels. A second, less linear game would show whether the archive really helps, because "furthest right" is nearly enough for a side-scroller.
- **Avoid at first:** Pokémon Red (very long, reward tuning dominates) and Tetris (little spatial exploration).
- **Why this order:** every stage yields a presentable result, and the risky, costly part comes last.
- **Main risk:** stage 4 may fail even when stage 2 works. Published robustification used 8–128 GPUs, and success from one demonstration was only 40%.
- **Confidence:** high that stages 0–2 are feasible on a normal PC; moderate for stage 3 giving clear differences; low-to-moderate for stage 4.

### Gaps
- No published result confirms Go-Explore's performance on Super Mario Land or any other Game Boy game, so stage 2 success is a reasoned expectation, not a documented one.
- Several 2026 papers cited (2604.10812, 2608.14380, 2609.18304, 2609.35366) are preprints; peer review was not checked.
