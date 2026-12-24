# Rewind study on *Libbet*: results

The [plan](rewind-study-plan.md) was written before the first run and has not been
changed. Plan and results were published together, so the public history cannot show which
came first. A random player had to clear floors without falling. Eight rules differed only
in what happens after a fall. Each played the same 242 layouts, none of them used
before.

![Playing time each rule needed compared with taking back one move](../images/rewind-study.svg)

## The answers

1. **Taking back one move beats starting again.** It cleared 212 of 242 layouts against
   131, and there was no layout that only starting again cleared.
2. **It also beats both archives, which the first study could not show.** The archive
   that favours high scores cleared nearly as many layouts (204) but took clearly
   longer. The plain archive did very badly (29).
3. **How far you rewind matters little here.** Taking back 2 moves was practically the
   same as taking back 1. Taking back 4 or 8 moves cost a little more time.

## All sizes together

"Budget used" is the main measure: the average share of the allowed frames a run spent.
A run that did not clear the floor spent all of it.

| After a fall | 4x4 cleared | 6x4 cleared | 6x6 cleared | All cleared | Budget used |
|---|---|---|---|---|---|
| `restart`: start the floor again | 42/52 | 45/90 | 44/100 | 131/242 | 64% |
| `undo`: take back 1 move | 51/52 | 79/90 | 82/100 | 212/242 | 43% |
| `undo-2`: take back 2 moves | 51/52 | 80/90 | 79/100 | 210/242 | 44% |
| `undo-4`: take back 4 moves | 51/52 | 79/90 | 78/100 | 208/242 | 45% |
| `undo-8`: take back 8 moves | 51/52 | 80/90 | 77/100 | 208/242 | 46% |
| `archive`: go to a rarely tried saved state | 20/52 | 9/90 | 0/100 | 29/242 | 96% |
| `archive-progress`: the same, favouring high scores | 48/52 | 77/90 | 79/100 | 204/242 | 53% |
| `none`: control, falls allowed as in the real game | 51/52 | 83/90 | 91/100 | 225/242 | 36% |

The nine planned comparisons, each on the same 242 layouts. Below zero means the first
rule needed less. "Difference" is the planned wording: it is "yes" only if the gap in
budget used survives the correction for making nine comparisons.

| Comparison | Budget used, points (95% interval) | Difference | Cleared, points (95% interval) |
|---|---|---|---|
| `undo` against `restart` | -20.3 (-24.1 to -16.7) | yes | +33.5 (+27.2 to +39.2) |
| `undo` against `archive` | -52.1 (-55.7 to -48.4) | yes | +75.6 (+69.4 to +80.6) |
| `undo` against `archive-progress` | -9.3 (-12.1 to -6.5) | yes | +3.3 (-1.1 to +7.7) |
| `undo` against `none` | +7.3 (+5.3 to +9.6) | yes | -5.4 (-8.6 to -2.1) |
| `archive-progress` against `restart` | -11.0 (-15.1 to -7.0) | yes | +30.2 (+23.7 to +36.1) |
| `archive-progress` against `archive` | -42.8 (-46.3 to -39.3) | yes | +72.3 (+66.0 to +77.5) |
| `undo` against `undo-2` | -0.6 (-2.0 to +0.6) | no, practically the same | +0.8 (-1.7 to +3.4) |
| `undo` against `undo-4` | -2.0 (-3.6 to -0.3) | yes, but small | +1.7 (-1.4 to +4.6) |
| `undo` against `undo-8` | -2.8 (-4.5 to -1.2) | yes, but small | +1.7 (-1.8 to +5.0) |

The 27 comparisons for single sizes point the same way. Of the two archive comparisons
that matter most, `undo` against `archive-progress` is clear on 6x4 and 6x6 but not
settled on 4x4 (-6.6, from -12.2 to -1.5). Among the distances, only `undo` against
`undo-8` on 6x4 is clear by itself. `rewind-tree compare` prints all of them.

## What changed from the first study

| First study, 10 layouts per size | This study |
|---|---|
| `undo` beat `restart` | Confirmed, now with a narrow interval |
| `undo` and `archive-progress` were a tie | **Overturned for time:** `undo` needs less. For floors cleared it is still open: the interval runs from 1.1 points worse to 7.7 better |
| `archive` did badly | Confirmed |
| Only one distance was tried | 2 moves back does as well as 1; 4 and 8 cost slightly more |

## Why, as far as the data goes

These points were looked at after the results were known, so they are explanations to
test, not findings of the plan.

- **One 6x6 layout, seed 115, cannot be cleared without falling:** a trap door lies in
  front of the exit. This was noticed later. No rule cleared it, so it changes no ranking.
  `rewind-tree study` still chooses it, so that the plan's commands repeat this study.
- **On 127 of the 242 layouts `undo` never fell**, so `none`, `restart` and every `undo`
  played them identically. On the other 115, `undo` cleared 93 and `restart` 12.
  Taking back 8 moves cost about 6 points of the budget there.
- **A short undo loses little, because little is at stake.** Every safe tile can be
  reached again, so the move before a fall is never a dead end, and there is nothing to
  gain by going back further.
- **Much of the archives' trouble was interrupting good runs.** They also jump after
  every 100 moves without a fall; the undo rules never do. In an extra run without those
  jumps, on the 142 layouts of 4x4 and 6x4, `archive` cleared 95 instead of 29.
  `archive-progress` cleared 125, as before. `undo` still did better: it
  cleared 130, and needed 3.5 points less of the budget than this
  `archive-progress` (95% interval 1.0 to 6.1). This run was not in the plan and has no
  correction: [CSV](rewind-study-followup.csv).

## What it does not show

- It says nothing about games where a mistake hurts only much later. There, going back
  one move cannot help. *Big2Small* was used for that question: there taking back one
  move solved nothing, and going to saved positions did
  ([results](big2small.md)).
- The player is random and does not learn. A rule that suits it may not suit a better
  player.
- `none` plays an easier game, since a fall costs it no score. It shows what falling
  safely is worth, not a better way to rewind.
- Each rule played each layout once, with one series of random moves.
- The archives were used with one group of settings. Better ones may exist.
- "All sizes together" is an average for this mix of layouts, with more large floors
  than small ones.

## Checks

- All 1,427 winning routes were replayed from power-on without rewinding, and ended with
  identical memory.
- 60 winning runs, picked at random, were repeated and gave the same run. Their routes
  were then played in PyBoy, which shares no code with this project's emulator. All 60
  cleared the floor, with the same tile, score and number of frames after every move.
- The intervals were calculated a second way (the usual formula for the average of paired
  differences) and moved by 0.2 points at most.

## Practical notes

The study was planned for 20 to 30 minutes and took 38, on a PC that was busy with other
work: 121 million frames in 1,936 runs with 4 processes. Every run is in
[4x4](rewind-study-4x4.csv), [6x4](rewind-study-6x4.csv) and
[6x6](rewind-study-6x6.csv). The plan lists the commands; change `--out` to a file in
`runs/`, or they overwrite these files. Without the Rust emulator they give the same
results, only more slowly.
