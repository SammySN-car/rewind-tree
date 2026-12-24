# A player that learns from rewinding: results

The [plan](learned-player-plan.md) was written before any game on the test floors. Only
one sentence of it was corrected later, as noted at its end. Plan and results were
published together, so the public history cannot show which came first. A small network
learned from random play on 119 floors. It then played 243 floors it had never seen,
without rewinding.

![Share of new floors each player cleared](../images/learned-player.svg)

## The answers

1. **Yes, it learned something useful.** It cleared 93% of the attempts on new floors, in
   the sizes it trained on. A hand-written player that knows the rules for moving but
   nothing about trap doors cleared 51%. In a larger size it never trained on, it was 84%
   against 35%.
2. **It learned that from its mistakes.** Trained on the same play with the falls left
   out, it cleared 51%, the same as that hand-written player.
3. **Rewinding the mistakes made practically no difference.** Trained on the same amount
   of play in which a fall starts the floor again, it cleared 91%. The gap is 1.9 points,
   with a 95% interval from 0.5 points worse to 4.6 better.
4. **A hand-written expert is still better.** It works out the trap doors from the shades
   and cleared every floor.

So the mistakes matter, and taking them back is only one way to collect them.

## What there was to learn

**Trap doors cannot be seen.** The game draws them like any other tile until somebody
falls in. But they are not random: of the tiles Libbet can enter, they are exactly those
from which she could never get back. The learning player was not told this. From 1,423
falls into them it learned which tiles look like that, and avoided them on new floors.

## Sizes it trained on

158 new floors: 35 of 4x4, 48 of 6x4 and 75 of 6x6. The limit was 10 presses per tile,
and a fall ended the attempt. "Limit used" is the average share of the allowed presses;
a failed attempt counts as all of them.

| Player | Cleared (95% interval) | Attempts | Fell | Ran out of moves | Limit used |
|---|---|---|---|---|---|
| **Learned** | | | | | |
| `rewinds`: a fall takes back one move | 93.2% (89 to 97) | 736/790 | 6.2% | 0.6% | 31% |
| `restarts`: a fall starts the floor again | 91.3% (87 to 95) | 721/790 | 8.1% | 0.6% | 32% |
| `no-mistakes`: `rewinds` with the falls left out | 50.6% (43 to 58) | 400/790 | 49.4% | 0.0% | 62% |
| `imitation`: copies the routes that cleared a floor | 5.9% (3 to 9) | 47/790 | 45.3% | 48.7% | 99% |
| `rewinds-little`: a quarter of the play | 64.5% (55 to 73) | 1019/1580 | 9.7% | 25.8% | 53% |
| `restarts-little`: a quarter of the play | 61.2% (51 to 71) | 967/1580 | 14.4% | 24.4% | 56% |
| **Hand-written** | | | | | |
| `random`: any press | 0.1% (0 to 1) | 1/790 | 38.4% | 61.5% | 100% |
| `legal`: random allowed moves | 10.9% (7 to 15) | 86/790 | 47.6% | 41.5% | 98% |
| `greedy`: takes a new arrow if one is next to it | 27.2% (21 to 33) | 215/790 | 49.2% | 23.5% | 91% |
| `careful`: greedy, and avoids tiles with no way out | 43.4% (37 to 50) | 343/790 | 3.2% | 53.4% | 86% |
| `planner`: knows the rules, not the trap doors | 50.5% (43 to 58) | 399/790 | 49.5% | 0.0% | 62% |
| `expert`: works out the trap doors too | 100% | 790/790 | 0.0% | 0.0% | 26% |

By size, `rewinds` cleared 171 of 175 attempts on 4x4, 227 of 240 on 6x4 and 338 of 375
on 6x6.

The first three lines are the planned comparisons. The rest are extra.

| Comparison | Cleared, points (95% interval) | Limit used, points (95% interval) |
|---|---|---|
| `rewinds` against `planner` | +42.7 (+35.5 to +49.9) | -31.0 (-36.5 to -25.7) |
| `rewinds` against `no-mistakes` | +42.5 (+35.4 to +49.8) | -31.0 (-36.4 to -25.7) |
| `rewinds` against `restarts` | +1.9 (-0.5 to +4.6): practically nothing | -1.2 (-3.1 to +0.6) |
| `rewinds` against `imitation` | +87.2 (+82.7 to +91.4) | -67.4 (-70.1 to -64.4) |
| `rewinds` against `greedy` | +65.9 (+59.5 to +72.4) | -59.6 (-62.7 to -56.4) |
| `rewinds` against `careful` | +49.7 (+43.0 to +56.8) | -54.4 (-57.6 to -51.1) |
| `rewinds` against `expert` | -6.8 (-10.8 to -3.4) | +5.1 (+2.8 to +7.9) |
| `rewinds-little` against `restarts-little` | +3.3 (-7.7 to +14.8): not settled | -2.5 (-11.2 to +5.9) |

**In fewer moves?** Not fewer than a planner: on floors both cleared, `rewinds` needed
1.7% more moves than `expert`. Its smaller share of the limit against `planner` comes
from failing less often.

## A size it never trained on

85 floors of 8x6. The kinds of player with little experience did not play here.

| Player | Cleared (95% interval) | Attempts | Fell | Limit used |
|---|---|---|---|---|
| `rewinds` | 83.8% (76 to 91) | 356/425 | 15.5% | 39% |
| `restarts` | 81.4% (73 to 89) | 346/425 | 18.6% | 41% |
| `no-mistakes` | 34.6% (25 to 45) | 147/425 | 65.4% | 74% |
| `imitation` | 0.2% (0 to 1) | 1/425 | 61.2% | 100% |
| `random` | 0.0% | 0/425 | 55.8% | 100% |
| `legal` | 1.4% (0 to 4) | 6/425 | 62.1% | 100% |
| `greedy` | 12.0% (6 to 18) | 51/425 | 65.2% | 97% |
| `careful` | 24.7% (17 to 33) | 105/425 | 11.8% | 94% |
| `planner` | 34.6% (25 to 45) | 147/425 | 65.4% | 74% |
| `expert` | 100% | 425/425 | 0.0% | 28% |

`rewinds` cleared 49.2 points more than `planner` (38.6 to 59.8), 2.4 more than
`restarts` (-1.6 to +7.1, not settled) and 16.2 fewer than `expert` (8.9 to 24.2).

## A closer look

These points were looked at after the results were known.

**Many floors are harmless.** On 107 of the 243 floors no trap door can be entered at
all: no other tile leads to one. Any player that knows the rules clears those. They hide
how large the difference is on the rest:

| Test floors (all four sizes) | `rewinds` | `restarts` | `planner` |
|---|---|---|---|
| No trap door can be entered: 107 | 534/535 | 534/535 | 535/535 |
| Every one that can be entered has no way out: 121 | 540/605 | 522/605 | 11/605 |
| From some, Libbet could move on, but never get back: 15 | 18/75 | 11/75 | 0/75 |

**Where it still fails.** The last line is its weak spot. Seeing such a trap door takes
two or more steps of reasoning, there are few of them to learn from, and the network
only sees the 7x7 tiles around the place a move leads to. Later tests point to the small
number: larger networks, and networks that see the whole floor, did not do better on new
floors of this kind.

> **Added on 24 December 2026:** that explanation did not hold up. In a
> [newer study](foresight.md) two kinds of network learned from the same play. The kind used
> here cleared 21% of its games on 15 floors with such trap doors. A kind built to follow
> the moves that lead on from a tile cleared 94%. So another kind of network could learn
> it from the examples there were. A simple rule with the same built-in idea, and no
> network, cleared all of them.

**Why rewinding did not help more.** With the same playing time, taking moves back gave
1,423 falls and 90 cleared floors to learn from, against 960 and 76. Both seem to be
enough here. A quarter of the play was not enough, but there the networks also differ so
much from each other (30% to 82% cleared) that a gap of 10 points could go unnoticed.

## A repeat with other floors

Everything was done once more afterwards with another split of the seeds, new random play
and 3 new networks of each kind. The numbers of floors and networks were fixed before.
Some of these test floors had been used for training or validation above, but not by these
networks.

| Player | 62 floors, sizes trained on | 40 floors of 8x6 |
|---|---|---|
| `rewinds` | 161/186 (87%) | 102/120 (85%) |
| `restarts` | 164/186 (88%) | 94/120 (78%) |
| `no-mistakes` | 84/186 (45%) | 54/120 (45%) |
| `planner` | 86/186 (46%) | 54/120 (45%) |

The answers are the same. The 93% above is a little higher than here, so expect about nine
floors in ten rather than exactly 93%. 24 of 24 winning games were the same in PyBoy.

## What it does not show

- **Learned are the rules, not the plan.** The network learned what each press does,
  including where trap doors are. Looking ahead and wanting arrows were written by hand.
  A network that had to learn how to play directly learned its training floors by heart
  and cleared under 10% of the validation floors.
- Some more knowledge is built in: how far moves go, that shades form a circle and that
  directions work alike. Without it, more play would probably be needed.
- `imitation` copies *random* routes that happened to succeed. It says little about
  imitating a good player.
- The trap door rule was found by looking at all 1,024 floors. Only `careful` and
  `expert` use it, but it may have influenced the design of the network, for example how
  far it sees.
- It says nothing about other games. In *Libbet* a mistake is announced at once, and
  starting again is cheap. A [later study](when-rewinding-helps.md) charged for every
  return to the entrance. That did not measurably hurt the learner, but the gap between
  rewinding and starting again depended on how much play there was to learn from.
- The search and the learning were done once each way, one after the other. The
  [later study](when-rewinding-helps.md) let the learned player play again and learn from
  that. With little play this cleared far more floors, mostly because it learned how to
  leave. With as much play as here it cleared no more.

## Checks

- 40 games won by `rewinds`, picked at random, were played again from power-on in PyBoy,
  which shares no code with this project's emulator. All 40 cleared the floor, with the
  same tiles, place, score and number of frames after every move.
- The seeds of the test floors were in neither training nor validation, in any size.
- The six main differences and the two against `expert` were calculated a second way,
  with a formula instead of random draws. The results were the same and the intervals
  moved by less than 2 points.

## Practical notes

The run took 31 minutes with 3 processes on a busy PC: 8 for the search and training,
the rest for 15,310 games. [Every game](learned-player.csv) is saved. To print the tables
again, or to repeat everything:

```sh
python -m rewind_tree.learn_study --read docs/results/learned-player.csv
python -m rewind_tree.learn_study --on test --out runs/learned-player.csv
```
