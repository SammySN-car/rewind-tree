# When does rewinding help a player that learns? Results

The [plan](when-rewinding-helps-plan.md) was written before any game on the test floors.
Plan and results were published together, so the public history cannot show which came
first. A [small network](learned-player.md) learned to play *Libbet* from experience that
was collected in different ways, and then played 233 new floors without rewinding.

![Share of new floors cleared after each way of learning](../images/when-rewinding-helps.svg)

## The answers

1. **Taking back mistakes helped a learner somewhat after random play. How much depended
   on the amount of play.** After 160,000 frames of random play on each of 24 floors of one size,
   it was worth 2 to 7 points against starting the floor again (settled for 6x4 and 6x6,
   not for 4x4 and 8x6). On 8x6 floors with 40,000 frames it was 17 points (6 to 27),
   though that comparison was not planned. With 40,000 frames on about 200 floors of all
   sizes there was no clear difference.
2. **A price on getting back never measurably hurt here.** The expectation was that it
   would. When every return cost as much as playing up from the first floor of the game,
   the learner made only half to three quarters of the presses and saw a sixth to two
   fifths of the falls. It still learned as much as with free restarts. With little play
   the priced player even did better than free restarts, by 3.5 and 13.2 points. That
   comparison was not planned.
3. **Practising made far better use of little play, mostly because of one rule.** A player
   that gathers its experience with what it has learned so far cleared 89% of the floors
   after 10,000 frames per floor, against 39% after random play. But what the random
   players lacked was mostly how to leave: they collected the arrows, the door opened, and
   they did not walk out. Told only that "up" leaves through an open door, networks trained
   on the same random play cleared 85% to 90% as well. With four times the frames random
   play caught up; amounts between were not tried. Whoever practises gains nothing clear
   from rewinding.
4. **Practice does not reach the expert's 100%.** It stays near 89%, and does not repair
   the weak spot, trap doors that take two or more steps of reasoning. Better experience
   added 4 points (`everything`, 92%). The rest is a limit of this learner and these
   training floors.

## What was compared

| Name | After a fall |
|---|---|
| `undo` | takes back one move, free |
| `restart` | starts the floor again, free |
| `first floor` | starts the floor again and pays for the way up from the first floor of the game: 1,700, 3,600, 6,600 or 10,900 frames, depending on the size |

The price is charged for every return to the entrance, also after clearing a floor. The
first climb is free. All got the same number of frames on the same training floors. A roll
takes 33 frames, a jump 69. The prices were measured in the game, but *Libbet* itself does
not send you back to the first floor.

## The planned comparisons

Points are the difference in floors cleared. "Yes" means that zero is outside the interval
after correction for all 18 comparisons.

| Comparison | Points (95% interval) | Corrected | Difference |
|---|---|---|---|
| **Random play on one size, 160,000 frames per floor** | | | |
| 4x4: `undo` against `restart` | +2.3 (-4.9 to +9.9) | -7.9 to +14.4 | not settled |
| 6x4: `undo` against `restart` | +5.4 (+2.7 to +8.4) | +1.5 to +10.2 | yes |
| 6x6: `undo` against `restart` | +6.9 (+3.5 to +10.8) | +1.9 to +13.2 | yes |
| 8x6: `undo` against `restart` | +4.1 (-1.0 to +8.7) | -4.6 to +10.9 | not settled |
| 4x4: `undo` against `first floor` | +1.7 (-6.3 to +9.2) | -10.6 to +13.4 | not settled |
| 6x4: `undo` against `first floor` | +4.2 (+1.5 to +7.6) | +0.1 to +9.8 | yes, but see below |
| 6x6: `undo` against `first floor` | +7.8 (+5.1 to +10.6) | +3.5 to +12.4 | yes |
| 8x6: `undo` against `first floor` | +3.8 (-1.8 to +9.0) | -5.2 to +11.7 | not settled |
| `undo` against `restart`: larger gap on 8x6 than on 4x4 | +1.8 (-7.3 to +10.4) | -12.2 to +14.3 | not settled |
| `undo` against `first floor`: the same | +2.1 (-9.4 to +13.6) | -15.5 to +19.8 | not settled |
| **All sizes, 10,000 frames per floor** | | | |
| Random play: `undo` against `restart` | +11.7 (+2.6 to +20.9) | -2.3 to +25.2 | not settled |
| Random play: `undo` against `first floor` | -1.5 (-8.4 to +5.1) | -12.1 to +8.4 | not settled |
| Practice against random play, both `undo` | +49.4 (+34.3 to +64.0) | +26.6 to +70.6 | yes |
| Practice: `undo` against `restart` | +1.2 (-0.6 to +3.5) | -1.5 to +5.2 | not settled |
| Practice: `undo` against `first floor` | +2.1 (-0.2 to +4.8) | -1.4 to +6.3 | not settled |
| **All sizes, 40,000 frames per floor** | | | |
| Practice against random play, both `undo` | +0.1 (-2.6 to +2.8) | -4.4 to +4.5 | practically none |
| Practice: `undo` against `restart` | +0.6 (-1.5 to +2.9) | -2.8 to +4.4 | practically none |
| Practice: `undo` against `first floor` | -1.4 (-4.2 to +1.2) | -6.0 to +2.9 | not settled |

With only 8 networks these intervals are a little too narrow. A stricter formula, worked
out separately, agrees with every "yes" except 6x4 `undo` against `first floor` (-1.2 to
+9.7).

## All kinds of player

| Learned from | After a fall | Frames per floor | Networks | Cleared (95% interval) |
|---|---|---|---|---|
| Random play, 4x4 only | `undo` / `restart` / `first floor` | 160,000 | 8 each | 51% / 49% / 50% |
| Random play, 6x4 only | the same | 160,000 | 8 each | 67% / 62% / 63% |
| Random play, 6x6 only | the same | 160,000 | 8 each | 73% / 66% / 65% |
| Random play, 8x6 only | the same | 160,000 | 8 each | 65% / 60% / 61% |
| Random play, all sizes | `undo` | 10,000 | 20 | 39% (31 to 48) |
| | `restart` | 10,000 | 20 | 28% (19 to 37) |
| | `first floor` | 10,000 | 20 | 41% (32 to 50) |
| | `undo` | 40,000 | 8 | 88% (84 to 92) |
| | `restart` | 40,000 | 8 | 90% (86 to 93) |
| | `first floor` | 40,000 | 8 | 90% (87 to 94) |
| Practice, all sizes | `undo` | 10,000 | 8 | 89% (85 to 92) |
| | `restart` | 10,000 | 8 | 88% (84 to 91) |
| | `first floor` | 10,000 | 8 | 87% (83 to 91) |
| | `undo` | 40,000 | 8 | 88% (84 to 92) |
| | `restart` | 40,000 | 8 | 88% (84 to 91) |
| | `first floor` | 40,000 | 8 | 90% (86 to 93) |
| `everything`: every press on every safe tile | - | - | 5 | 92% (89 to 95) |
| `planner`: knows the rules, not the trap doors | - | - | - | 46% (40 to 52) |
| `expert`: works out the trap doors too | - | - | - | 100% |

`everything` is the same network, shown each different press once. That is not an upper
limit: on the weak spot below, random play did better.

The command at the end prints the rest: learning on one size with 40,000 frames, the other
ways of getting back, and how much each player saw.

### The weak spot

| Test floors | Practice, `undo`, 40,000 | Random, `undo`, 40,000 | `everything` |
|---|---|---|---|
| 103 where no trap door can be entered | 824/824 | 813/824 | 515/515 |
| 114 where every one that can be entered is a dead end | 802/912 | 795/912 | 548/570 |
| 16 with one from which moves lead on, but never back | 18/128 | 34/128 | 13/80 |

If anything, practice was worse than random play on the last line (12.5 points, 95%
interval from 28.9 worse to no difference). Even seeing every press on the training floors
does not teach them. The likelier reason is that there are too few examples: only 15 of
the 201 training floors have such a trap door. The [independent
check](#an-independent-repeat) below trained larger networks on every press. They cleared
all 14 deep floors they had learned from, but 2 of 16 new ones. Networks that see the
whole floor instead of 7x7 tiles cleared 1 of 16.

"Independent" means that the check was made within this project, by separate code written
apart from the study. It was not a review by outside people, and the section on it says what
it shared with the study.

> **Added on 24 December 2026:** too few examples does not explain it. In a
> [newer study](foresight.md) two kinds of network learned from the same play. The kind used
> here cleared 21% of its games on 15 deep floors, and a kind built to follow the moves that
> lead on from a tile cleared 94%. So another kind of network could learn it from the
> examples there were.

## Why?

This part was looked at after the results were known. The plan named the players `walk` and
`undo, as few presses` and the price of 30,000, but none of the comparisons here is among
its 18.

### The price of getting back

`first floor` minus `restart`, in points. Above zero, the player that had to pay did better:

| Learned from random play | Points (95% interval) |
|---|---|
| One size, 160,000 frames, average of the four sizes | +0.3 (-2.1 to +2.8) |
| One size, 40,000 frames, average of the four sizes | +3.5 (+1.2 to +5.8) |
| All sizes, 40,000 frames | +0.5 (-1.6 to +2.6) |
| All sizes, 10,000 frames | +13.2 (+6.9 to +19.6) |

The priced player sees a part of what the free one sees, never more. That less play taught
more fits the explanation below: the few ways out are a larger share of what it learns
from. It has not been tested by itself.

The price was also not felt everywhere. With 10,000 frames, about half of the 201 training
floors never sent the player back. On about 56 more, the first return already cost
more than what was left, so play ended there. Only about 40 paid and went on. (Counted
for three of the networks.) On 8x6, an invented price of 30,000 frames cleared 61%, much the
same as a free restart.

**Paying to walk back to the mistake was not worth it.** With `walk`, the player returns to
the place before the fall as `undo` does, but walks there. It was 5.0 points worse than
`undo` (2.7 to 7.3) and no better than `restart`.

**More experience or better experience?** `undo, as few presses` stops after as many presses
as `first floor` could make. Averaged over the four sizes it was 2.5 points worse than
`undo` (0.7 to 4.2) and 1.9 better than `first floor` (0.2 to 3.5). So both seem to play
a part.

### Little random play: the player does not learn to leave

**The scarce thing is leaving through the open door.** To open it, 90% of the arrows on a
floor are needed. In 10,000 frames on each of 201 floors, random play left about 10 times
with `undo` and 7 times with `restart`, but fell 785 and 462 times. In the first network's
play the door opened 30 and 15 times, and the player left 10 and 6 times.

What this teaches is enough to collect arrows, but not to walk out. Most failed attempts
ran out of moves, and nearly always with the door open: 2,219 of 2,245 times in the
independent check.

In an extra test on validation floors, 8 networks of each kind learned from the same
random play, with one thing changed:

| Changed | `undo` | `restart` |
|---|---|---|
| nothing | 196/544 (36%) | 105/544 (19%) |
| told that "up" leaves through an open door | 471/544 (87%) | 462/544 (85%) |
| learned four times as long from the same play | 386/544 (71%) | 334/544 (61%) |
| ways out repeated, up to 1% of all presses | 315/544 (58%) | 296/544 (54%) |
| falls repeated, up to 5% of all presses | 175/544 (32%) | 80/544 (15%) |

One rule closes nearly the whole gap, both to practice and between `undo` and `restart`.
Four networks of the main study, trained again and told the same, went from 376 to 824 of
932 test games with `undo` and from 98 to 825 with `restart`. Longer training on the same play
closes much of the gap as well.

So practice's lead with little play is mostly one rule that random play shows too rarely
for this much training. Practice finds it because it tries presses it has not tried yet: it
left about 270 times in the same frames. The lead of `undo` after little random play is
mostly the same: it had seen a few more ways out.

**What this suggests for other games.** Rewinding is worth something to a learner if it
shows rare but necessary things more often. Other ways of showing them can do the same or
better. This is an explanation that fits *Libbet*. It was not tested elsewhere.

## What it does not show

- **The trend with size was not settled,** and "not settled" is not "no difference".
- **Many training floors were harmless.** There, nothing ever sent the player back, so even
  the highest price left it plenty of play. In a game with a single long level, an
  expensive return could do more harm.
- *Libbet* announces every mistake at once, and all floors follow the same simple rules.
- The search still wins by far where the task is to *find* a solution rather than to learn
  rules, as in [Big2Small](big2small.md) and the [rewind study](rewind-study.md).
- **92% is not a limit for learning in general.** `everything` is not even an upper limit
  for this network: on the 16 deep floors it cleared 13 of 80 attempts, against 34 of 128
  after random play. A player that thinks through the way back was not tried.
  *Added on 24 December 2026:* it has been tried since, and cleared
  [nearly all new floors](foresight.md). A simple rule with the same built-in idea did too.
- One way of practising was tested, chosen from a few on validation floors.
- Learned rules were not carried over to *Big2Small*. The plan says why.

## Checks

- **The model of the rules** that replaced the emulator for playing agrees with it on
  place, tiles, score, door and frames after every press, in random and in skilled play.
  This is a permanent test.
- 40 floors cleared by learned players, picked at random, were played again from power-on
  in PyBoy, which shares no code with this project's emulator. All 40 were cleared.
- The test seeds were in neither training nor validation of this study. Earlier studies,
  with other networks, had used all 256 seeds that this project's way of starting the
  game can give. The game itself takes 65,536.
- All 18 comparisons were calculated a second way from the saved file. The averages are
  the same.
- Nothing was changed in the plan's comparisons, players or numbers of networks after the
  test began. In the plan itself, only the wording of the part about *Big2Small* and some
  line breaks were changed while the run was going, before any result was looked at.

## An independent repeat

A second check, made separately, repeated the main results with its own program for
collecting experience, its own split and random numbers, and the real emulator for the test
games. Only the networks told how to leave were tested in the model of the rules. It used
this project's learner and way of practising. 104 networks played 231 test floors. It
is not fully independent of the study above: 54 of its 116 test seeds are test seeds here
too.

| Learned from | After a fall | Cleared | Difference in points (95% interval) |
|---|---|---|---|
| Random play, 6x6, 160,000 frames | `undo` | 1661/2310 (72%) | |
| | `restart` | 1335/2310 (58%) | `undo` better by 14.1 (8.3 to 20.9) |
| | `first floor` | 1478/2310 (64%) | `undo` better by 7.9 (5.0 to 11.0) |
| Practice, all sizes, 10,000 frames | `undo` | 2072/2310 (90%) | |
| Random play, all sizes, 10,000 frames | `undo` | 936/3696 (25%) | practice better by 62 (50 to 75) |
| | `restart` | 615/3696 (17%) | |
| | `first floor` | 979/3696 (26%) | better than `restart` by 9.8 (2.2 to 18.5) |
| The same networks, told how to leave | `undo` | 3320/3696 (90%) | practice worse by 0.2 (-1.6 to +1.9) |
| | `restart` | 3320/3696 (90%) | |
| Practice, all sizes, 40,000 frames | `undo` | 1647/1848 (89%) | |
| Random play, all sizes, 40,000 frames | `undo` | 1656/1848 (90%) | practice worse by 0.5 (-2.3 to +3.4) |

Differences are between networks with the same number, so they need not be the difference
of the shares. On 6x6 the gap between `undo` and `restart` was twice as large as in the main
study (6.9). So take the size of such gaps as rough.

The check also compared the model of the rules with the emulator over 763,200 presses and
found no difference, and it found the frames of every kind of player counted alike. It
also corrected three explanations in a draft of this page: that the price makes no
difference, that the network is the limit, and that the open door is rarely seen.

## Practical notes

The run took 49 minutes with 3 processes: 401 networks. Every network is one line of
[the results](when-rewinding-helps.csv), with one letter per
[floor](when-rewinding-helps-floors.csv): `W` cleared, `F` fell, `T` ran out of moves.
The columns `presses`, `falls` and `wins` count the play a network learned from, not its
test games.

```sh
python -m rewind_tree.relearn --read docs/results/when-rewinding-helps.csv  # the tables
python -m rewind_tree.relearn --on test --out runs/relearn.csv              # everything
python -m rewind_tree.relearn --why                  # the extra test, about 15 minutes
```
