# Rewind study on *Libbet*: plan

Written on 23 December 2026, before any run of the study. The results are in
[rewind-study.md](rewind-study.md).

## Why again

The first study had 10 layouts per floor size, because PyBoy was slow. That was too few
to tell 9 cleared from 8. This project's own Rust emulator finds exactly the same trees
faster, so the same question can be asked with many more layouts.

## Questions

1. After a fall, is it better to start again, to take back one move, or to jump to a
   saved state from an archive?
2. Does it matter how far you rewind? The first study only took back one move.

## Rules

Every rule plays random moves. Only what happens after a fall differs.

| Rule | After a fall |
|---|---|
| `none` | control: play on from the entrance, as in the real game |
| `restart` | start the floor again |
| `undo`, `undo-2`, `undo-4`, `undo-8` | take back 1, 2, 4 or 8 moves |
| `archive` | go to a rarely tried saved state (also after every 100 moves) |
| `archive-progress` | the same, strongly favouring high scores |

The fatal move is the first one taken back. Presses that did not move Libbet are not
moves. If there are fewer moves than that, the rule goes back to the start.

## Layouts

A layout is used if it has a trap door and can be cleared without falling, as before.
The game itself can only make 256 layouts per floor size the way this project starts
it, and layout 256 is layout 0 again. Layouts 0 to 33 are left out for every size: they
include all layouts of the first study and those looked at while `archive-progress` was
being designed, and a few used to time the emulator for this plan. From 34 on, in order:

| Floor | Layouts | Frames allowed per run |
|---|---|---|
| 4x4 | 52, all there are | 60,000 |
| 6x4 | 90, all there are | 100,000 |
| 6x6 | 100 of 129 | 150,000 |

So 4x4 and 6x4 cannot reach 100 new layouts. The budgets for 4x4 and 6x4 are those of
the first study. The one for 6x6 allows about as many frames per tile. 242 layouts and
8 rules make 1,936 runs. On one layout, all rules get the same random moves until their
first rewind.

## Measure

**Main measure: the share of the frame budget a run used.** A run that did not clear
the floor counts as 100%. This uses more of the information than cleared or not.

**Second measure: the share of layouts cleared.**

## Comparisons

Nine pairs, each on the same layouts:

- `undo` against `restart`, `archive`, `archive-progress` and `none`
- `archive-progress` against `restart` and `archive`
- `undo` against `undo-2`, `undo-4` and `undo-8`

For each pair, the difference in the main measure is averaged over the layouts, with a
95% interval from drawing layouts again with replacement (20,000 times). The p-value
comes from swapping the two rules at random within each layout (20,000 times).

The main result is all 242 layouts together, each counting once, so larger floors weigh
more. Holm's correction covers its nine comparisons. The 27 comparisons for single
sizes are a second set with their own correction. The intervals themselves are not
corrected.

How the outcome will be worded:

- **a difference**: it passes the correction;
- **practically the same**: no difference, and the whole 95% interval lies within 5
  points of the budget either way;
- **not settled**: anything else.

For the second measure there are only 95% intervals (Bonett and Price, for paired
shares), without a test. They are there to compare with the first study.

## Checks

Every winning route is replayed from power-on in the Rust emulator, without rewinding,
and must end with identical memory. A random sample of 60 winning runs is repeated, and
each route is then played in PyBoy, which shares no code with the Rust emulator. Every
move must reach the same tile and score in the same number of frames.

## Commands

```sh
rewind-tree study --floors 4x4 --first-seed 34 --seeds 52 --frames 60000 --out docs/results/rewind-study-4x4.csv
rewind-tree study --floors 6x4 --first-seed 34 --seeds 90 --frames 100000 --out docs/results/rewind-study-6x4.csv
rewind-tree study --floors 6x6 --first-seed 34 --seeds 100 --frames 150000 --out docs/results/rewind-study-6x6.csv
rewind-tree compare docs/results/rewind-study-4x4.csv docs/results/rewind-study-6x4.csv docs/results/rewind-study-6x6.csv --confirm 60
```
