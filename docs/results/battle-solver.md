# Battle solver: predicted and real win rates

`python -m rewind_tree.solver` practises a battle in the real game, learns what every
move does, and computes the best move for every position. It then plays new battles to
check its own prediction.

## Emerald: Mudkip with 7 HP left against May's Treecko

Mudkip is level 7 with 7 of 25 HP, and knows Tackle, Growl and Mud-Slap. Treecko is
level 5 with 19 HP. After about 900 practice fights, each plan played 400 new ones.

| Plan | Predicted | Won | Win rate (95% range) |
|---|---|---|---|
| The solver's move each turn | 46% | 183/400 | 46% (41% to 51%) |
| Mud-Slap, then Tackle | 44% | 175/400 | 44% (39% to 49%) |
| Tackle every turn | 28% | 83/400 | 21% (17% to 25%) |

An earlier run with other seeds gave 176/400 (44%) for the solver and 88/400 (22%) for
Tackle. **The solver about doubles the chance of winning.** Most of that comes from one
idea, which also works as a fixed plan: open with Mud-Slap, so that Treecko misses more.
The solver has no lead over that plan that these fights can show.

A third solution, from new practice, was then played 6,600 times: 3,010 wins, 46% (44%
to 47%). It had predicted 51%, so the solver can be too hopeful by several points. In
1,200 fights of its own, "Mud-Slap, then Tackle" won 532 (44%).

**An oddity.** Those extra fights were played because two batches came out high: 117 of
200 (58%) and 212 of 400 (53%). Chance alone would rarely do that, so it looked like a
fault. None was found:

- Playing both batches again gave the same totals, and playing the first in a shuffled
  order changed none of its 200 results.
- The 1,200 fights with the next seeds won 45%.
- Twelve other batches of 200 won between 84 and 98 each, no more spread than chance
  allows, and neighbouring fights were unrelated.

Both batches are included in the total above. Treat a single percentage from a few
hundred fights with some care, even with its error range.

## FireRed: the first rival battle

| Plan | Predicted | Won | Win rate (95% range) |
|---|---|---|---|
| The solver's move each turn | 85% | 328/400 | 82% (78% to 85%) |
| Growl x2, then Tackle | 84% | 333/400 | 83% (79% to 87%) |
| Tackle every turn | 84% | 318/400 | 80% (75% to 83%) |

The solver does not beat the simple plans here, and its own model says why: about 85% is
the most that any choice of moves can reach.

The first version was wrong about this battle. It predicted 73% for Tackle, which really
won 84%. The game has special rules here: our moves cannot miss until we have landed a
Growl, and in 184 turns no critical hit fell on a rival at full health. The solver
averaged over those cases. It now tells them apart. The table above was made afterwards
with new fights.

It also shows why a third Growl does not help. The rival's usual hit falls from 4 to 3 to
2 HP, and then stays at 2.

## Platinum: Barry's Piplup

These are fixed plans played by the coach, not the solver. Chimchar and Piplup are both
level 5. DS fights are slow, so there are fewer of them.

| Plan | Won | Win rate (95% range) |
|---|---|---|
| Scratch every turn | 49/159 | 31% (24% to 38%) |
| Leer, then Scratch | 90/90 | 100% (96% to 100%) |
| Leer x2, then Scratch | 66/66 | 100% (94% to 100%) |

These are all the fights played, from four runs. For Scratch the runs gave 25/66, 4/9,
2/24 and 18/60. The third looked like a fault, but playing its exact fights again gave the
same result and new ones did not, so it was an unlucky batch. It is a reminder that 24
fights are too few to trust a single percentage.

In the first run, one Leer won with 10.9 HP left on average, and two with 6.4. One Leer
raises a usual Scratch from about 2 to 4 or 5 HP. In the
[playtest](pokemon-playtest.md) an agent lost this battle with Scratch, rewound, and won
by opening with Leer. That was the right repair and not only better luck.

## Limits

- This page is about one Pokémon on each side; for more, see
  [team battles](team-battles.md). None of the battles above had a status condition, an item
  or anything that hurts at the end of a turn, such as Leech Seed.
- The solver misreads healing, status conditions, Leech Seed, recoil, Struggle, moves of more
  than one turn, moves out of turn (such as Quick Attack) and moves that lower their own
  user's stats (such as Close Combat). Flinching and abilities that lower a stat are not
  looked for.
- It warns about these before it solves anything, and again at the end if the count has
  changed. The usual moves are known by number. Others, and Leech Seed in a DS game, show only
  when a turn gives them away, so **no warning does not prove that all is well**.
- If one of our moves and one of theirs change the same stat, their effects can be mixed up.
  Where both can also be seen apart and change it by the same amount, as with Leer against a
  foe with Harden and Tackle, this is sorted out. With different amounts, as with Screech
  against Harden, the promise was up to 15 points too high in made-up duels. Against a foe
  that does nothing but Harden, Leer would look useless.
- Refused with a message: a battle that starts with a status condition, healing on our
  side such as Recover or a berry, a Pokémon of ours without any PP, two Pokémon of equal speed, an opponent
  whose moves change, as after Transform, and a solution file that already exists.
- Several faults in reading the practice notes were corrected after these fights. The same
  notes from both games (6,116 turns) give exactly the same tables and predictions as
  before, so nothing above changes.
- The best chance is the best according to the solver's notes. With too little practice it
  is too hopeful: after 90 practice fights it promised 54% against May and won 5 of 24.
- The coach plays FireRed, Emerald, Platinum and SoulSilver (US versions) and Black (US
  and Europe), with some limits of their own. The solver
  has been tested only in FireRed and Emerald.
