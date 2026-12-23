# Battle coach: Pokémon Black

The coach can now play battles in Pokémon Black (US and Europe) on the real game, as it
does in Platinum and SoulSilver. This is the first game of the fifth generation. Its
battle engine is new, so all places in memory had to be found again. That was done by
watching the game's memory and reading its machine code while it ran.

## When the opponent chooses

At the start of each turn, a few frames before the game asks you. Two random number
generators matter:

- The battle's own one decides damage, critical hits and accuracy.
- A second one, a Mersenne Twister shared by the whole game, decides the opponent's move.

A trial therefore starts from a position saved before the opponent chose, and gives both
generators a new seed. Checks in the real game:

| Check | Result |
|---|---|
| New seeds before the opponent chose, turn 2 against Cheren | Tackle and Tail Whip both appear |
| New seeds at the question, after it chose | Always the same move; damage still varies |
| Sleep Powder, 75% accurate, 60 new seeds | Hit 42 times: 70% (57% to 80%) |
| 20 whole fights, each played twice with the same seed | 20 of 20 the same at every turn |

The Sleep Powder test gave our Pokémon that move by editing memory. It only checks the
accuracy roll and says nothing about a real battle.

Cheren's Oshawott always opened with Tackle, whatever the seed. From the second turn on
it chose either move.

## Is a new seed fair?

Each kind of fight was played 240 times: our Tepig against Cheren's Oshawott, both at
level 5, Tackle every turn. The number was fixed beforehand and every fight is counted.

- **New seeds:** from the saved position, as the coach does it.
- **Natural luck:** nothing was written to the generators. The fight was started 0, 3,
  6, ... frames later, and up to 59 frames were waited before every move. All 240 fights
  had a different battle seed from the game itself.

| | New seeds | Natural luck | Difference (95% range) |
|---|---|---|---|
| Won | 240/240 | 240/240 | none |
| Average HP left, of 22 | 11.6 | 11.8 | -0.2 (-0.9 to 0.5) |
| Oshawott used Tackle, from turn 2 | 201/429 (47%) | 192/439 (44%) | 3 points (-4 to 10) |
| Its Tackle took 9 HP or more | 35/441 (8%) | 33/432 (8%) | 0 points (-3 to 4) |
| Our Tackle took 9 HP or more, last turns left out | 34/669 (5%) | 25/679 (4%) | 1 point (-1 to 4) |

There is no sign of a bias. **The win rate itself proves little here**, because Tackle
always wins this battle. The HP left says more: it ran from 1 to 17, and the two spreads
match (permutation test, p = 0.47). A bias of less than about one HP could still hide.

Long fights were checked separately, with 24 of each kind and Tail Whip every turn. The
opponent used Tackle in 33 of 54 turns with new seeds and 33 of 57 with natural luck
while Tepig had more than half its HP, and in 31 of 169 and 27 of 139 below that. So the
opponent really attacks less when Tepig is weak. The fights lasted 10.3 and 9.2 turns on
average.

## What the coach says about Cheren's battle

One run of `python -m rewind_tree.coach plans`, with at most one opening move:

| Plan | Round one | Final | Win rate in the final (95% range) | Average HP left |
|---|---|---|---|---|
| Tackle every turn | 12/12 | 60/60 | 100% (94% to 100%) | 11.6 |
| Tail Whip, then Tackle | 12/12 | 59/60 | 98% (91% to 100%) | 10.8 |
| Tackle, then Tail Whip | 0/12 | 0/60 | 0% (0% to 6%) | - |
| Tail Whip every turn | 0/12 | not in it | - | - |

Too close to call between the first two. This battle is easy, so there is no better plan
to find; it shows that the coach works, not that it helps. Three of the Tail Whip fights
were counted as unfinished. One like them was played again: Tail Whip had run out of PP
while Oshawott kept using Tail Whip too. `review`, with its page, also ran without
trouble, but with only two fights per move.

## Other battles

Two seeded fights each, with the first move every turn, to see that nothing gets stuck.
All were won, which says nothing about the odds.

| Battle | Tepig's level | Opponent |
|---|---|---|
| Bianca | 5 | Snivy, level 5 |
| N | 7 | Purrloin, level 7 |
| Wild | 8 | Patrat, level 4 |
| Trainer | 9 | Patrat, level 7 |
| Trainer | 9 | Lillipup, level 7 |
| Trainer with two Pokémon | 10 | Lillipup, level 6, and one more |

In all but the first, a second Pokémon was in our party. The coach refuses those; they
were played with a small script.

Endings were checked with edited teams: won, lost, draw, a caught Pokémon, running away
(also when the opponent flees), a second opponent, a new move at level up with three and
with four moves known, no PP left, and Struggle.

## Platinum and SoulSilver

They must behave as before. Twelve seeded fights in each were played with the old and the
new code. Every turn, every result and all 4 MB of the game's memory at the end were the
same.

## Limits

- Only this version of Black. White, Black 2 and White 2 are refused.
- One Pokémon on our side. Double, triple and rotation battles are refused.
- The opponent may have several Pokémon, but only teams of two were tried.
- If either side gets away, the result is "ran". It does not say who left.
- Freezing was not tested. Paralysis, poison, sleep and burns are read correctly.
- Only early battles were played, up to level 10. Abilities, items and weather of later
  battles are untested.
- A fight took about 5 seconds, with two running at once on a busy PC.
- The solver has not been tried in this game.
