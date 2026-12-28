# How the AI players learned

Some games for two on the [play page](https://sammysn-car.github.io/rewind-tree/web/play/) have
an AI for the second pad: a teammate, an opponent, or both. Nobody wrote down how it should play.
Each is a small neural network that learned one game by playing it, mostly with itself, on one
home computer. It then runs in the visitor's browser, on a few numbers from the memory of the
console, and no server is needed.

| File | What it is |
|---|---|
| `train.py` | The learning: proximal policy optimisation in PyTorch |
| `env.mjs` | Plays many rounds at once in the site's own emulators, for `train.py` |
| `games/<game>.mjs` | The rules of one game: how a round begins, what is worth how much, when it is over |
| `games/miss-input-rules.mjs` | The rules of Miss Input 2 once more, and the maps of its caves that are worked out from them |
| `games/mega-kharbal-deluxe-rules.mjs` | How the cars and the ball move in Mega KharBal Deluxe, so that its example player can try a shot first |
| `games/pickleball-rules.mjs` | The same for Pickleball: 1985 Edition: the ball, the players and their shots |
| `ranges.mjs` | How large the numbers are that an AI sees, and whether they ever change |
| `match.mjs` | Lets two of them play, to see who is better |
| `watch.mjs` | Lets two of them play as somebody who only watches sees it, and tells how long nothing went on |
| `look.mjs` | Pictures and numbers of a few beginnings, to check a new game |
| `fceumm.patch` | Leaves out the picture and the sound of the NES: training is 2.5 times as fast |
| `genesis.patch` | The same for the Mega Drive, 1.3 times as fast. The sound chip keeps its timers |

What a network sees and which buttons it has is in `web/play/partners/<game>.json`, and the
networks are beside it, one for each level. The page and the training use the same code to read
the memory (`web/play/engine/partner.js`), so a network sees in the browser just what it saw
while it learned.

## What it sees

Not the picture, but what the game itself remembers: where the players, the ball or the rockets
are, how fast they move, and which walls are near. It knows nothing that a good player could not
see on the screen or has not seen a moment before, with two exceptions: in Kitty Game it has a good
nose, and is told the way to the next kitten through the rooms of the house, and in Miss Input it
has a map of each cave with the ways to the door and to the star. It decides 15 times a second and holds its
buttons in between. It picks what seems best by chance, so it does not play the same way twice.

## How it learns

- **With itself.** In most rounds the newest version plays on both sides.
- **With others.** A teammate that only ever met itself would expect everybody to play like it.
  So in some rounds the partner is an older version, somebody who does nothing at all, or a
  player who follows simple rules. An opponent meets older versions too, so that it cannot get
  used to a single style.
- **From an example.** Where success is too rare to be found by chance, a few simple written
  rules show the way at first (`teach` in the game's file). Their weight falls to nothing, and
  the network goes on alone.
- **At school.** Where the example plays well, `--school 4` makes the first four million steps
  a school: the network plays, the example says at every moment what it would do, and the
  network learns that again and again from its notes. So it also learns how to get out of what
  only a beginner gets into. After ten minutes it did in Pickleball what the example does in 93
  of 100 moments. The practice afterwards is what makes it good, because only there a mistake
  costs what it costs in the game: a pair in Mega KharBal Deluxe went from 5 to 9 of 10 rounds,
  and in Miss Input another hour of school changed nothing, while after 45 minutes of practice
  a pair came through its caves in 110 of 110 tries.
- **From any beginning.** Rounds start on many days, levels and places, so that it also meets
  what a beginner would never reach. Measure from the real beginning all the same: in Miss Input
  a network that finished nearly all caves from somewhere in them stood still at the entrance of
  five.

The three levels are the same network at different ages: the easy one was taken early, the hard
one at the end. Where even the early one was too good, `sure` in the `.json` makes a level less
sure of its choices.

## Doing it yourself

You need Node.js 22, Python, PyTorch and preferably a graphics card. In the top folder:

```
python training/train.py air-hockey --minutes 60
node training/match.mjs air-hockey runs/partner/air-hockey/0040.bin runs/partner/air-hockey/0010.bin 100
```

Everything goes to `runs/partner/<game>/`. The second line plays 100 rounds between two ages.
`nobody` and `chance` are players too, and `0010.bin@0.5` is one that is less sure.

For the faster emulators of the NES (`fceumm`) and the Mega Drive (`genesis`), build them with the
patches and say where they are:

```
python web/play/cores/libretro/build.py fceumm genesis --quick runs/partner/cores
CORES=runs/partner/cores python training/train.py air-hockey
```

They must not change the games. `fceumm` was compared with the ordinary one over 12,000 pictures
with random buttons in each of six games, `genesis` over 24,000 in Seesaw Space Security Squad and
6,000 in Mega KharBal Deluxe: the memory of the console was the same after every one. Without the timers of its sound chip the
Mega Drive did not remember the same.

Games for WASM-4 need no other emulator. With `BLIND` in the game's file they do not draw while they
train, which made Kitty Game eight times as fast. That is only for games that never look at their
own picture: it was compared over 12,000 pictures in the same way. For them `ram` is a copy, so a
round is prepared by changing a state (see `games/kittygame.mjs`).

## Beyond the network

The `.json` also says how the page gets to a round and what it does when one is over. A place in
the memory with its value stands for each screen of the game:

| Key | What it says |
|---|---|
| `plays` | A round for two is on, so the network decides |
| `alone` | A game for one is on. The AI cannot join it, and the page says so |
| `menu` | Which button leads on from a screen, for the first (0) or the second player (1) of two AIs, or for both |
| `watch` | The buttons from switching on to the first round of two AIs, by frames |
| `title` | The game is back at its title, where two AIs begin anew at once |
| `long` | Seconds of one round after which two AIs begin anew, where neither may ever win |
| `looser` | How sure the second of two AIs is at most, where two that are equally sure hardly ever finish |
| `fetch` | A thing that lies still, such as a puck, which the AI fetches if its network only waits |

When two AIs have no round for 15 seconds and press nothing, the machine is switched on again, so
no game stands still for good. This is in `web/play/engine/company.js`. Check a new game with

```
node training/watch.mjs air-hockey 3 15 1,2,3
```

To add a game, write its `.json` and `.mjs` like those that are here, look at a few beginnings
with `node training/look.mjs <game> <folder>`, and train. Only games whose authors allow it are
used.
