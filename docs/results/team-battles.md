# Battles with several Pokémon

The coach and the solver can now play a battle in which our side has several Pokémon, in
FireRed and Emerald. They choose moves, switch, choose who comes in after a faint, and
answer "Will you change Pokémon?" when a trainer sends out the next one. All fights below
were played in the real games, from saved battles that were reached by playing.

```
python -m rewind_tree.coach plans mygame 98
python -m rewind_tree.solver mygame 98 --solution runs/mygame.npy
python -m rewind_tree.coach review mygame 98 "Tackle Wingull WaterGun Mudkip" \
    --solution runs/mygame.npy --page runs/fight.html
```

A plan for a team has a few opening answers, and then one usual move for each Pokémon.
In a review, write one word for each question the game asked: a move, the name of the
Pokémon that came in, or `Stay`.

## Emerald: a Lass with two Pokémon

Mudkip (level 12, 19 of 36 HP) and Wingull (level 4, 3 of 18 HP) against Lotad and
Shroomish (level 6, 20 and 23 HP).

The coach compared 20 plans in 708 fights. Its three finalists played 60 new fights each:

| Plan | Won | Win rate (95% range) |
|---|---|---|
| Tackle, then Water Gun with both | 43/60 | 72% (59% to 81%) |
| Mud-Slap, then Water Gun with both | 37/60 | 62% (49% to 73%) |
| Growl, then Water Gun with Mudkip and Growl with Wingull | 26/60 | 43% (32% to 56%) |

The first two were too close to call. The solver then practised for 450 fights, and three
players fought 200 new fights each. These numbers were fixed beforehand.

| Plan | Predicted | Won | Win rate (95% range) |
|---|---|---|---|
| The solver's choice each turn | 93% | 181/200 | 90% (86% to 94%) |
| Tackle, then Water Gun with both | 71% | 151/200 | 76% (69% to 81%) |
| Tackle with Mudkip, Water Gun with Wingull | 65% | 116/200 | 58% (51% to 65%) |

**The solver won clearly more often than the best simple plan**, by 15 points (95%
range 6 to 24, allowing for three comparisons).

An independent check then repeated the first two rows with the same solution, new seeds and 400
fights each: 356 and 297 wins. Together that is 537 of 600 for the solver, 89.5% (86.8% to
91.7%), against a promise of 93%, and 448 of 600 (75%) for the simple plan. So the lead is
real, and the promise a few points too high. This check was made within this project, apart
from the first test; it was not a review by outside people.

**What this does not show.** The solver and the coach learn the opponent's whole team, how
often it picks each move and how hard it hits, all from replays of this very battle. Someone
who meets this trainer for the first time knows none of that.

## FireRed: a Camper with two Pokémon

Bulbasaur (level 10, 10 of 31 HP) and Pidgey (level 3, 15 HP) against Geodude and
Sandshrew (levels 10 and 11, 28 and 32 HP).

This one is easy, because Vine Whip is strong against both. The coach's finalists won 59,
58 and 56 of 60.

The solver practised for 300 fights, and each player then fought 150 new ones.

| Plan | Predicted | Won | Win rate (95% range) |
|---|---|---|---|
| The solver's choice each turn | 100% | 143/150 | 95% (91% to 98%) |
| Vine Whip with Bulbasaur, Tackle with Pidgey | 99% | 148/150 | 99% (95% to 100%) |

**Here the solver is worse than the simple plan, and too sure of itself.** The independent
check won 293 of 300 with the solver and 298 of 300 with Vine Whip. Together that is 436
against 446 of 450: repeating Vine Whip is better by 2.2 points (0.4 to 4.3).

The solver promised 100%. In the seven fights it lost in that check it switched to Pidgey
each time, and in five of them Bulbasaur later lost its last 12 HP in a single turn, while
the solver still promised 99% to 100%. That fits strong hits that are too rare to have come
up often enough in practice.

## Why the promise is too high

**Emerald: mostly status conditions.** The 400 check fights were played again turn by
turn. In 48 of them one of ours was poisoned, paralysed or put to sleep, each time in a turn
in which it hit Shroomish with Tackle. The solver won 29 of those 48 (60%), and 327 of the
other 352 (93%), which is what it had promised. The solver does not know that this can happen.

**FireRed: probably rare strong hits.** No status condition came up. In five of the seven
losses Bulbasaur lost its last 12 HP to one Scratch that usually does 4 to 6. Seven losses
are too few to be sure.

**A better model was tried and left out.** It treated a status condition and Leech Seed as part
of the position, learned which moves heal their user, and shared what is known about strong hits
between moves. It also practised a little more, from positions where a status condition
begins. Both versions practised three times in each battle and then played the same 200
new fights after each practice. Seeds and sizes were fixed beforehand. The run stopped after
two of the three practices, when the computer ran low on memory, and was finished later with
the planned seeds.

| Battle | Version | Promised | Won | Won less than promised, in points (95% range) |
|---|---|---|---|---|
| Emerald | as published | 93.4% | 525/600 (87.5%) | 5.9 (3.3 to 8.6) |
| Emerald | with the change | 93.1% | 536/600 (89.3%) | 3.8 (1.4 to 6.3) |
| FireRed | as published | 99.4% | 579/600 (96.5%) | 2.9 (1.5 to 4.4) |
| FireRed | with the change | 99.8% | 577/600 (96.2%) | 3.7 (2.2 to 5.3) |

The change won 1.8 points more in Emerald (95% range -1.5 to 5.3) and 0.3 less in FireRed (-2.5
to 1.8), so it may have done nothing. Its promise was closer in one battle and further off in
the other: 0.7 points closer on average (-1.4 to 2.7). The rule written down beforehand asked for a
smaller gap and a win rate that is not clearly lower, which this just meets. It is still left
out: the difference can be chance, and it adds much code. The ranges cover luck in the test fights, not all luck in practice.

These fights confirm the cause only in part. The published version won 71 of 100 fights
with a status condition and 454 of 500 without (91%). The changed one learned to avoid
status conditions (9 of 600 fights) and was still too hopeful by about as much. So **expect the
solver to win 3 to 6 points less often than it says in battles like these.**

## A lost fight, answer by answer

The Lass's battle again, with a switch on the second question. It was picked because it was
a loss: the fourth of four tries, after three wins. Chances come from 60 new fights per
answer, and assume the solver's choices afterwards.

| | Mudkip's HP | Wingull's HP | Their HP | Chosen | Best other answer |
|---|---|---|---|---|---|
| 1 | 19 | 3 | 43 | Tackle 83% | Switch to Wingull 88% |
| 2 | 17 | 3 | 32 | Switch to Wingull 92% | Water Gun or Mud-Slap 90% |
| 3 | 17 | 0 | 32 | Send out Mudkip 82% | none |
| 4 | 17 | 0 | 32 | Tackle 83% | Growl 83% |
| 5 | 17 | 0 | 23 | Tackle 88% | Mud-Slap 87% |
| 6 | 12 | 0 | 18 | Water Gun 95% | Tackle 87% |
| 7 | 10 | 0 | 11 | Water Gun 93% | Tackle 92% |

With 60 fights each range is about 10 to 25 points wide, so none of the chosen answers can be
called a mistake. The fight was at about 93% when it was lost, so this was bad luck. The
review page shows switches beside the moves.

## Can the numbers be trusted?

- **Old results did not change.** The same 400 seeds in five battles with one Pokémon gave
  the same 400 fights before and after this work: same result, length and HP.
- **The opponent's move stays unknown.** After a move, a switch, a faint and an
  answer to the offer, every new seed (24 or 16 per position, and 8 for the send and
  offer questions) led back to the same question, and the opponent still chose between its moves. So no trial knows its choice.
- **DS battles did not change.** Twelve seeded fights each in Black and Platinum were the
  same before and after. Five recorded Black battles with two Pokémon were refused.
- **The solver's arithmetic.** In a made-up two-against-two game with known rules, its
  predicted win rate and the true one agree to within 5 points. This also covers
  a level-up in mid-battle, equal speed and one Pokémon against two.
- **Mistakes found on the way.** The first version of the team solver promised far too much
  in the made-up game (58% where 43% was true), because it trusted moves seen only once.
  It also counted a free switch after the other Pokémon had fainted. And it stopped in the
  FireRed battle, where a level-up made Pidgey exactly as fast as Sandshrew. The first two
  were fixed before both solver tables were made, and the third before the FireRed one.
- **Practice is still a source of error.** With the notes of only 150 practice fights in
  Emerald, the prediction for one fixed plan moved between 57% and 71%. With 300, four
  plans were predicted to win about 143 of 212 fights that were already known, and had
  won 123.

## When does switching help?

Less often than one might think. Against a trainer's last Pokémon a voluntary switch gives
away a free hit, while letting the first Pokémon faint brings the second in for nothing.
Switching pays when a Pokémon is needed later in the battle, or at the free offer before
the next opponent comes in.

## Limits

- **Solver: at most two of ours that can still fight.** Any number of opponents may come one
  after another. A position holds the HP of both of ours and of the opponent that is out, so
  a third would multiply about 8 million positions by its HP. Over 150,000 combinations of
  HP are refused; two Pokémon with about 50 HP each are near that limit. The coach has no
  such limit.
- The solver does not understand healing or status conditions, such as Absorb, Leech Seed
  or poison, nor recoil, moves out of turn and a few others. It says in how many turns such
  things came up, as far as it can tell: in one Emerald practice of 5,006 turns, 402 had
  healing or a draining move that hit, and 40 a status condition. The limits of the
  [battle solver](battle-solver.md#limits) apply here too.
- Stat changes are capped when there would be too many combinations, or more than 20 million
  positions, and it says so. That keeps the solver below 2 GB of memory. The Emerald
  battle has 8 million: solving it took 215 MB on top of what the program itself needs, and
  its 79 MB solution is shared by all workers.
- A solution belongs to one battle at one saved step. It is refused in any other.
- After a level-up the solver knows the new HP and speed, but not that the attacks became
  stronger.
- No double battles, no items and no running away. After a faint in a wild battle the next
  Pokémon always comes in. A new fifth move is always refused.
- The team plans that the coach compares are simple: a few openings, then one usual move for
  each Pokémon. They always decline the free offer, unless an opening answer falls on it.
- FireRed and Emerald only, US versions. DS battles still need exactly one Pokémon.
