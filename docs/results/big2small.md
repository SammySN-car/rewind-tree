# Rewinding in a game that does not announce mistakes: *Big2Small*

The [plan](big2small-plan.md) was written before any puzzle of the study was played. Two
things changed later and are noted there: one check was made smaller to save time, and
puzzles 23 and 27, first missed by mistake, were added. Plan and results were published
together, so the public history cannot show which came first.

In *Libbet* a fall is announced at once, and taking back one move was enough. Here the
same question is asked of *Big2Small*, where a position can be lost without any sign.

## The answers

1. **Big2Small has unannounced dead ends, but in few puzzles.** Of the 39 puzzles that
   could be counted completely, 7 have them. In 6 of those they are at most 1.3% of the
   positions. In puzzle 26 they are 12.8%.
2. **Few does not mean harmless.** In puzzle 38 only 13 of 81,177 positions are silent
   dead ends, yet all 40 `undo` runs ended up trapped in them.
3. **Only going back to saved positions solved anything.** On the seven puzzles with silent
   dead ends, `archive-progress` solved 160 of 170 runs and `archive` 71. Taking back one
   move, starting again and backtracking solved none.
4. **Dead ends are not the main reason.** The order was the same on puzzles without any.
   Even a rule that is told about every dead end solved nothing if it could only take back
   one move. Saved positions helped mostly because random play otherwise keeps returning
   to the same places.

## Does the game have real dead ends?

Three animals slide until something stops them, and all three must stop on their food.
Every reachable position was found by breadth-first search, then marked as solvable or
not.

| Kind of puzzle | Puzzles |
|---|---|
| No dead ends at all | 27 |
| Only visible ones: a mousetrap closes and the mouse is gone | 5: 29, 30, 32, 33 and 37 |
| Also silent ones | 7: 23, 26, 27, 31, 35, 38 and 39 |
| Not known: more than 3,000,000 positions | 1: 36 |

| Puzzle | Positions | Fewest moves to solve | Dead, mouse caught | Dead, silent |
|---|---|---|---|---|
| 23 | 78,514 | 40 | 0 | 36 (0.05%) |
| 26 | 568,455 | 41 | 0 | 73,021 (12.85%) |
| 27 | 1,150,996 | 83 | 0 | 360 (0.03%) |
| 31 | 1,242,387 | 50 | 84,056 (6.77%) | 1,000 (0.08%) |
| 35 | 193,245 | 51 | 12,649 (6.55%) | 95 (0.05%) |
| 38 | 81,177 | 45 | 2,046 (2.52%) | 13 (0.02%) |
| 39 | 1,407,092 | 88 | 190,887 (13.57%) | 18,236 (1.30%) |
| 29 | 66,420 | 41 | 12,154 (18.30%) | 0 |
| 30 | 198,235 | 28 | 4,334 (2.19%) | 0 |
| 32 | 44,129 | 34 | 5,696 (12.91%) | 0 |
| 33 | 208,131 | 47 | 15,241 (7.32%) | 0 |
| 37 | 516,758 | 52 | 8,358 (1.62%) | 0 |

All 40 puzzles are in [`big2small-census.csv`](big2small-census.csv).

Two examples. In puzzle 38 the elephant can be boxed in by walls and the mouse, while the
mouse's only way out is into a trap. The goat can still walk about, so nothing looks
wrong. In puzzle 26 most of the moves that lose the puzzle are the goat's, and the rest
are nearly all the elephant pushing a pipe.

## Is the model the same as the game?

One run can take 28 million moves, too many for the emulator, so runs were played in a
Python model of the rules, which is separate from the code that drives the emulator. That
first model was written after reading the game's source. It passed two checks:

- **16,000 random moves** over all 40 puzzles were made in both. The terrain, the animals'
  places and the kind of move agreed every time. The check is sensitive: leaving any one
  of nine terrain rules out of the model makes it disagree on at least four puzzles.
- **All 744 winning routes** were played in the real game without rewinding. Every
  position on the way matched and every route solved the puzzle.

**The model has since been replaced.** The one now in this repository was written from a
description of the game and from experiments with it, by an author who had not seen the
game's source or the first model. The memory addresses and the numbers that stand for each
terrain still come from the source and its symbol file. The two models were compared
before the first was removed:

- **One mistake was found in the new model.** An animal that met both others in one slide
  could pass through the second. This was wrong in 15 of the 141,432 moves of puzzle 34.
  The real game was asked about ten of them, and the first model was right each time. It
  was corrected in a few lines, by someone who had seen the first model.
- **After that, both agreed on everything:** every move from all 12,935,878 positions of the
  39 puzzles above, and from the first 3,000,000 of puzzle 36. That covers where each move
  leads, the terrain, how many animals are on their food and whether the mouse is caught.
- **The published results still hold.** With the new model the counts of all 39 puzzles are
  the same, and so are all columns of 80 published runs that were played again. It also
  agreed with the real game on 16,000 random moves.

A winning route here is free of loops: 76 moves in the median and at most 171. It is made
of moves the run really made, but is much shorter than the run.

## Which way of rewinding works?

Every rule has the same player: a random choice among the moves it has tried least often
from that position. An attempt ends when the mouse is caught or, for the rules marked with
a number, after that many moves. Each run may use 20 moves for each position of its
puzzle.

Runs that solved the puzzle:

| Rule | 34 | 8 | 32 | 29 | 23 | 38 | 35 | 26 | 27 | 31 | 39 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| *Dead ends* | *none* | *none* | *visible* | *visible* | *silent* | *silent* | *silent* | *silent* | *silent* | *silent* | *silent* |
| `none`: never rewinds | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 | 0/20 | 0/10 | 0/10 | 0/10 |
| `undo`: one move back when the mouse is caught | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 | 0/20 | 0/10 | 0/10 | 0/10 |
| `restart` (1,000): the start | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 | 0/20 | 0/10 | 0/10 | 0/10 |
| `backtrack` (1,000): a random earlier moment | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 | 0/20 | 0/10 | 0/10 | 0/10 |
| `archive` (3): a rarely visited saved position | 40/40 | 38/40 | 0/40 | 36/40 | 25/40 | 30/40 | 2/40 | 3/20 | 1/10 | 10/10 | 0/10 |
| `archive-progress` (3): the same, favouring animals on food | 40/40 | 40/40 | 9/40 | 38/40 | 40/40 | 40/40 | 40/40 | 20/20 | 10/10 | 10/10 | 0/10 |
| `oracle`: told about dead ends, one move back | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 | 0/20 | 0/10 | 0/10 | 0/10 |
| `oracle-archive` (3): told about dead ends | 40/40 | 38/40 | 0/40 | 36/40 | 22/40 | 28/40 | 6/40 | 6/20 | 1/10 | 10/10 | 0/10 |

95% intervals: 0/40 means 0% to 9%, 0/20 means 0% to 16%, and 0/10 means 0% to 28%. On
the seven silent puzzles together, where puzzles with more runs count for more:

| Rule | Solved | 95% interval |
|---|---|---|
| `archive-progress` | 160/170 | 90% to 97% |
| `oracle-archive` | 73/170 | 36% to 50% |
| `archive` | 71/170 | 35% to 49% |
| each of the other five | 0/170 | 0% to 2% |

Share of the budget used on average, where an unsolved run counts as 100%, with 95%
intervals:

| Puzzle | `archive` | `oracle-archive` | `archive-progress` |
|---|---|---|---|
| 23 | 85% (80 to 90) | 86% (80 to 92) | 48% (44 to 52) |
| 38 | 80% (75 to 85) | 81% (75 to 87) | 39% (34 to 43) |
| 35 | 100% (99 to 100) | 98% (97 to 100) | 66% (62 to 70) |
| 26 | 97% (91 to 100) | 97% (94 to 99) | 45% (39 to 51) |
| 27 | 99% (96 to 100) | 96% (88 to 100) | 57% (50 to 64) |
| 31 | 14% (11 to 18) | 15% (12 to 18) | 6% (5 to 7) |
| 39 | 100% | 100% | 100% |

### What silence costs

| Puzzle | `undo` runs trapped in a silent dead end | `undo` moves wasted there | `archive-progress` moves wasted there |
|---|---|---|---|
| 23 | 0/40 | 0% | under 0.1% |
| 38 | 40/40 | 71.7% | under 0.1% |
| 35 | 3/40 | 4.1% | under 0.1% |
| 26 | 20/20 | over 99.9% | 10.5% |
| 27 | 8/10 | 44.2% | under 0.1% |
| 31 | 10/10 | 98.7% | under 0.1% |
| 39 | 10/10 | 64.5% | 1.4% |

- **For `undo`, silence is final.** Once in, it never gets out, because nothing tells it
  to rewind.
- **For the archives it costs little.** They enter silent dead ends too, in almost every
  run, but soon jump elsewhere. Being told about dead ends did not clearly help `archive`: 73
  against 71 of 170 runs.

### Does it depend on the settings?

On puzzle 38, every rule with patience was also run with the other values, 40 runs each.

| Patience | 3 | 10 | 100 | 1,000 |
|---|---|---|---|---|
| `restart` | 0 | 0 | 0 | 0 |
| `backtrack` | 0 | 0 | 0 | 0 |
| `archive` | 30 | 0 | 0 | 0 |
| `archive-progress` | 40 | 13 | 0 | 0 |
| `oracle-archive` | 28 | 0 | 0 | 0 |

So the archives need short attempts as well as saved positions. Short attempts alone did
not help the other rules. With a purely random player the picture is the same:
`archive-progress` 38/40, `oracle-archive` 19/40, `archive` 15/40, all others 0/40.

## What this does not show

- **It does not show that archives win because of silent dead ends.** They won without
  them as well. The separate effect of dead ends is only the trapping described above.
- **It is not proof that `undo` or `restart` can never solve these puzzles,** only that
  they did not within the budget.
- **The settings favour the archives somewhat.** Their patience of 3 was picked in a
  pilot on other puzzles. For the other rules no tested value solved a puzzle from its
  start, there or on puzzle 38.
- **`oracle` is not an upper bound for every rule.** It is one for `undo` only, and the
  archives beat it.
- **There are only seven puzzles with silent dead ends,** all by one designer, and the
  three largest had 10 runs per rule. No rule solved puzzle 39.
- **A plain systematic search beats them all on most of these puzzles.** Trying every
  move of every position once, nearest first, finds the solution within 22% to 38% of
  the budget on all 11 puzzles, including 39. `archive-progress` was faster on average
  only on puzzles 34 and 31. Like the archives, it needs every position to be saved.
- **Moves are counted, not time.** Rewinding is free here. In PyBoy, on *Libbet*, one
  save cost about as much as 100 frames, and the archives rewind every three moves and
  save every new position. In this project's own emulator a save costs far less than a
  frame.

## Repeat it

The game is not included. See [`roms/README.md`](../../roms/README.md) for the download.

```sh
python -m rewind_tree.big2small_study check     # model against game, 1 minute
python -m rewind_tree.big2small_study census    # every position of every puzzle
python -m rewind_tree.big2small_study run       # all runs, a few hours on 3 cores
python -m rewind_tree.big2small_study summary   # every setting as tables
```

Every run is in [`big2small.csv`](big2small.csv). `caught` counts trapped mice,
`dead_moves` the moves made when the puzzle was already lost, `first_lost` the first of
those, and `closest` the fewest moves to a solution from anywhere the run stood.
