# Can a player learn the trap doors that take several steps of reasoning? Results

**In short:** a network learned to avoid nearly all trap doors by falling into them, but a
simple rule with the same built-in idea did slightly better and needs no network. In *Libbet
and the Magic Floor*, Libbet rolls one tile or jumps two, only to her own shade or the next
one; each move to the next shade leaves an arrow, and 90% of the possible arrows open the
door through which she must leave. A **trap door** looks like any other tile until she falls
in, which ends the game here; it is always a tile from which she could never get back. It is
**deep** if moves still lead on from it, so that it does not look like a dead end at once. A
**frame** is one picture of the game, about 1/60 second, and measures how much play a
network learned from.

The [plan](foresight-plan.md) was written before any game on the test floors. Plan and
results were published together, so the public history cannot show which came first. A network
that thinks in steps learned from the same random play as the **present network**, the
[older kind](learned-player.md) in this project, called `nearby` in the tables. Both then
played 226 new floors without rewinding.

**Changed after an independent check.** The check was made within this project, by separate
code written apart from the study; it was not a review by outside people. What it shared with
the study is said [below](#fresh-floors-by-an-independent-check). It found no leak and the
same numbers, but a missing comparison: simple rules, fitted to the same falls without a
network. They are marked "added later" below. One of them did better than the network.

![Floors cleared by amount of play, and on floors with deep trap doors](../images/foresight.svg)

## The answers

1. **Yes, the gap to the hand-written expert can nearly be closed by learning from falls.**
   The new network cleared 99.6% of its games on new floors (1,801 of 1,808), the
   present network 89.4%, the hand-written expert 100%.
2. **But that takes no network.** It takes the idea that a trap door shows in the moves that
   lead on from it, and that idea was built in by us. A simple rule with the same idea and
   nine choices fitted to the same falls cleared all 1,808 games (added later).
3. **The weak spot is mostly repaired by the network, not entirely.** On the 15 floors with
   deep trap doors, from which moves lead on but never back, it cleared 94% (113 of 120
   games), the present network 21%, the simple rule 100%. On 200 other deep floors the check
   got 90%, 21% and 99%, and the new network's share depended much on the floors it learned
   from.
4. **More to see did not help the present network.** With a view of the whole floor it got
   worse (80.4%). The new network with a single step of thinking cleared 8% on the deep
   floors, with two steps 57%, with four 89%.
5. **It needs less play.** After a quarter of the play (10,000 frames per floor) the new
   network already cleared 99.6%. Its fairest rival, the present network shown play in the
   same way, cleared 63%, and the simple rule 100%.
6. **The falls are what it learns from.** Without them the same player cleared 46%, like a
   hand-written player that knows nothing of trap doors.

## What is built in and what is learned

Looking ahead in a learned model is not new here: the player with the present network does
that too, and the same planner is used for both. New is how the model judges a press.
Every tile keeps 8 numbers, its notes. In each of 16 steps, every tile rewrites its notes
from the notes of the tiles its 8 presses lead to, all with the same small rule. It has
1,805 weights, the present network 24,389.

| Built in by us | Learned from play |
|---|---|
| The floor is a grid; a roll goes one tile, a jump two | Which presses are refused, which leave an arrow |
| Directions work alike; only differences between shades matter | When the door lets Libbet out |
| **New:** what a tile is like may depend on the tiles its presses lead to, on theirs, and so on, with the largest number counting | Which presses count for that, and what the numbers mean |
| Wanting arrows and the door, and looking 25 moves ahead | Which tiles are trap doors |

**What a sceptic should know.** We knew the true rule (a tile is a trap door if there is no way
back) when we chose this kind of network, and the new line of the table fits that rule well. The
network was not told the rule, nor where Libbet stands, nor which tiles are trap doors. But
the result shows only that a *suitable* network learns something close to the rule from falls.
It does not show that a network finds out by itself how it should think. The network with no
such help, `whole floor`, sees all that is needed and did not learn it.

The number of steps uses the true rule too. We took 16 because the longest way back on a
training floor is 12 moves, and only the true rule says what a way back is. With 4 steps the
network cleared 99.2%, so not much hangs on it.

## The same idea without a network

*Added after the results were known.* The two rules below use the same planner, the same play
and the same built-in idea. What each kind of press usually does is counted from play. A
tile is then judged by the moves that can follow from it, up to 16 of them:

- **`rule A`**: a tile is safe if one can keep walking from it. Fitted to the falls is only
  which of the 8 kinds of move count (roll or jump, by change of shade).
- **`rule B`**: every kind of move is blocked, or free, or brings a point, and a tile is safe
  if enough points can be collected from it. Fitted are these 8 choices and how many points
  are enough.

All possible rules are tried (256 and 104,976), and the one that is wrong about the fewest
training tiles is kept.

| Player | Test, 226 floors | Deep: 15 | Repeat, 276 floors | Deep: 23 |
|---|---|---|---|---|
| `rule B` | 1808/1808 | 120/120 | 1103/1104 | 91/92 |
| `steps`, the network | 1801/1808 | 113/120 | 1086/1104 | 74/92 |
| `rule A` | 1720/1808 | 32/120 | 1036/1104 | 24/92 |
| `nearby`, the present network | 1616/1808 | 25/120 | 1004/1104 | 24/92 |

After 10,000 frames both rules cleared exactly as many test floors. The fitted `rule B`
explained every fall in the training play. In 5 of the 8 cases it says: *a tile is safe if one
can go on from it and roll to the next shade at least twice.* Other rules fit equally well,
and chance decides between them.

**So once the idea is built in, the network is not needed.** `rule A`, the obvious first
guess, beats the present network too, but fails at every loop.

**This is not a fair race in one respect.** The check designed `rule B` knowing the true rule
of the trap doors and the network's weak spot, the loops. The network was designed knowing
only the first. On the test floors the rule's lead over the network could be chance (0.4
points, interval 0.0 to 1.3); on the fresh floors below it is unlikely to be.

**With very little play the network is ahead** (66% against 50% after 5,000 frames, 45%
against 0% after 2,500), but not because of trap doors: the rules fell in at most 5% of those
games. If play never showed an open door, the rules take it to be shut, while the network
sometimes guesses right.

## Fresh floors, by an independent check

The game takes 65,536 random seeds, but this project's way of starting it gives only 256.
The check made floors from other seeds, with its own random play and new networks. The
network, its learning and the planner were this project's code; the rest was its own. It
used 100 seeds to learn from for networks 1 to 4 (set A), 100 others for networks 5 to 8
(set B), and 610 test floors that no study had used. Because deep trap doors are rare, 140
more floors with one were added, 200 in all. While learning and playing, the game's hidden
flags were replaced by random ones.

| Player | Frames | Cleared, 610 floors (95% interval) | 200 deep floors |
|---|---|---|---|
| `rule B` | 40,000 | 99.9%: 4874/4880 | 98.8%: 1581/1600 (97 to 100) |
| `steps` | 40,000 | 99.0% (98 to 100): 4831/4880 | 89.9%: 1438/1600 (83 to 96) |
| `rule A` | 40,000 | 94.4% (93 to 96): 4608/4880 | 44.0%: 704/1600 (37 to 51) |
| `nearby, evenly` | 40,000 | 88.6% (86 to 91): 4325/4880 | 12.8%: 205/1600 (8 to 18) |
| `nearby` | 40,000 | 85.8% (82 to 89): 4185/4880 | 20.6%: 330/1600 (14 to 28) |
| `steps, false falls` | 40,000 | 46.8% (43 to 51): 1141/2440 | 0.2%: 2/800 |
| `rule B` | 10,000 | 99.9%: 4874/4880 | 98.8%: 1581/1600 |
| `steps` | 10,000 | 99.0% (98 to 100): 4831/4880 | 89.2%: 1428/1600 (80 to 96) |
| `nearby, evenly` | 10,000 | 72.3% (61 to 82): 3526/4880 | 8.3%: 133/1600 |
| `nearby` | 10,000 | 31.2% (16 to 48): 1525/4880 | 2.5%: 40/1600 |

- **`rule B` is a little better than the network here**, by 0.9 points (0.2 to 1.8), and by
  8.9 (3.5 to 15.4) on the deep floors.
- **How well the network does on deep floors depends on what it learned from.** The four that
  learned from set A cleared 82%, the four from set B 97.5%. There are only two such sets, so
  the intervals above are too narrow in this respect. With `rule B` it was 98% and 100%.
- In `steps, false falls` the falls were moved to other tiles, picked at random. The network
  then learned nothing of use, so what it knows does come from where Libbet fell.

## The planned comparisons

After 40,000 frames per floor unless stated. Points are the difference in floors cleared.

| `steps` against | Points (95% interval) | Corrected for 8 | Difference |
|---|---|---|---|
| `nearby`, the present network | +10.2 (+6.9 to +14.0) | +5.7 to +15.7 | yes |
| the same, on the 15 deep floors | +73.3 (+51.7 to +92.5) | +42.5 to +97.5 | yes |
| `steps, no falls` | +53.4 (+47.1 to +59.6) | +44.5 to +62.2 | yes |
| `expert` | -0.4 (-1.3 to 0.0) | -1.8 to 0.0 | practically none |
| `nearby, evenly` | +7.9 (+4.8 to +11.4) | +3.8 to +12.9 | yes |
| `whole floor` | +19.2 (+14.7 to +24.2) | +13.1 to +26.1 | yes |
| `1 step` | +5.8 (+3.0 to +8.9) | +2.1 to +10.2 | yes, but see below |
| `nearby, evenly`, after 10,000 frames | +36.9 (+22.6 to +53.0) | +18.7 to +59.5 | yes |

By the measure set in the plan ("practically none" against `expert`) the gap counts as
closed. We would not call it that: the player still loses on a certain kind of floor, as
shown below, and only 15 test floors could show it.

A stricter formula, worked out separately from the saved file, agrees with every line except
`1 step`, where its corrected interval just touches zero (0.0 to +11.5).

## All players

8 networks of each kind, 226 floors each. The last three columns are games cleared on floors
where no trap door can be entered, where every one that can be entered is a dead end, and
where one is deep.

| Player | Cleared (95% interval) | Worst and best network | None: 101 | Dead ends: 110 | Deep: 15 |
|---|---|---|---|---|---|
| **After 40,000 frames per floor** | | | | | |
| `steps`: thinks in 16 steps | 99.6% (99 to 100) | 225 to 226 | 808/808 | 880/880 | 113/120 |
| `4 steps` | 99.2% (98 to 100) | 223 to 225 | 808/808 | 879/880 | 107/120 |
| `2 steps` | 97.1% (95 to 99) | 217 to 221 | 808/808 | 880/880 | 68/120 |
| `1 step` | 93.9% (91 to 97) | 212 to 213 | 808/808 | 880/880 | 9/120 |
| `no steps` | 46.2% (40 to 53) | 103 to 107 | 808/808 | 20/880 | 8/120 |
| `steps, no falls`: never saw a fall | 46.2% (40 to 53) | 103 to 106 | 808/808 | 20/880 | 8/120 |
| `nearby`: the present network | 89.4% (86 to 93) | 198 to 206 | 807/808 | 784/880 | 25/120 |
| `nearby, evenly`: shown play as `steps` is | 91.7% (88 to 95) | 202 to 211 | 808/808 | 836/880 | 14/120 |
| `whole floor`: the same, sees every tile | 80.4% (75 to 85) | 168 to 194 | 804/808 | 637/880 | 12/120 |
| `rule A`: no network, can one keep walking? (added later) | 95.1% (92 to 98) | 215 | 808/808 | 880/880 | 32/120 |
| `rule B`: no network, are there enough points? (added later) | 100% | 226 | 808/808 | 880/880 | 120/120 |
| **Shown every press on every safe tile** | | | | | |
| `steps` | 99.5% (98 to 100) | 224 to 225 | 808/808 | 880/880 | 111/120 |
| `nearby` | 93.4% (90 to 96) | 209 to 213 | 808/808 | 864/880 | 16/120 |
| **Hand-written** | | | | | |
| `expert` | 100% | 226 | 808/808 | 880/880 | 120/120 |
| `planner`: knows nothing of trap doors | 46.4% (40 to 53) | 104 to 106 | 808/808 | 23/880 | 8/120 |

## How much play it takes

| Frames per floor | Falls seen | `steps` | `nearby, evenly` | `nearby` | `rule B` (added later) |
|---|---|---|---|---|---|
| 2,500 | 177 | 45% (16 to 75) | 1% (0 to 2) | 0% | 0% |
| 5,000 | 351 | 66% (34 to 92) | 9% (2 to 18) | 1% (0 to 2) | 50% (12 to 88) |
| 10,000 | 696 | 99.6% (99 to 100) | 63% (47 to 77) | 18% (7 to 31) | 100% |
| 20,000 | 1,403 | 94% (83 to 100) | 90% (87 to 94) | 87% (82 to 91) | 100% |
| 40,000 | 2,834 | 99.6% (99 to 100) | 92% (88 to 95) | 89% (86 to 93) | 100% |

- **Below 10,000 frames it is a matter of luck.** The eight networks cleared 225, 74, 225,
  223, 4, 225, 225 and 0 floors after 5,000 frames. Those that failed hardly ever fell. They
  wandered until their moves ran out. In so little play Libbet almost never gets out of
  the door.
- **Learning went wrong once with plenty of play.** After 20,000 frames seven networks cleared
  225 floors and one cleared 128. Its dead ends were wrong on 84 floors. This did not
  happen to any other of the 36 networks that had 10,000 frames or more, or everything.
- **The 18% at 10,000 frames is a noisy number.** The eight networks behind it cleared between
  1 and 104 of the 226 floors. `nearby, evenly` is the fairer rival there, with 63% (63 to 191
  floors): it is shown rare presses more often, as `steps` is, and that alone makes most of
  the difference to 18%.

## Where the network still fails

This was looked at after the results were known.

All seven lost games are on one floor (6x6, seed 2), which seven of the eight networks
lost. It has two trap doors joined by a jump, so one could jump back and forth between
them for ever. Such loops are what is left of the weak spot:

| Behind the trap doors that can be entered | Test: `steps` | `nearby` | Repeat: `steps` | `nearby` |
|---|---|---|---|---|
| nothing | 880/880 | 784/880 | 496/496 | 466/496 |
| only ways that end in dead ends | 32/32 | 13/32 | 24/24 | 3/24 |
| a loop, in which one could walk for ever | 81/88 | 12/88 | 50/68 | 21/68 |

Made-up floors with random shades show the same. Four networks were asked about every move
from the part of the floor where Libbet can walk about:

| Behind the tile | Moves | A fall is expected, by network |
|---|---|---|
| nothing | 16,315 | 100%, 100%, 100%, 97% |
| only ways that end in dead ends | 1,895 | 100%, 100%, 100%, 98% |
| a loop between equal shades | 7,191 | 85%, 84%, 75%, 85% |
| an endless way over new shades, but not back | 54 | 0%, 0%, 0%, 0% |
| a way back | 942,406 | 0%, 0%, 0%, 0% |

So the network did not learn "no way back" word for word. It cannot, as it is not told where
"back" is. It learned something that comes to nearly the same on the game's floors: that
a tile is a trap door if what lies behind it is a dead end, however many moves away, or,
less surely, a small loop. The fourth line does not occur on any of the 502 usable floors
that this project can make, nor on the check's 750, so nobody can say whether the network is
wrong there.

## A repeat with other floors

4 networks of each kind learned from 100 seeds that were test seeds above, and played the 276
floors of all other seeds. The kind of network had been chosen on these floors, so this is
a check of the size of the effect, not a fresh test.

| Player | Cleared (95% interval) | By network | Deep: 23 floors |
|---|---|---|---|
| `steps` | 98.4% (97 to 99.5) | 273, 271, 271, 271 | 74/92 (80%) |
| `nearby` | 90.9% (88 to 94) | 249, 256, 249, 250 | 24/92 (26%) |

The gap is 7.4 points (4.7 to 10.5), and 54 (34 to 74) on the deep floors.

## What it does not show

- **It is one game.** That trap doors follow a rule about ways through the floor is a property
  of *Libbet*. The built-in way of thinking fits it, and would be useless where falls have
  nothing to do with that.
- **The plan is still not learned.** Wanting arrows and looking ahead were written by hand.
- **No test seed is new to the project.** The test seeds were in neither training nor validation
  of this study, but earlier studies with other networks used all 256 that this project's way
  of starting the game can give. What was known from them (trap doors with several steps are
  the weak spot) is why this network was built. The check's fresh floors do not have this
  problem.
- With 15 deep test floors, and one of them lost by nearly every network, the 94% is rough. The
  90% from 200 fresh deep floors is the better number.
- **That a network is of any use here.** Where nobody has the right idea for a simple rule, a
  network might still find what a rule misses. *Libbet* is not such a case.
- Whether telling the network where Libbet stands would settle the loops was not tested
  properly. While choosing the network it made no visible difference.
- `whole floor` is one network of one size with the usual learning. A bigger one with far more
  floors might do better.

## Checks

- The plan and the learning of the networks did not change after the test began. Added later,
  and marked so: the two rules, the study of what was learned, and dated notes in the plan.
- 20 cleared games of `steps` picked at random and 20 on deep floors were played again from
  power-on in PyBoy, which shares no code with this project's emulator. All 40 were cleared,
  with the same tiles, place, score and frames after every move. In the repeat it was 40 of 40.
- **The independent check** repeated the study on fresh floors. Its games are in the repository,
  its programs are not. We played its eight networks (40,000 frames) on
  its floors again with this project's player, with other dice: 4,834 games cleared where it
  had 4,831.
- **The rules** were written twice, by the check and by us from its description. Fitted to the
  same 14 sets of play, the two versions chose the same rules and foresaw the same on every
  floor. 20 floors cleared by `rule B`, 10 of them deep, were also cleared in PyBoy.
- The player was given a floor with and without the game's hidden trap door flags, and foresaw
  the same. This is a permanent test.
- The slopes used for learning are compared with measured ones in a permanent test.

## Practical notes

The test took 38 minutes with 2 processes: 184 networks. The rules took another 8, the repeat
2, the extra study 3.
Every network is one line of [the results](foresight.csv), with one letter per
[floor](foresight-floors.csv): `W` cleared, `F` fell, `T` ran out of moves. The games of the
independent check are kept in the same way: [610 fresh floors](foresight-fresh.csv) and [200
deep ones](foresight-fresh-deep.csv), of which 60 are among the 610. There, `repeat` 0 to 3
learned from set A and 4 to 7 from set B.

```sh
python -m rewind_tree.foresight --read docs/results/foresight.csv            # the tables
python -m rewind_tree.foresight --read docs/results/foresight-fresh.csv      # the check
python -m rewind_tree.foresight --on test --out runs/foresight.csv           # everything
python -m rewind_tree.foresight --on test --only "rule A" "rule B" --out runs/rules.csv
python -m rewind_tree.foresight --on again --out runs/foresight-again.csv    # the repeat
python -m rewind_tree.foresight --why       # what is behind the trap doors, about 3 minutes
```
