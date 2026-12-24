# Can a player learn the trap doors that take several steps of reasoning? Plan

Written on 24 December 2026, before any game on the test floors. The results are in
[foresight.md](foresight.md).

## Question

A [small network](learned-player.md) learned to play *Libbet* from its mistakes and clears
about 90% of new floors. A hand-written expert clears all of them. What the network misses
are "deep" trap doors: tiles from which moves lead on, but never back. Even a network that
was [shown everything](when-rewinding-helps.md) on its training floors cleared only 92%.

Can a player that learns from play alone close that gap, if its network can think in
steps?

## What is already there, and what is new

The present player already learns a model of single presses and plans with it: a network
foresees what each press does, and a fixed procedure looks 25 moves ahead in that. So
planning is not what is missing. The weak part is the foresight. The network must tell
from 7x7 tiles, in one go, whether a tile is a trap door.

The new network keeps a few numbers for every tile, its notes. In one step of thinking,
every tile rewrites its notes from the notes of the tiles its 8 presses lead to. The same
small rule is used for all tiles and all 16 steps, so what is known about one tile can
travel over the floor. After that, the result of a press is foreseen from the kind of
press and the notes of the tile it leads to. The planner on top is unchanged.

> **Added on 24 December 2026 after the results:** the number 16 was not explained here. It
> was chosen because the longest way back to the start on a training floor is 12 moves.
> That was measured with the true rule of the trap doors, so knowledge of the rule went
> into it. The kinds with fewer steps, listed below, show how much it matters.

**Built in**, by us:

- the floor is a grid; a roll goes one tile and a jump two; directions work alike; only
  the difference between two shades matters. The present network has all of this too;
- **new:** what a tile is like may depend on the tiles its presses lead to, and on theirs,
  and so on. For each of its numbers, a tile takes the largest that any of its presses
  lets through;
- wanting arrows and the door, and looking ahead: as in the present player.

**Learned**, from play alone: which presses are refused, which leave an arrow, when the
door lets Libbet out, which presses matter for a tile, what the notes mean, and which
tiles are trap doors. The network is not told that trap doors have to do with a way back,
and not where Libbet stands.

**A warning.** We knew the true rule of the trap doors (no way back) when we chose this
kind of network, and it is a kind that can express such a rule. So a good result shows
that the rule can be learned from falls by a suitable network. It does not show that a
network would find out by itself that it should think in steps. The kinds with fewer steps
below show how much depends on that choice.

The player sees what `learn.look` gives it: shades, arrows, door, score and place. The
hidden trap door flags are used only to sort the floors in the tables.

## Kinds of player

| Name | What it is |
|---|---|
| `steps` | the new network, 16 steps |
| `nearby` | (a) the present network and its learning, unchanged |
| `steps, no falls` | (b) `steps`, with the falls left out of its experience: the same planner without knowledge of trap doors |
| `expert`, `planner` | (c) the hand-written ones, with and without the trap door rule |
| `nearby, evenly` | the present network, shown its experience as `steps` is |
| `whole floor` | the same, and it sees every tile of the floor |
| `no steps`, `1 step`, `2 steps`, `4 steps` | the new network with less thinking |

`steps` is shown every floor equally often and every different press on it equally often,
while the present network is shown every press as often as it happened. `nearby, evenly`
is there so that this is not mistaken for an effect of thinking.

## Experience

Random play on the training floors, where a fall takes back one move, as in the first
study. Every kind gets the same play: 40,000 frames on each training floor (a roll takes
33 frames, a jump 69). `steps`, `nearby` and `nearby, evenly` also learn from 2,500, 5,000,
10,000 and 20,000 frames per floor. Besides that, `steps` and `nearby` are shown every press
on every safe tile of the training floors.

There are 8 networks of every kind and amount. Network number *k* of every kind learns
from the same play, so kinds are compared network by network and floor by floor.

## Floors

The game has 256 seeds in 4 useful sizes (4x4, 6x4, 6x6, 8x6). Earlier studies have used
all of them, so no seed is new to the project. This study splits them with a new shuffle
(number 2; the first study used 0, the second 1): 100 seeds for training, 36 for
validation, 120 for the test. Nothing here was chosen by looking at these test seeds. Only
the kinds of floors were counted: 226 test floors, 101 where no trap door can be entered,
110 where every one that can be entered is a dead end, and 15 with a deep one.

> **Correction, added on 24 December 2026 after the results:** the game does not have only
> 256 seeds. That is how many this project's way of starting it can give. The game itself
> takes 65,536, so floors that are new to the project could have been made. An independent
> check later did so; see the [results](foresight.md).

Every network plays every test floor once, without rewinding. A fall ends the attempt and
the limit is 10 presses per tile, as before.

Fifteen floors are few. So 4 networks of `steps` and `nearby` will also learn from 100 of the
test seeds and play all floors of the 136 other seeds, about 276 with 23 deep ones. That is
a repeat, not a fresh test, because the design was chosen on those floors.

## Comparisons

The measure is the share of floors cleared. Intervals draw the networks and the seeds
(with all their floors) again, 20,000 times. Eight comparisons are planned:

1. `steps` against `nearby`, 40,000 frames, all floors: the main one;
2. the same on the 15 deep floors;
3. `steps` against `steps, no falls`;
4. `steps` against `expert`;
5. `steps` against `nearby, evenly`;
6. `steps` against `whole floor`: is it the thinking, or just seeing more?
7. `steps` against `1 step`;
8. `steps` against `nearby, evenly` after 10,000 frames.

A difference counts as found if its interval leaves out zero after correction for eight
comparisons (Bonferroni: 99.4% intervals). It is "practically none" if that whole interval
is within 5 points, and otherwise "not settled". The gap to the expert counts as closed if
comparison 4 is "practically none". Everything else is extra.

> **Added on 24 December 2026 after the results:** a comparison was missing here. Simple
> rules, fitted to the same falls without any network, should have been among the kinds of
> player. An independent check pointed that out, and they were added afterwards.

20 cleared floors of `steps`, picked at random, and 20 more of its cleared deep floors will
be played again from power-on in PyBoy, an emulator that shares no code with ours.

## Tried on training and validation floors

The variants were compared on the 136 seeds for training and validation, by learning on
three quarters of them and looking at the rest (276 floors, 23 deep), after 40,000 frames.
A floor counted as understood if a network was right about the fall for every press that
can be reached.

| Variant | Dead ends | Deep |
|---|---|---|
| each press adds something to the notes it passes on | 123/124 | 20/23 |
| each press lets a share of them through | 124/124 | 21/23 |
| the same, with weights that shrink a little in every round | 124/124 | 23/23, 22/23 |
| the same, not told where Libbet stands (**chosen**) | 124/124 | 21/23, 23/23 |
| the same with 1,000 rounds of learning instead of 2,000 | 124/124 | 19/23 |
| fewer notes (2 or 4 instead of 8) | 89 to 124 | 4 to 18 |

Two numbers are two sets of networks. Four other variants, in between these, gave 19 to 23.
The chosen one was taken because it is told less and does as well.

The whole program was tried once with 2 networks of each kind on the 72 validation floors.
After 40,000 frames `steps` cleared 72 and 72 of them, `nearby` 63 and 64, `whole floor` 54 and
56, `1 step` 63 and 65. So a clear gap is expected. Those floors helped to choose the
variant, so the test may turn out a little worse.

## Command

```sh
python -m rewind_tree.foresight --on test --out docs/results/foresight.csv
python -m rewind_tree.foresight --on again --out runs/foresight-again.csv
```

It takes about an hour with 2 processes. The run ends after that many networks, whatever
the results look like.
