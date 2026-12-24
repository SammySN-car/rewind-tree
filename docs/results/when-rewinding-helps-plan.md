# When does rewinding help a player that learns? Plan

Written on 24 December 2026, before any game on the test floors. The results are in
[when-rewinding-helps.md](when-rewinding-helps.md).

## Question

A [small network](learned-player.md) learned to clear new *Libbet* floors from its
mistakes, but it did not matter whether a mistake was taken back or the floor started
again. That was in a setting where starting again is cheap. So:

1. **Does rewinding help more when getting back is expensive?**
2. **Does it help more when the learner plays for itself** instead of learning from random
   play? Does that also repair its weak spot, trap doors that take two or more steps of
   reasoning?

## What getting back costs in the real game

Measured in the emulator, in frames (60 are one second):

| Way back after a fall | Cost |
|---|---|
| The game's own: Libbet is put back at the entrance and keeps her arrows | 49 more than a fall that is cut short |
| A new start from power-on, to the first press of Start that works | about 440 |
| From the first floor of the game up to 4x4, 6x4, 6x6, 8x6, played by the expert | 1,700, 3,600, 6,600, 10,900 (medians) |

The last line comes from 60 games by the expert, of which 41, 28, 20 and 17 got that far
without a fall. A roll takes 33 frames and a jump 69. So the game itself hardly charges
anything. The last line is what a game without saves that starts from the first floor
after every mistake would charge at least. It uses floors and times of the real game, but
*Libbet* does not have this rule.

## Ways of getting back that are compared

All get the same number of frames on the same floors, with the same random numbers. After
clearing a floor, all start it again.

| Name | After a fall | Charged |
|---|---|---|
| `undo` | the last move is taken back | nothing |
| `restart` | the floor starts again, from a saved state | nothing |
| `first floor` | the floor starts again | the way up from the first floor, on every return |
| `walk` | as `undo`, but the way to that place is walked again | all moves made since the entrance |
| `price N` | the floor starts again | N frames: **an artificial price** |
| `undo, as few presses` | as `undo`, but it stops after as many presses as `first floor` could make | nothing |

The frames spent on getting back teach nothing. The last line separates two possible
advantages of rewinding: *more* experience and *better* experience.

## Two studies

**Sizes.** The network learns from random play on 24 floors of one size: 4x4, 6x4, 6x6 or
8x6. The larger the floor, the longer it takes to see its far side and an open door. Each
floor gets 160,000 frames, and for comparison 40,000. The artificial price (30,000) is
only tried on 8x6.

**Practice.** The network learns from all training floors of all four sizes, with 10,000
or 40,000 frames each. `random` plays randomly on all of them. `practice` plays randomly on
a quarter of them, learns, plays the next quarter with what it has learned, learns from
everything so far, and so on: three rounds of practice, always on new floors. While it
practises, it remembers what each press did on that floor, plays 5% random presses, and
does not avoid a mistake it expects but has not made there yet.

Yardsticks: `planner` and `expert` from the first study, and `everything`: the same
network, shown the result of every press on every safe tile of the training floors. No way
of playing them could teach it more.

The network, the learning (6,000 steps) and the tested player are those of the first
study, unchanged. The tested player never rewinds, and a fall ends the attempt.

## Floors

Seeds are split as in the first study, but shuffled with another number: 100 for training,
36 for validation, 120 for the test. The first study's test seeds have been used up, so
its split would not be fresh. All 256 seeds the game has were used by some earlier study.
What is new is that nothing in *this* study was chosen by looking at its test seeds. Only
their sizes and kinds of trap doors were counted: 233 floors, 16 of them with a "deep" trap
door, from which moves lead on but never back.

> **Correction, added on 24 December 2026 after the results:** 256 is not a limit of the
> game. It is how many seeds this project's way of starting it can give. The game itself
> takes 65,536, so floors that no study had used could have been made.

Every network plays all test floors of all four sizes, once.

## The model of the game

Random play is now simulated by a model of the rules in Python, because the emulator would
need days. It gives the same tiles, place, score, door and number of frames as the emulator
after every press; the tests check this. The floors themselves are made by the real game.
40 cleared floors will be played again from power-on in PyBoy.

## Measure and comparisons

The measure is the share of test floors cleared. There are 8 networks of every kind, 20
where random play had only 10,000 frames (there they differ most from each other), and 5
of `everything`. Network number *k* of every kind has the same training floors and random
numbers, so kinds are compared network by network and floor by floor. Intervals draw both
the networks and the seeds (with all their floors) again, 20,000 times.

Eighteen comparisons are planned:

- in the size study, at 160,000 frames, for each size: `undo` against `restart`, and `undo`
  against `first floor` (8);
- whether each of these two gaps is larger on 8x6 than on 4x4 (2);
- after 10,000 frames of random play on all sizes: `undo` against `restart` and against
  `first floor` (2);
- in the practice study, for each number of frames: `practice` against `random`, both with
  `undo`; and within `practice`, `undo` against `restart` and against `first floor` (6).

A difference counts as found if its interval leaves out zero after correction for eighteen
comparisons (Bonferroni: 99.7% intervals). It is "practically none" if that whole interval
is within 5 points, and otherwise "not settled". Everything else is extra and not corrected.

The run ends after that many networks, whatever the results look like. If it has to be
stopped earlier, the last complete network number of all kinds is used, and that is said.

## Tried on validation floors

- **Learning on one size** (4 networks each): on 8x6, `undo` cleared more than `restart` with
  160,000 frames, and with 40,000 both cleared nearly nothing. On 4x4 there was no visible
  gap. So a gap that grows with the size is expected.
- **How to practise.** Always aiming for arrows failed when the first round had never seen
  an open door: the player expected the door to refuse it and never tried. A bonus for new
  presses made it too slow to finish floors, and several short rounds on the same floors
  did the same. The version above cleared 56 to 61 of 68 floors with 10,000 frames, against
  2 to 41 for random play. Fearing expected falls while practising was slightly worse.
  Eight rounds instead of four made no clear difference.
- **Prices with many floors.** With all training floors and 40,000 frames, even a price of
  10,000 frames made no visible difference.
- **The whole program with 2 networks of each kind.** All gaps at 160,000 frames were
  between 2 points worse and 10 better for `undo`, none of them clear. After 10,000 frames
  of random play the networks cleared between 0% and about 35%. So more networks were
  given to that case, and its two comparisons were added.
- **Deep trap doors.** No version cleared more than 3 of the 7 validation floors with one,
  and `everything` cleared 0 to 2. So practice is not expected to repair the weak spot.

## Not studied: *Big2Small*

Carrying learned rules over to other puzzles was considered and left out. Each of its 40
puzzles adds its own kinds of terrain, and each of the four teleporters appears in only 2
to 6 puzzles, so learning on some puzzles and planning on others would mostly measure
which terrain happens to be shared. One press slides an animal over many tiles and only
the end is seen. In most puzzles the shortest solution takes more than 25 moves, up to
88, so a few wrong rules are enough to break a plan. A fair version would need new
puzzles made for the purpose.

## Command

```sh
python -m rewind_tree.relearn --on test --out docs/results/when-rewinding-helps.csv
```

It takes 1 to 2 hours with 3 processes.

## Notes added after the run

Nothing above was changed after the results were known. Two sentences turned out wrong:

- "No way of playing them could teach it more" is not true of `everything`. It is shown each
  different press once. On the floors with a deep trap door, networks that learned from
  random play cleared more.
- The price is charged for every return to the entrance, so also after clearing a floor,
  not only after a fall. The first climb is free.
