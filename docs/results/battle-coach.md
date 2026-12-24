# Battle coach: the first rival battle in FireRed

Bulbasaur (level 5, Tackle and Growl) against the rival's Charmander, played in the
real game with `python -m rewind_tree.coach`. Each fight starts from the same saved
position, just before the opponent picks its first move, with a new random seed.

## Which plan is best?

A search over all 16 plans with up to three opening moves left three finalists, which
were then judged on 400 new fights each.

| Plan | Won | Win rate (95% range) | Average HP left when won |
|---|---|---|---|
| Growl x2, then Tackle | 340/400 | 85% (81% to 88%) | 6.5 |
| Tackle every turn | 325/400 | 81% (77% to 85%) | 4.9 |
| Growl x3, then Tackle | 285/400 | 71% (67% to 75%) | 4.7 |

The first two were too close to call, so they played 1,500 more fights each. That
number was fixed beforehand.

| Plan | Won | Win rate (95% range) | Average HP left when won |
|---|---|---|---|
| Growl x2, then Tackle | 1251/1500 | 83% (81% to 85%) | 6.5 |
| Tackle every turn | 1222/1500 | 81% (79% to 83%) | 4.7 |

The gap is 1.9 points, with a 95% range from -0.8 to +4.7. **The two plans win about
equally often**; any real difference is small. Growling twice leaves about 1.8 more HP
after a win.

## A lost fight, turn by turn

One fight lost with Tackle every turn. Chances come from 100 new fights per move and
turn, and assume Tackle every turn afterwards.

| Turn | Our HP | Their HP | Chance with Tackle | Chance with Growl |
|---|---|---|---|---|
| 1 | 20 | 18 | 85% (77% to 91%) | 80% (71% to 87%) |
| 2 | 12 | 14 | 17% (11% to 26%) | 14% (9% to 22%) |
| 3 | 8 | 10 | 10% (6% to 17%) | 12% (7% to 20%) |
| 4 | 4 | 5 | 13% (8% to 21%) | 11% (6% to 19%) |

No turn shows a mistake. The fight was lost to one hit that took 8 HP on turn 1, about
twice the usual damage. This fight was picked because it was a loss.

## Can the numbers be trusted?

- **Against luck from normal play.** Fights whose luck came only from waiting different
  numbers of frames won 446/523 (85.3%) with Tackle every turn, against 441/527 (83.7%)
  with new seeds. This rules out a gap of more than about 6 points, not a smaller one.
- **The opponent's choice stays unknown.** The game picks the opponent's move just
  before it asks for yours. Fights start before that point, so the opponent chooses
  again each time.
- **A quirk of this battle.** Our moves cannot miss until we land a Growl. After that
  they miss about 5% of the time.

## Limits

- This page is about one Pokémon on our side in FireRed (US) revision 0. For several, see
  [team battles](team-battles.md). No items.
- A plan is a fixed list of moves. It does not react to HP or to what the opponent does.
- The results are for this Bulbasaur's stats. Another one could differ.
