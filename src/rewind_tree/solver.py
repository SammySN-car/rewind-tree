"""Work out the best move for every position of a one-on-one battle.

    python -m rewind_tree.solver SESSION STEP

1. Practice: play the real battle many times with random moves and note what every
   move did: damage, misses, stat changes, and which move the opponent chose.
2. Solve: from those notes, compute the chance of winning from every position and the
   move that makes it largest.
3. Test: play the result in new real battles, against the best simple plans.

The notes assume that a move's damage depends on the stat stages and on whether its
user is below a third of its HP, and that nothing hurts at the end of a turn. The
test in the real game shows whether that was good enough: the predicted win rates are
printed beside the real ones. Battles where either side has a second Pokemon, a
status condition or equal speed are refused.
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from . import coach as coaching
from .battle import Turn
from .coach import Coach, Plan
from .play import ROOT, read_state

Stages = tuple[int, ...]
State = tuple[int, int, Stages, Stages]  # our HP, theirs, our stages, theirs
Spread = list[
    tuple[float, int, Stages, Stages]
]  # chance, damage, changes: user, target
ZERO: Stages = (0,) * 7
SPEED = 2
ENOUGH = 30  # samples before a finer description of the position is trusted
WON, LOST = "won", "lost"


@dataclass(frozen=True)
class Note:
    """One turn: before, our move, after."""

    before: Turn
    slot: int
    after: Turn


def speed(mon_speed: int, stage: int) -> float:
    return mon_speed * (2 + max(stage, 0)) / (2 - min(stage, 0))


def add(stages: Stages, change: Stages) -> Stages:
    if change == ZERO:
        return stages
    return tuple(max(-6, min(6, a + b)) for a, b in zip(stages, change, strict=True))


def damage_chances(samples: list[tuple[int, int]]) -> dict[int, float]:
    """Chance of each amount of damage, from (damage, HP the target had).

    A knockout only shows that the damage was at least the HP that was left. Leaving
    knockouts out would make strong hits look rare, so they count as "at least"
    (the Kaplan-Meier estimate).
    """
    chances, left = {}, 1.0
    for amount in sorted({hit for hit, hp in samples if hit < hp}):
        at_risk = sum(hp > amount and hit >= amount for hit, hp in samples)
        exact = sum(hit == amount and hp > amount for hit, hp in samples)
        chances[amount] = left * exact / at_risk
        left *= 1 - exact / at_risk
    if left > 1e-12:
        most = max(hp for hit, hp in samples if hit >= hp)
        chances[most] = chances.get(most, 0.0) + left
    return chances


@dataclass
class Moves:
    """What one side's moves were seen to do."""

    damage: dict = field(default_factory=lambda: defaultdict(list))
    changes: dict = field(default_factory=lambda: defaultdict(Counter))
    _spreads: dict = field(default_factory=dict)

    def see(self, slot, setting, hit, hp, changes) -> None:
        self.damage[slot, setting].append((hit, hp))
        if changes is not None:
            self.changes[slot, hit > 0][changes] += 1

    def usual(self, slot: int, hit: bool) -> tuple[Stages, Stages]:
        seen = self.changes[slot, hit]
        return seen.most_common(1)[0][0] if seen else (ZERO, ZERO)

    def spread(self, slot: int, setting: tuple) -> Spread:
        """Every result of a move, with its chance."""
        key = slot, setting
        if key not in self._spreads:
            seen = [other for move, other in self.damage if move == slot]
            if not seen:
                raise ValueError(f"move {slot} was never seen")
            nearest = min(
                seen,
                key=lambda other: (
                    sum(abs(a - b) for a, b in zip(other, setting, strict=True))
                    + 30 * (len(self.damage[slot, other]) < ENOUGH),
                    -len(self.damage[slot, other]),
                ),
            )
            out: Spread = []
            for hit, chance in damage_chances(self.damage[slot, nearest]).items():
                changes = self.changes[slot, hit > 0] or Counter({(ZERO, ZERO): 1})
                total = changes.total()
                out += [
                    (chance * count / total, hit, *change)
                    for change, count in changes.items()
                ]
            self._spreads[key] = out
        return self._spreads[key]


def setting(
    user: Stages, target: Stages, hp: int, max_hp: int, untouched: bool
) -> tuple[int, ...]:
    """What a move's damage and accuracy may depend on: the user's attacking stages and
    accuracy, the target's defending stages and evasion, and Overgrow and its kind.

    The last two are there for the first rival battle of FireRed, where nothing is a
    critical hit until the target has been hurt, and our moves cannot miss until we have
    lowered a stat. The weights keep "nearest" from crossing these lines lightly.
    """
    pinch = 100 * (hp * 3 <= max_hp)
    lowered = 50 * any(stage < 0 for stage in target)
    stages = user[0], user[3], user[5], target[1], target[4], target[6]
    return *stages, pinch, lowered, 50 * untouched


class Model:
    def __init__(self, start: Turn, notes: list[Note]) -> None:
        check(start)
        self.start = start
        self.mine, self.theirs = Moves(), Moves()
        self.choices: dict = defaultdict(Counter)
        self.slots = range(len(start.me.moves))
        # The game clears the stages when a battle ends, so what the last turn's moves
        # changed is unknown. Learn from the other turns first, then assume the usual.
        for note in sorted(notes, key=lambda note: note.after.result is not None):
            self._learn(note)
        self._cache: dict = {}

    def first(self, mine: Stages, theirs: Stages) -> bool:
        a = speed(self.start.me.speed, mine[SPEED])
        b = speed(self.start.foe.speed, theirs[SPEED])
        if a == b:
            raise ValueError("both sides have the same speed, which is not supported")
        return a > b

    def _band(self, state: State) -> tuple:
        """The finest description of the position, for the opponent's choice."""
        me, foe, mine, theirs = state
        thirds = lambda hp, top: -(-3 * hp // top)  # noqa: E731
        hp = thirds(me, self.start.me.max_hp), thirds(foe, self.start.foe.max_hp)
        return hp, mine, theirs

    def _learn(self, note: Note) -> None:
        a, b = note.before, note.after
        used = [
            i for i, (x, y) in enumerate(zip(a.foe.pp, b.foe.pp, strict=True)) if x > y
        ]
        # A level up after the last blow adds HP and must not look like healing.
        gained = max(0, b.me.max_hp - a.me.max_hp)
        taken, dealt = a.me.hp - (b.me.hp - gained), a.foe.hp - b.foe.hp
        mine = tuple(y - x for x, y in zip(a.me.stages, b.me.stages, strict=True))
        theirs = tuple(y - x for x, y in zip(a.foe.stages, b.foe.stages, strict=True))
        # We raise our own stats and lower theirs; they do the opposite.
        up = lambda change: tuple(max(0, x) for x in change)  # noqa: E731
        down = lambda change: tuple(min(0, x) for x in change)  # noqa: E731
        ours, their = (up(mine), down(theirs)), (up(theirs), down(mine))
        state = a.me.hp, a.foe.hp, a.me.stages, a.foe.stages
        # A stage at its limit cannot move, which would look like a missed effect.
        limit = any(abs(x) == 6 for x in a.me.stages + a.foe.stages)
        hidden = bool(b.result) or limit
        first = self.first(a.me.stages, a.foe.stages)
        me_stages, foe_stages = a.me.stages, a.foe.stages
        me_hp, foe_hp = a.me.hp, a.foe.hp
        for we in (first, not first):
            if we:
                where = setting(
                    me_stages, foe_stages, me_hp, a.me.max_hp, foe_hp == a.foe.max_hp
                )
                if hidden:
                    ours = self.mine.usual(note.slot, dealt > 0)
                self.mine.see(note.slot, where, dealt, foe_hp, None if hidden else ours)
                me_stages, foe_stages = (
                    add(me_stages, ours[0]),
                    add(foe_stages, ours[1]),
                )
                foe_hp -= dealt
            elif used:
                where = setting(
                    foe_stages, me_stages, foe_hp, a.foe.max_hp, me_hp == a.me.max_hp
                )
                if hidden:
                    their = self.theirs.usual(used[0], taken > 0)
                self.theirs.see(used[0], where, taken, me_hp, None if hidden else their)
                foe_stages, me_stages = (
                    add(foe_stages, their[0]),
                    add(me_stages, their[1]),
                )
                me_hp -= taken
            if me_hp <= 0 or foe_hp <= 0:
                break
        if used:
            hp, *stages = self._band(state)
            for key in ((hp, *stages), tuple(stages), stages[1], "any"):
                self.choices[key][used[0]] += 1

    def replies(self, state: State) -> dict[int, float]:
        """How often the opponent picks each move here."""
        hp, mine, theirs = self._band(state)
        for key in ((hp, mine, theirs), (mine, theirs), theirs, "any"):
            seen = self.choices.get(key)
            if seen and (seen.total() >= ENOUGH or key == "any"):
                return {slot: count / seen.total() for slot, count in seen.items()}
        raise ValueError("the opponent was never seen to move")

    def results(self, state: State, slot: int) -> dict[State | str, float]:
        """Chance of every position that can follow from using a move here."""
        key = state, slot
        if key in self._cache:
            return self._cache[key]
        out: dict = defaultdict(float)
        first = self.first(state[2], state[3])
        for reply, chance in self.replies(state).items():
            middle: dict = defaultdict(float)
            for after, p in self._half(state, slot if first else reply, first):
                if isinstance(after, str):
                    out[after] += chance * p
                else:
                    middle[after] += chance * p
            for between, p in middle.items():
                for after, q in self._half(
                    between, reply if first else slot, not first
                ):
                    out[after] += p * q
        self._cache[key] = dict(out)
        return self._cache[key]

    def _half(self, state: State, slot: int, we: bool):
        me, foe, mine, theirs = state
        tops = self.start.me.max_hp, self.start.foe.max_hp
        if we:
            where = setting(mine, theirs, me, tops[0], foe == tops[1])
            for p, hit, up, down in self.mine.spread(slot, where):
                alive = foe > hit
                after = me, foe - hit, add(mine, up), add(theirs, down)
                yield (after if alive else WON), p
        else:
            where = setting(theirs, mine, foe, tops[1], me == tops[0])
            for p, hit, up, down in self.theirs.spread(slot, where):
                alive = me > hit
                after = me - hit, foe, add(mine, down), add(theirs, up)
                yield (after if alive else LOST), p

    def solve(self, sweeps: int = 200) -> Solution:
        root = state_of(self.start)
        states, queue = {root}, [root]
        while queue:
            here = queue.pop()
            for slot in self.slots:
                for after in self.results(here, slot):
                    if not isinstance(after, str) and after not in states:
                        states.add(after)
                        queue.append(after)
        value: dict = dict.fromkeys(states, 0.0) | {WON: 1.0, LOST: 0.0}
        order = sorted(states, key=lambda state: state[0] + state[1])
        for _ in range(sweeps):
            change = 0.0
            for state in order:
                best = max(self._worth(state, slot, value) for slot in self.slots)
                change = max(change, abs(best - value[state]))
                value[state] = best
            if change < 1e-9:
                break
        table = {
            state: tuple(self._worth(state, slot, value) for slot in self.slots)
            for state in order
        }
        return Solution(table)

    def _worth(self, state: State, slot: int, value: dict) -> float:
        return sum(p * value[after] for after, p in self.results(state, slot).items())

    def predict(self, plan: Plan, turns: int = coaching.TURN_LIMIT) -> float:
        """The chance that a fixed plan wins, according to the notes."""
        here, won = {state_of(self.start): 1.0}, 0.0
        for number in range(turns):
            slot = plan[min(number, len(plan) - 1)]
            following: dict = defaultdict(float)
            for state, chance in here.items():
                for after, p in self.results(state, slot).items():
                    if after == WON:
                        won += chance * p
                    elif after != LOST:
                        following[after] += chance * p
            here = following
        return won


@dataclass(frozen=True)
class Solution:
    """The chance of winning with each move, for every position. Usable as a policy."""

    table: dict[State, tuple[float, ...]]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = [[list(state), list(odds)] for state, odds in self.table.items()]
        path.write_text(json.dumps(rows, separators=(",", ":")), encoding="utf-8")

    @classmethod
    def read(cls, path: Path) -> Solution:
        rows = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            {(a, b, tuple(c), tuple(d)): tuple(odds) for (a, b, c, d), odds in rows}
        )

    def __str__(self) -> str:
        return "The solver's move each turn"

    def odds(self, turn: Turn) -> tuple[float, ...]:
        state = state_of(turn)
        if state not in self.table:  # damage never seen in practice: use a neighbour
            me, foe, mine, theirs = state
            state = min(
                self.table,
                key=lambda s: (
                    s[2:] != (mine, theirs),
                    abs(s[0] - me) + abs(s[1] - foe),
                    s,
                ),
            )
        return self.table[state]

    def choose(self, turn: Turn, number: int) -> int:
        odds = self.odds(turn)
        usable = [slot for slot, pp in enumerate(turn.me.pp) if pp] or [0]
        return max(usable, key=lambda slot: odds[slot])


def state_of(turn: Turn) -> State:
    return turn.me.hp, turn.foe.hp, turn.me.stages, turn.foe.stages


def check(turn: Turn) -> None:
    if turn.foe_left > turn.foe.hp:
        raise ValueError("the opponent has another Pokemon, which is not supported")
    if turn.me.status or turn.foe.status:
        raise ValueError("status conditions are not supported")


def _practise(job: tuple[bytes, int, Solution | None]) -> list[Note]:
    """One fight with random moves. Each fight has its own favourites, so that long
    runs of one move are seen as well as mixtures. With a guide, two moves in three
    follow it, to learn more about the positions that good play reaches."""
    state, seed, guide = job
    battle, dice = coaching._battle, random.Random(seed)
    battle.machine.load(state)
    battle.reseed(dice.getrandbits(32))
    turn, notes = battle.advance(), []
    weights = [dice.random() ** 2 + 0.02 for _ in turn.me.moves]
    for _ in range(coaching.TURN_LIMIT):
        usable = [slot for slot, pp in enumerate(turn.me.pp) if pp]
        if turn.result or not usable:
            break
        slot = dice.choices(usable, [weights[slot] for slot in usable])[0]
        if guide and dice.random() < 2 / 3:
            slot = guide.choose(turn, 0)
        after = battle.use(slot)
        notes.append(Note(turn, slot, after))
        turn = after
    return notes


def practise(
    coach: Coach, state: bytes, fights: int, guide: Solution | None = None
) -> list[Note]:
    jobs = [(state, next(coach.seeds), guide) for _ in range(fights)]
    return [n for notes in coach.pool.map(_practise, jobs, chunksize=4) for n in notes]


def learn(
    coach: Coach, state: bytes, start: Turn, fights: int, rounds: int = 3
) -> tuple[Model, Solution]:
    """Practise in rounds: the first at random, the others around the best play known
    so far."""
    notes: list[Note] = []
    solution = None
    for number in range(rounds):
        notes += practise(coach, state, fights // rounds, solution)
        model = Model(start, notes)
        solution = model.solve()
        best = max(solution.odds(start))
        print(
            f"Practice round {number + 1}: {len(notes):,} turns seen, "
            f"{len(solution.table):,} positions solved, best chance {best:.0%}.",
            flush=True,
        )
    return model, solution


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rewind_tree.solver",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("session")
    parser.add_argument("step", type=int)
    parser.add_argument("--practice", type=int, default=600, help="practice fights")
    parser.add_argument("--fights", type=int, default=400, help="test fights per plan")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--solution", type=Path, help="save the solution, for `coach review`"
    )
    parser.add_argument("--out", type=Path, help="also write the results as JSON")
    args = parser.parse_args(argv)
    folder = ROOT / "runs" / "play" / args.session
    try:
        with (folder / "log.jsonl").open(encoding="utf-8") as log:
            rom = Path(json.loads(log.readline())["rom"])
        saved_step = read_state(folder, args.step)
        with Coach(rom, args.workers, args.seed) as coach:
            state, start = coach.start(saved_step)
            check(start)
            known = [coach.battle.move_name(move) for move in start.me.moves]
            print(f"Our HP {start.me.hp}, theirs {start.foe.hp}. {', '.join(known)}")
            model, solution = learn(coach, state, start, args.practice)
            opening = 3 if len(known) < 3 else 2
            if args.solution:
                solution.write(args.solution)
            plans = coaching.distinct_plans(len(known), opening)
            guess = {plan: model.predict(plan) for plan in plans}
            singles = max(((slot,) for slot in range(len(known))), key=guess.get)
            rivals = list(dict.fromkeys([max(plans, key=guess.get), singles]))
            finals = coach.play(state, [solution, *rivals], args.fights)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    expected = [max(solution.odds(start)), *(guess[plan] for plan in rivals)]
    print("\n| Plan | Predicted | Won | Win rate (95% range) | Unfinished |")
    print("|---|---|---|---|---|")
    rows = []
    for odds, chance in zip(finals, expected, strict=True):
        low, high = odds.interval
        name = coaching.describe(odds.plan, known)
        print(
            f"| {name} | {chance:.0%} | {odds.wins}/{odds.fights} "
            f"| {odds.rate:.0%} ({low:.0%} to {high:.0%}) | {odds.unfinished} |"
        )
        rows.append(
            {
                "plan": name,
                "predicted": chance,
                "wins": odds.wins,
                "fights": odds.fights,
                "unfinished": odds.unfinished,
            }
        )
    print(f"\n{coaching.verdict(finals, known)}")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
