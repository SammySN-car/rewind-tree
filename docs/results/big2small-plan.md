# Big2Small: study plan

Written on 23 December 2026, after the pilot below and before any run on the nine
puzzles of the study. Results are in [big2small.md](big2small.md).

## Question

In *Libbet* a mistake is announced at once, and taking back one move was enough. Which
way of rewinding works when a mistake is not announced?

## Puzzles

Chosen by a rule from the count of every reachable position, not from any run:

- **Silent dead ends:** every puzzle that has any: 26, 31, 35, 38 and 39.
- **Only visible dead ends** (the mouse is caught in a trap): the two smallest, 29 and 32.
- **No dead ends:** the two smallest with all three animals and more than 10,000
  positions, 8 and 34.

Puzzle 36 is left out: it has more than 3,000,000 positions and could not be counted.

## The player

The same for every rule. It makes a random choice among the moves it has tried least
often from the present position, and it remembers this across rewinds. It cannot see
what a move will do.

This differs from the *Libbet* study, where moves were purely random. See the pilot.

## When an attempt ends

Nothing announces a silent dead end, so a rule can use only two signals:

1. **The mouse is caught.** The game shows this. Every rule except `none` reacts.
2. **Patience runs out:** a fixed number of moves since the last rewind.

`undo` has no patience. Taking back one move after a long attempt would change almost
nothing.

| Rule | Where it goes | Patience |
|---|---|---|
| `none` | control: never rewinds | - |
| `undo` | one move back, only when the mouse is caught | - |
| `restart` | the start | 1,000 |
| `backtrack` | a random earlier moment of the current route | 1,000 |
| `archive` | a saved position, favouring rarely visited ones | 3 |
| `archive-progress` | the same, doubling the weight for each animal on its food | 3 |
| `oracle` | told about dead ends: one move back on entering any | - |
| `oracle-archive` | `archive`, told about dead ends, so it never saves one | 3 |

The two archive rules use the weights of the *Libbet* study. The oracles know what no
player could. Each is an upper bound only for its own kind: `oracle` for `undo`, and
`oracle-archive` for `archive`.

## Budget, seeds and measures

- **Budget:** 20 moves for each reachable position of the puzzle. A rewind costs nothing.
- **Seeds:** 0 to 39 for puzzles of up to 250,000 positions, 0 to 19 for up to 1,000,000,
  0 to 9 above that.
- **Main measure:** the share of runs that solve the puzzle within the budget, with a 95%
  Wilson interval.
- **Second measure:** the mean share of the budget used, counting an unsolved run as all
  of it, with a 95% bootstrap interval.
- **Also reported:** moves made when already lost, whether a run was ever lost, and how
  close it came.

## Comparisons decided in advance

1. `undo` against the archive rules, on the five puzzles with silent dead ends.
2. `archive` against `oracle-archive`, and `undo` against `oracle`: what silence costs.
3. The same rules on the other four puzzles: is any advantage really about dead ends?

On puzzle 38 (see the change below) the patient rules are also run with patience 3, 10, 100 and 1,000,
and all rules with a purely random player, to see whether the answer depends on these
choices.

## Model and game

Runs are played in a Python model of the rules, because one run can take 28 million
moves. Every solving run gives a loop-free route made of moves that run really made. Each
such route is played in the real game without rewinding, and the whole position is
compared after every move.

## What the pilot changed

The pilot used puzzles 4, 7, 30 and 33, which are not in the study.

- With purely random moves, only the archive rules ever solved puzzle 4 or 7 from the
  start, and only with patience 3 or 10. Patience 3 to 100 was tried with a budget of 20
  moves for each position, and 1,000 to 100,000 with a budget of 10. Sliding animals collect in the same corners: ten moves for each position
  reached only 18% of puzzle 4. A study like that would have shown no difference between
  most rules, for a reason that has nothing to do with dead ends.
- So the player was changed to the "least tried" one above, for all rules.
- Patience of 1, 3, 10 and 100 was tried for `archive`, 3 and 10 for `archive-progress`,
  and 100 and 1,000 for `restart`, on puzzles 4 and 7. Three was the best value that both
  archive rules were tried with. `restart` and `backtrack` solved nothing at any value.
  Their 1,000 was chosen because it saw more positions.
- Starting the runs a few moves before the solution was tried and dropped, because it
  favours whichever rule stays near the start.
- The budget was raised from 10 to 20 moves for each position.

## Changed after the study began

The extra settings were planned for puzzle 26 as well as 38. They were dropped for 26
because the computer was slower than expected and they would have added hours. At that
point only puzzles 34, 8 and 32 had finished, and nothing had been seen from any puzzle
with silent dead ends.

**A mistake, found after all nine puzzles had been run.** The rule above was "every puzzle
that has any" silent dead ends, but puzzles 23 and 27 were missed. The first count was
printed with three decimals, and their share is so small that it showed as 0.000. They
were then run with exactly the same settings and are included in the results. The list
above is left as it was written.

**The model was replaced after all runs were finished,** by one that gives the same
results. See [the results](big2small.md#is-the-model-the-same-as-the-game).
