# A player that learns from rewinding: plan

Written on 24 December 2026, before any game on the test floors. The results are in
[learned-player.md](learned-player.md).

## Question

The search in this project plays *Libbet* with random moves and takes back its
mistakes. It finds a route for one floor and learns nothing. Can what it went through
teach a player that then clears **floors it has never seen, without rewinding**? And is
it the rewinding that helps?

## What the player sees

Only what is on the screen, read from the game's memory:

| Read | Address | On the screen |
|---|---|---|
| Shade of each tile (bits 0-1) and arrows left on it (bits 4-7) | `C4A8`-`C4E7` | yes |
| Size of the floor | `C4E8`, `C4E9` | yes |
| Libbet's place | `C4EA`, `C4EB` | yes |
| Score and highest score | `C4EC`, `C4ED` | yes |
| Where the door is, and whether it is open | `C4EE`, `C4EF` | yes |

**Trap doors are not on the screen.** The game draws them exactly like other tiles until
somebody falls in. This was checked on all 1,024 floors from 4x4 to 8x6: within each
place and shade, the pictures with and without a trap door are the same, dot for dot. So
the flag for trap doors (bit 2) and the one for tiles stepped on (bit 3) are removed
before the player sees the floor.

They can still be worked out. On all 1,024 floors the trap doors are exactly the tiles
from which Libbet could never come back to the entrance, given the shades. A person can
see that; nobody tells the learning player.

## Floors

A seed gives related floors in different sizes: 6x4 and 6x6 floors of the same seed
have 48% of their tiles in common on average, against 25% by chance. So **seeds** are
split, not floors: 100 for training, 36 for validation and 120 for the test, shuffled
with a fixed number. No two usable floors of one size are the same or mirrored, turned or
shade-shifted copies; the closest pair has 75% of its tiles in common (4x4; at most 67%
in larger sizes).

A floor is used if it has a trap door and can be cleared without falling, as in the
[rewind study](rewind-study.md). One more rule is needed: the tile before the exit must
not be a trap door. That removes one floor (6x6, seed 115).

The player learns on 4x4, 6x4 and 6x6 floors. The test uses the test seeds in those
sizes and also in **8x6, a size it never trained on**.

## Learning

1. **Search.** Random moves for 40,000 frames on each training floor. A fall takes back
   one move (`undo`). After clearing a floor it starts again on the same one.
2. **Learn.** A small network (345 inputs, layers of 64 and 32, about 24,000 weights, in
   plain numpy) learns from every press what it led to: refused, moved, moved and left an
   arrow, fell, or left through the door. It sees the 7x7 tiles around the place where
   the move would land.
3. **Play.** At every move the player looks up to 25 moves ahead in what the network
   expects, and goes for the nearest new arrow or the open door while avoiding expected
   falls. This happens in its head: the game is never tried out or rewound.

What is built in, and not learned: how far a roll and a jump go, that arrows are wanted,
that the four shades form a circle, and that all directions work alike (the door aside).
What is learned: which moves are allowed, which leave arrows, how to leave, and where
trap doors are.

## Players compared

All play without rewinding, on the same floors, with a limit of 10 presses per tile
(160, 240, 360 and 480). Refused presses count. A fall ends the attempt.

| Learned | From |
|---|---|
| `rewinds` | the search that takes back one move |
| `restarts` | the same number of frames, but a fall starts the floor again: no rewinding |
| `no-mistakes` | as `rewinds`, with the falls removed |
| `imitation` | only the routes that cleared a floor; it copies their moves |
| `rewinds-little`, `restarts-little` | as above, with 10,000 frames per floor |

| Hand-written | Plays |
|---|---|
| `random` | any press |
| `legal` | random moves the game allows |
| `greedy` | a move that leaves a new arrow if there is one, else a random allowed move |
| `careful` | the same, but never enters a tile that has no way out |
| `planner` | knows all rules for moving, takes the shortest way to a new arrow; knows nothing about trap doors |
| `expert` | the same, and works out every trap door from the shades |

"Avoiding visible trap doors" is not among them because none are visible.

`expert` is the best that can be expected. It was written after looking at all 1,024
floors, test floors included, so it is a yardstick and not a fair rival.

Each kind of network is trained 5 times (10 times with little experience) from different
random starts, and plays each floor once per network. To save time, the two kinds with
little experience do not play 8x6. Hand-written players play each
floor 5 times.

## Measures

**Main: the share of attempts that clear the floor.** Second: the share of the move limit
used, where a failed attempt counts as all of it.

Differences are on the same floors. The 95% intervals come from drawing both the test
seeds (with all their floors) and the networks again with replacement, 10,000 times.

The three comparisons that answer the question, on the sizes trained on:

1. `rewinds` against `planner`: did it learn anything a player with the plain rules
   lacks?
2. `rewinds` against `no-mistakes`: do the mistakes teach it?
3. `rewinds` against `restarts`: does it matter that mistakes were *rewound*?

A difference counts as found if its interval leaves out zero, and as practically nothing
if the whole interval is within 5 points. Otherwise it is not settled. All other
comparisons, including 8x6, are extra and not corrected for their number.

## Decided on validation floors

- A first version, a network that directly judged how good each move is (Q-learning on
  the same presses), learned its training floors by heart: it cleared 0 to 9% of
  validation floors in three versions. It was dropped for the design above.
- The price of a mistake (2 arrows) and of a press (0.1), the number of training steps
  (6,000) and the weight decay were chosen from 31 combinations, each tried with one
  network. Most of those near the choice cleared 85 to 90%. Ten times the weight decay,
  or a price of a press close to the price of a mistake, did real harm.
- The amounts of experience: 2,500 and 5,000 frames per floor taught almost nothing, with
  10,000 the networks differed a lot from each other, and 20,000 was nearly enough.
- The move limit, from the hand-written players: enough for `expert` three times over.

With the final design, on the 41 validation floors of the sizes trained on:

| Player | Cleared |
|---|---|
| `rewinds` | 187 of 205 |
| `restarts` | 183 of 205 |
| `no-mistakes` | 83 of 205 |
| `imitation` | 18 of 205 |
| `rewinds-little` | 204 of 410 |
| `restarts-little` | 203 of 410 |
| `random` | 0 of 205 |
| `legal` | 29 of 205 |
| `greedy` | 54 of 205 |
| `careful` | 82 of 205 |
| `planner` | 86 of 205 |
| `expert` | 205 of 205 |

So the expected answers are: yes to the first two questions, and no difference for the
third.

## Checks

A random 40 of the games won by `rewinds` are played again from power-on in PyBoy, which
shares no code with the emulator used for the study. Every move must give the same tiles,
place, score and number of frames in both, and the last must clear the floor.

## Command

```sh
python -m rewind_tree.learn_study --on test --out docs/results/learned-player.csv
```

It repeats the search and the training from nothing, with 3 processes, and is expected to
take 30 to 45 minutes.

## Corrected after the run

The sentence about where trap doors are was not exact. They are the tiles that Libbet
could not both get to and come back from, so some are tiles she can never enter. Among
the tiles she can enter, the sentence is right. No player, setting or measure changed.

The command above would now overwrite the published games. To repeat the study, give
`--out` a file in `runs/` instead.
