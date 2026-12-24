"""Work out the best move for every position of a battle.

    python -m rewind_tree.solver SESSION STEP

1. Practice: play the real battle many times with random moves and note what every
   move did: damage, misses, stat changes, and which move the opponent chose.
2. Solve: from those notes, compute the chance of winning from every position and the
   move that makes it largest.
3. Test: play the result in new real battles, against the best simple plans.

The notes assume that a move's damage depends on the stat stages and on whether its
user is below a third of its HP. The test in the real game shows whether that was good
enough: the predicted win rates are printed beside the real ones. Not understood are
healing, a status condition or Leech Seed that begins during practice, recoil, moves
out of turn and moves that weaken their own user. How often practice met them is
printed, as far as it can be told. Refused are battles that start with a status
condition, or between two Pokemon of equal speed, or with a healing move of ours.

Up to two of ours that can still fight are supported, against any number of opponents
that come out one after another (`TeamModel`). A third would multiply the positions by
its HP again. Switching is then one of the choices, and a position also says who is out
and how much HP everybody has.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import random
import shutil
import sys
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from . import ROOT, new_file, whole, worker_count
from . import coach as coaching
from .battle import STAY, SWITCH, Mon, Turn
from .coach import Coach, Names, Plan, TeamPlan
from .play import read_state

Stages = tuple[int, ...]
State = tuple[int, int, Stages, Stages]  # our HP, theirs, our stages, theirs
Spread = list[
    tuple[float, int, Stages, Stages]
]  # chance, damage, changes: user, target
ZERO: Stages = (0,) * 7
SPEED = 2
ENOUGH = 30  # samples before a finer description of the position is trusted
WON, LOST = "won", "lost"
HEALING = "healing on our side, by a move or a held item, is not supported"
NO_PP = "one of ours has no PP left, which is not supported"
SAME_SPEED = "two that meet have the same speed, which is not supported"
# Moves that the solver misreads, by their numbers. What they do cannot always be told
# apart from plain damage, so practice alone would not give them away.
# Absorb, Mega Drain, Dream Eater, Leech Life, Giga Drain, Drain Punch and Horn Leech
# heal their user by half of the damage.
DRAINS = {71, 72, 138, 141, 202, 409, 532}
# Recover, Soft-Boiled, Milk Drink, Rest, Morning Sun, Synthesis, Moonlight, Swallow,
# Wish, Ingrain, Slack Off, Roost, Aqua Ring and Heal Order
HEALS = {105, 135, 156, 208, 234, 235, 236, 256, 273, 275, 303, 355, 392, 456}
# Take Down, Double-Edge, Submission, Struggle, Volt Tackle, Flare Blitz, Brave Bird,
# Wood Hammer, Head Smash, Wild Charge and Head Charge
RECOILS = {36, 38, 66, 165, 344, 394, 413, 452, 457, 528, 543}
# First: Quick Attack, Protect, Mach Punch, Detect, Endure, Extreme Speed, Fake Out,
# Sucker Punch, Vacuum Wave, Bullet Punch, Ice Shard, Shadow Sneak and Aqua Jet.
# Last: Counter, Vital Throw, Mirror Coat, Focus Punch, Revenge and Avalanche.
OUT_OF_TURN = {98, 182, 183, 197, 203, 245, 252, 389, 410, 418, 420, 425, 453}
OUT_OF_TURN |= {68, 233, 243, 264, 279, 419}
# Curse, Superpower, Overheat, Psycho Boost, Hammer Arm, Close Combat, Draco Meteor,
# Leaf Storm, Shell Smash and V-create lower a stat of their own user.
SELF_LOWERS = {174, 276, 315, 354, 359, 370, 434, 437, 504, 557}


@dataclass(frozen=True)
class Note:
    """One turn: before, our move, after."""

    before: Turn
    slot: int | None  # None: ours came in and the opponent had its move
    after: Turn


def speed(mon_speed: int, stage: int) -> float:
    return mon_speed * (2 + max(stage, 0)) / (2 - min(stage, 0))


def add(stages: Stages, change: Stages) -> Stages:
    if change == ZERO:
        return stages
    return tuple(max(-6, min(6, a + b)) for a, b in zip(stages, change, strict=True))


def not_understood(notes: list[Note]) -> str:
    """A warning about turns that the solver reads wrongly, if there were any: healing,
    lasting trouble, recoil, moves out of turn and moves that weaken their user. Known
    moves are counted by number, others only where the turn itself gives them away.

    Damage often hides the healing by a draining move, so such a move counts whenever
    it hits, unless its user stayed at full HP."""
    healed = ill = lost = early = weaker = 0
    for note in notes:
        a, b = note.before, note.after
        if a.ask != "move":
            continue
        us = a.place if note.slot < SWITCH else note.slot - SWITCH
        ours = (a.team[us], b.team[us]) if a.team else (a.me, b.me)
        foe = (a.foe, b.foes[a.foe_place] if b.foes else b.foe)
        gained = max(0, ours[1].max_hp - ours[0].max_hp)  # by a level up
        hp = ours[1].hp - gained if ours[1].hp else 0
        used = moves_used(*foe)
        moves = {foe[0].moves[slot] for slot in used}
        moves |= {ours[0].moves[note.slot]} if note.slot < SWITCH else set()
        drained = any(foe[0].moves[i] in DRAINS for i in used) and hp < ours[0].hp
        full = foe[0].hp == foe[0].max_hp == foe[1].hp
        rose = foe[1].hp > foe[0].hp or hp > ours[0].hp
        if note.slot < SWITCH and ours[0].moves[note.slot] in DRAINS:
            whole_hp = ours[0].hp == ours[0].max_hp == hp
            rose |= foe[1].hp < foe[0].hp and not whole_hp
        healed += bool(rose or drained and not full or moves & HEALS)
        trouble = [any(mon.ails for mon in side) for side in (ours, foe)]
        ill += ours[1].ails or foe[1].ails
        came = note.slot >= SWITCH
        hurt = not used and hp < ours[0].hp and not trouble[0]
        hurt |= came and foe[1].hp < foe[0].hp and not trouble[1]
        lost += bool(hurt or moves & RECOILS)
        # Without a known move, only seen when the first move of the turn was the last.
        acted = came or ours[1].pp[note.slot] < ours[0].pp[note.slot]
        lead = speed(ours[0].speed, ours[0].stages[SPEED]) - speed(
            foe[0].speed, foe[0].stages[SPEED]
        )
        odd = lead > 0 and not ours[1].hp and not acted
        odd |= lead < 0 and not foe[1].hp and not used
        odd &= not came and not any(trouble)
        early += bool(odd or moves & OUT_OF_TURN)
        weaker += bool(moves & SELF_LOWERS)
    parts = [
        (healed, "healing or a draining move that hit"),
        (ill, "a status condition or Leech Seed"),
        (lost, "recoil, Struggle or another loss of HP that no attack explains"),
        (early, "a move out of turn, such as Quick Attack"),
        (weaker, "a move that lowers its own user's stats"),
    ]
    said = "; ".join(f"{count:,} had {what}" for count, what in parts if count)
    if not said:
        return ""
    return (
        f"Warning: of {len(notes):,} turns, {said}. The solver understands none "
        "of this, so the real chances may differ."
    )


def heals_us(note: Note) -> bool:
    """Did our HP rise in a turn in which we did no damage? A level up or Leech Seed on
    the other side can do that too."""
    a, b = note.before, note.after
    gained = max(0, b.me.max_hp - a.me.max_hp)
    return b.me.hp - gained > a.me.hp and b.foe.hp >= a.foe.hp and not b.foe.seeded


def moves_used(before: Mon, after: Mon) -> list[int]:
    """The slot of the move that the opponent used, if it used one."""
    if before.moves != after.moves:
        raise ValueError("the opponent's moves changed (Transform?): not supported")
    pairs = enumerate(zip(before.pp, after.pp, strict=True))
    return [slot for slot, (old, new) in pairs if old > new]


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
    """What one side's moves were seen to do.

    With `pool`, a rare setting borrows from the ones most like it until there are
    enough samples. Teams need that: their practice is spread over every pair, and one
    knockout at 3 HP must not pass for a move that always does 3 damage. The rules of
    FireRed's first battle are left out, as only one Pokemon a side can meet them."""

    pool: bool = False
    damage: dict = field(default_factory=lambda: defaultdict(list))
    changes: dict = field(default_factory=lambda: defaultdict(Counter))
    _spreads: dict = field(default_factory=dict)

    def _key(self, setting: tuple) -> tuple:
        if not self.pool:
            return setting
        *stages, pinch, _, _ = setting
        return *stages, 2 * (pinch > 0), 0, 0

    def see(self, slot, setting, hit, hp, changes) -> None:
        setting = self._key(setting)
        self.damage[slot, setting].append((hit, hp))
        if changes is not None:
            self.changes[slot, hit > 0][changes] += 1

    def usual(self, slot: int, hit: bool) -> tuple[Stages, Stages]:
        seen = self.changes[slot, hit]
        return seen.most_common(1)[0][0] if seen else (ZERO, ZERO)

    def spread(self, slot: int, setting: tuple) -> Spread:
        """Every result of a move, with its chance."""
        setting = self._key(setting)
        key = slot, setting
        if key not in self._spreads:
            seen = [other for move, other in self.damage if move == slot]
            if not seen:
                raise ValueError(f"move {slot} was never seen")
            rare = 0 if self.pool else 30
            seen.sort(
                key=lambda other: (
                    sum(abs(a - b) for a, b in zip(other, setting, strict=True))
                    + rare * (len(self.damage[slot, other]) < ENOUGH),
                    -len(self.damage[slot, other]),
                ),
            )
            samples = list(self.damage[slot, seen[0]])
            for other in seen[1:]:
                if not self.pool or len(samples) >= ENOUGH:
                    break
                samples += self.damage[slot, other][: ENOUGH - len(samples)]
            out: Spread = []
            for hit, chance in damage_chances(samples).items():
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
    def __init__(self, start: Turn, notes: list[Note], pool: bool = False) -> None:
        if not pool:  # a team was checked as a whole
            check(start)
        self.start = start
        self.mine, self.theirs = Moves(pool), Moves(pool)
        self.choices: dict = defaultdict(Counter)
        self.slots = [slot for slot, pp in enumerate(start.me.pp) if pp]
        self.touched: dict = defaultdict(set)  # by side and move: the stats it changes
        for note in notes:
            if not pool and heals_us(note):
                raise ValueError(HEALING)
            if not note.after.result:
                self._touch(note)
        # The game clears the stages when a battle ends, so what the last turn's moves
        # changed is unknown. Learn from the other turns first, then assume the usual.
        for note in sorted(notes, key=self._hides):
            self._learn(note)
        self._cache: dict = {}

    def first(self, mine: Stages, theirs: Stages) -> bool:
        """Do we move first?"""
        sure = self.lead(mine, theirs, self.start.me.speed)
        if sure == 0.5:
            raise ValueError(SAME_SPEED)
        return sure == 1

    def lead(self, mine: Stages, theirs: Stages, ours: int) -> float:
        """The chance that we move first with this speed. The game tosses a coin when
        both are equally fast."""
        a = speed(ours, mine[SPEED])
        b = speed(self.start.foe.speed, theirs[SPEED])
        return 0.5 if a == b else float(a > b)

    def _band(self, state: State) -> tuple:
        """The finest description of the position, for the opponent's choice."""
        me, foe, mine, theirs = state
        thirds = lambda hp, top: min(3, -(-3 * hp // top))  # noqa: E731
        hp = thirds(me, self.start.me.max_hp), thirds(foe, self.start.foe.max_hp)
        return hp, mine, theirs

    @staticmethod
    def _changed(note: Note) -> tuple[tuple[Stages, Stages], tuple[Stages, Stages]]:
        """The stat changes made by our move and by theirs, each as those of its user
        and of its target. We raise our own stats and lower theirs; they do the
        opposite."""
        a, b = note.before, note.after
        mine = tuple(y - x for x, y in zip(a.me.stages, b.me.stages, strict=True))
        theirs = tuple(y - x for x, y in zip(a.foe.stages, b.foe.stages, strict=True))
        up = lambda change: tuple(max(0, x) for x in change)  # noqa: E731
        down = lambda change: tuple(min(0, x) for x in change)  # noqa: E731
        return (up(mine), down(theirs)), (up(theirs), down(mine))

    def _touch(self, note: Note) -> None:
        ours, theirs = self._changed(note)
        stats = lambda change: {i for i, x in enumerate(change) if x}  # noqa: E731
        for slot in moves_used(note.before.foe, note.after.foe):
            foe, me = map(stats, theirs)
            self.touched["foe", slot] |= {("foe", i) for i in foe}
            self.touched["foe", slot] |= {("me", i) for i in me}
        if note.slot is not None:
            me, foe = map(stats, ours)
            self.touched["me", note.slot] |= {("foe", i) for i in foe}
            self.touched["me", note.slot] |= {("me", i) for i in me}

    def _hides(self, note: Note) -> bool:
        """Are the stat changes of this turn not to be seen? The battle is over, or a
        stat stayed where it was although other turns show that both moves change it:
        Leer and Harden may have cancelled out."""
        a, b = note.before, note.after
        used = (moves_used(a.foe, b.foe) or [None])[0]
        mons = {"me": (a.me, b.me), "foe": (a.foe, b.foe)}
        return bool(b.result) or any(
            mons[who][0].stages[stat] == mons[who][1].stages[stat]
            for who, stat in self.touched["me", note.slot] & self.touched["foe", used]
        )

    def _learn(self, note: Note) -> None:
        a, b = note.before, note.after
        used = moves_used(a.foe, b.foe)
        # A level up after the last blow adds HP and must not look like healing.
        gained = max(0, b.me.max_hp - a.me.max_hp)
        taken, dealt = a.me.hp - (b.me.hp - gained), a.foe.hp - b.foe.hp
        ours, their = self._changed(note)
        state = a.me.hp, a.foe.hp, a.me.stages, a.foe.stages
        # A stage at its limit cannot move, which would look like a missed effect.
        limit = any(abs(x) == 6 for x in a.me.stages + a.foe.stages)
        hidden = self._hides(note) or limit
        lead = self.lead(a.me.stages, a.foe.stages, a.me.speed)
        if lead == 0.5 and note.slot is not None:
            if not self.mine.pool:
                self.first(a.me.stages, a.foe.stages)  # refuses it
            # Who moved first is not known, so only the opponent's choice is of use.
            if used:
                self.chose(state, used[0])
            return
        first = lead == 1
        me_stages, foe_stages = a.me.stages, a.foe.stages
        me_hp, foe_hp = a.me.hp, a.foe.hp
        for we in (first, not first):
            if we and note.slot is None:
                continue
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
        if used and note.slot is not None:
            self.chose(state, used[0])

    def chose(self, state: State, reply: int) -> None:
        """Note which move the opponent picked in a position."""
        hp, *stages = self._band(state)
        for key in ((hp, *stages), tuple(stages), stages[1], "any"):
            self.choices[key][reply] += 1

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
        # Healing looks like damage below zero, and must not lead beyond full HP.
        tops = self.start.me.max_hp, self.start.foe.max_hp
        if we:
            where = setting(mine, theirs, me, tops[0], foe == tops[1])
            for p, hit, up, down in self.mine.spread(slot, where):
                alive = foe > hit
                left = min(tops[1], foe - hit)
                after = me, left, add(mine, up), add(theirs, down)
                yield (after if alive else WON), p
        else:
            where = setting(theirs, mine, foe, tops[1], me == tops[0])
            for p, hit, up, down in self.theirs.spread(slot, where):
                alive = me > hit
                left = min(tops[0], me - hit)
                after = left, foe, add(mine, down), add(theirs, up)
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
        every = range(len(self.start.me.moves))
        table = {
            state: tuple(
                self._worth(state, slot, value) if slot in self.slots else 0.0
                for slot in every
            )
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
    battle: dict | None = field(default=None, compare=False)  # from `battle_of`

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = [[list(state), list(odds)] for state, odds in self.table.items()]
        saved = {"battle": self.battle, "rows": rows}
        path.write_text(json.dumps(saved, separators=(",", ":")), encoding="utf-8")

    @classmethod
    def read(cls, path: Path) -> Solution:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(saved, list):  # from before the battle was written down
            saved = {"battle": None, "rows": saved}
        table = {
            (a, b, tuple(c), tuple(d)): tuple(odds)
            for (a, b, c, d), odds in saved["rows"]
        }
        return cls(table, saved["battle"])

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


Form = tuple[int, int, int]  # level, max HP and speed
# The opponents left, with the one that is out first, and our forms.
Scene = tuple[tuple[int, ...], tuple[Form, ...]]
Spot = tuple[Scene, int, Stages, Stages]  # ... who is out for us, and all the stages
After = Callable[[Stages, Stages], np.ndarray]  # what a position is worth
SPOTS = 250  # stat changes to tell apart per scene; beyond that they are capped
CELLS = 150_000  # HP combinations that can still be solved in a few minutes
# All combinations of HP, stat changes and who is out. Solving took 26 to 27 bytes for
# each and cannot need more than about 90, so 2 GB. The solution takes 10, which the
# workers share.
POSITIONS = 20_000_000


def scene_of(turn: Turn) -> Scene:
    waiting = (i for i, mon in enumerate(turn.foes) if mon.hp and i != turn.foe_place)
    forms = tuple((mon.level, mon.max_hp, mon.speed) for mon in turn.team)
    return (turn.foe_place, *waiting), forms


class TeamModel:
    """One or two of ours that can fight, against opponents who come out one by one.

    Every pair of Pokemon has its own `Model` of what their moves do. The values are
    kept in arrays with one entry for every combination of HP: both of ours, and the
    opponent's that is out. The opponents still waiting are always at full HP, so they
    add to the work and do not multiply it.

    A level up between two opponents changes our HP and speed. How often it happens is
    taken from the notes, given who won and whether the other one was still standing;
    who took part before is not remembered."""

    def __init__(self, start: Turn, notes: list[Note]) -> None:
        check_team(start)
        self.start = start
        self.ours = [i for i, mon in enumerate(start.team) if mon.hp]
        self.pairs: dict[tuple[int, int], Model] = {}
        self.next: dict = defaultdict(Counter)  # what follows a beaten opponent
        self.offers = False
        pairs: dict = defaultdict(list)
        chosen = []
        for note in notes:
            a, b = note.before, note.after
            self.offers |= a.ask == "offer"
            if a.ask != "move":
                continue
            foe, who = a.foe_place, a.place
            came = note.slot - SWITCH if note.slot >= SWITCH else None
            beaten = not b.foes[foe].hp
            if b.foe_place != foe and not beaten:
                raise ValueError("the opponent switches by itself: not supported")
            if beaten and not b.result:
                other = any(mon.hp for i, mon in enumerate(b.team) if i != who)
                self.next[scene_of(a), who, other][scene_of(b)] += 1
            over = beaten or b.ask != "move" or bool(b.result)
            place = who if came is None else came
            pair = Note(
                Turn(a.team[place], a.foe),
                note.slot if came is None else None,
                Turn(b.team[place], b.foes[foe], "over" if over else None),
            )
            pairs[place, foe].append(pair)
            if came is not None:
                used = moves_used(a.foe, b.foes[foe])
                chosen += [(who, foe, state_of(a), used[0])] if used else []
        for key, seen in pairs.items():
            me, foe = (
                replace(mon, status=0)
                for mon in (seen[0].before.me, seen[0].before.foe)
            )
            self.pairs[key] = Model(Turn(me, foe), seen, pool=True)
        for who, foe, state, reply in chosen:
            if (who, foe) in self.pairs:
                self.pairs[who, foe].chose(state, reply)
        self.cap = 6

    def _add(self, stages: Stages, change: Stages) -> Stages:
        if change == ZERO:
            return stages
        cap = self.cap
        both = zip(stages, change, strict=True)
        return tuple(max(-cap, min(cap, a + b)) for a, b in both)

    def _pair(self, place: int, foe: int) -> Model:
        if (place, foe) not in self.pairs:
            raise ValueError("too little practice: two Pokemon never met")
        return self.pairs[place, foe]

    def _slots(self, place: int, foe: int) -> list[int]:
        """The moves that practice has shown."""
        pair = self._pair(place, foe)
        slots = sorted({slot for slot, _ in pair.mine.damage})
        if not slots:
            if pair.start.me.speed == pair.start.foe.speed:
                raise ValueError(SAME_SPEED)
            raise ValueError("too little practice: no move could be judged")
        return slots

    def _other(self, place: int) -> int | None:
        return next((i for i in self.ours if i != place), None)

    def _follows(self, scene: Scene, place: int, other: bool) -> Counter:
        """The scenes after this opponent is beaten. Empty: it was the last."""
        (_, *waiting), now = scene
        if not waiting:
            return Counter()
        seen = self.next.get((scene, place, other)) or sum(
            (n for key, n in self.next.items() if key[:2] == (scene, place)),
            Counter(),
        )
        return seen or Counter({(tuple(waiting), now): 1})

    @staticmethod
    def _changes(moves: Moves) -> set[tuple[Stages, Stages]]:
        """The stat changes these moves were seen to cause."""
        return {change for seen in moves.changes.values() for change in seen}

    def _reach(self) -> list[list[Spot]]:
        """Every spot that can come up, in groups of one scene each, last one first."""
        spots = {(scene_of(self.start), self.start.place, ZERO, ZERO)}
        queue = list(spots)
        while queue:
            scene, place, mine, theirs = queue.pop()
            pair, other = self._pair(place, scene[0][0]), self._other(place)
            new = [
                (scene, place, self._add(mine, up), self._add(theirs, down))
                for up, down in self._changes(pair.mine)
            ]
            new += [
                (scene, place, self._add(mine, down), self._add(theirs, up))
                for up, down in self._changes(pair.theirs)
            ]
            if other is not None:
                new.append((scene, other, ZERO, theirs))
            for both in (True, False):
                for after in self._follows(scene, place, both):
                    new.append((after, place, mine, ZERO))
                    if other is not None:
                        new.append((after, other, ZERO, ZERO))
            for spot in new:
                if spot not in spots:
                    spots.add(spot)
                    queue.append(spot)
        order = sorted(spots, key=lambda spot: (len(spot[0][0]), spot))
        return [list(g) for _, g in itertools.groupby(order, key=lambda spot: spot[0])]

    def solve(self, sweeps: int = 100) -> TeamSolution:
        for self.cap in range(6, 0, -1):
            groups = self._reach()
            size = sum(math.prod(self._shape(s[0])) for group in groups for s in group)
            if max(map(len, groups)) <= SPOTS and size <= POSITIONS:
                break
        else:
            if size > POSITIONS:
                raise ValueError(f"{size:,} positions are too many to solve")
        value: dict[Spot, np.ndarray] = {}
        odds: dict[Spot, np.ndarray] = {}
        for group in groups:
            for spot in group:
                value[spot] = np.zeros(self._shape(spot[0]))
                self._beaten(spot, value)
            for _ in range(sweeps):
                change = 0.0
                cache: dict = {}
                for spot in group:
                    self._fainted(spot, value)
                    chances = self._turn(spot, value, cache)
                    odds[spot] = chances.astype(np.float16)
                    best = np.nan_to_num(chances).max(axis=0)
                    now = value[spot][self._alive(spot)]
                    fresh = best[self._alive(spot)]
                    change = max(change, float(np.abs(fresh - now).max(initial=0)))
                    value[spot][self._alive(spot)] = fresh
                if change < 1e-4:
                    break
        return TeamSolution(odds, tuple(self.ours))

    # The arrays have one axis for each of ours that can fight, then the opponent's.

    def _shape(self, scene: Scene) -> tuple[int, ...]:
        (foe, *_), now = scene
        return *(now[i][1] + 1 for i in self.ours), self.start.foes[foe].max_hp + 1

    def _alive(self, spot: Spot) -> tuple[slice, ...]:
        """The part of an array where both that are out can still fight."""
        axis = self.ours.index(spot[1])
        both = (axis, len(self.ours))
        return tuple(
            slice(1, None) if i in both else slice(None)
            for i in range(len(self.ours) + 1)
        )

    def _beaten(self, spot: Spot, value: dict) -> None:
        """Fill in what beating this opponent is worth: 1, or the best way to meet the
        next one."""
        scene, place, mine, _ = spot
        shape, other = value[spot].shape[:-1], self._other(place)
        out = np.zeros(shape)
        for both in (True, False):
            follows = self._follows(scene, place, both)
            worth = np.zeros(shape) if follows else np.ones(shape)
            for after, count in follows.items():
                # A level up adds the same to the HP and to the most HP, unless fainted.
                gains = [
                    np.where(
                        np.arange(size),
                        np.minimum(
                            np.arange(size) + max(0, after[1][i][1] - scene[1][i][1]),
                            after[1][i][1],
                        ),
                        0,
                    )
                    for i, size in zip(self.ours, shape, strict=True)
                ]
                at = np.ix_(*gains)
                best = value[after, place, mine, ZERO][..., -1][at]
                if other is not None and both and self.offers:
                    swap = value[after, other, ZERO, ZERO][..., -1][at]
                    best = np.maximum(best, swap)
                worth += best * count / follows.total()
            if other is None:
                out = worth
                break
            axis = self.ours.index(other)
            standing = np.arange(shape[axis]) > 0
            standing = np.expand_dims(standing, 1 - axis)
            out = np.where(standing == both, worth, out)
        value[spot][..., 0] = out

    def _fainted(self, spot: Spot, value: dict) -> None:
        """Fill in what our own faint is worth: the other one comes in, if it can."""
        scene, place, _, theirs = spot
        other = self._other(place)
        if other is None:
            return
        axis = self.ours.index(place)
        gone = (slice(None),) * axis + (0,)
        sent = value[scene, other, ZERO, theirs][gone].copy()
        sent[..., 0] = value[spot][gone][..., 0]
        value[spot][gone] = sent

    def _half(self, spot: Spot, slot: int, we: bool, after: After) -> np.ndarray:
        """The value of a position in which only this move is still to come."""
        scene, place, mine, theirs = spot
        pair, axis = self._pair(place, scene[0][0]), self.ours.index(place)
        last = len(self.ours)
        user, target = (axis, last) if we else (last, axis)
        stages = (mine, theirs) if we else (theirs, mine)
        moves = pair.mine if we else pair.theirs
        shape = self._shape(scene)
        out = np.zeros(shape)
        hp = np.arange(shape[target])
        third = (shape[user] - 1) // 3 + 1  # below this a move may be stronger
        for pinch, fresh in itertools.product((False, True), repeat=2):
            where = setting(*stages, 1 if pinch else 9, 9, fresh)
            rows = [slice(None)] * (last + 1)
            rows[user] = slice(0, third) if pinch else slice(third, None)
            part = slice(-1, None) if fresh else slice(0, -1)
            total = 0.0
            for chance, hit, up, down in moves.spread(slot, where):
                change = (up, down) if we else (down, up)
                then = after(self._add(mine, change[0]), self._add(theirs, change[1]))
                left = np.clip(hp[part] - hit, 0, hp[-1])
                total = total + chance * np.take(then[tuple(rows)], left, axis=target)
            rows[target] = part
            out[tuple(rows)] = total
        return out

    def _answers(
        self, place: int, foe: int, target: int, state: State
    ) -> dict[int, float]:
        """How often the opponent picks each move here. `target` is who it will hit:
        moves that were never used against that one are left out."""
        known = {slot for slot, _ in self._pair(target, foe).theirs.damage}
        if not known:
            raise ValueError("too little practice: one of ours was never attacked")
        seen = self._pair(place, foe).replies(state)
        seen = {slot: chance for slot, chance in seen.items() if slot in known}
        seen = seen or dict.fromkeys(sorted(known), 1.0)
        return {slot: chance / sum(seen.values()) for slot, chance in seen.items()}

    def _replies(self, spot: Spot, target: int) -> dict[int, np.ndarray]:
        """The same for every combination of HP."""
        scene, place, mine, theirs = spot
        pair, axis = self._pair(place, scene[0][0]), self.ours.index(place)
        shape = self._shape(scene)
        tops = shape[axis] - 1, shape[-1] - 1
        out: dict = {}
        for a, b in itertools.product((1, 2, 3), repeat=2):
            at = [slice(None)] * len(shape)
            at[axis] = slice((a - 1) * tops[0] // 3 + (a > 1), a * tops[0] // 3 + 1)
            at[-1] = slice((b - 1) * tops[1] // 3 + (b > 1), b * tops[1] // 3 + 1)
            top = pair.start.me.max_hp, pair.start.foe.max_hp
            here = a * top[0] // 3, b * top[1] // 3, mine, theirs
            answers = self._answers(place, scene[0][0], target, here)
            for reply, chance in answers.items():
                out.setdefault(reply, np.zeros(shape))[tuple(at)] = chance
        return out

    def _turn(self, spot: Spot, value: dict, cache: dict) -> np.ndarray:
        """The chance of winning with each choice: four moves, then a switch."""
        scene, place, mine, theirs = spot
        pair, other = self._pair(place, scene[0][0]), self._other(place)
        out = np.full((5, *self._shape(scene)), np.nan)
        lead = pair.lead(mine, theirs, scene[1][place][2])
        replies = self._replies(spot, place)

        def second(who: int, slot: int, we: bool) -> After:
            """The value before the second move of a turn, unless the first ended it.
            Many spots share these, so they are kept."""

            def before(m: Stages, t: Stages) -> np.ndarray:
                here = scene, who, m, t
                if (here, slot, we) not in cache:
                    table, part = value[here].copy(), self._alive(here)
                    after = self._half(
                        here, slot, we, lambda m, t: value[scene, who, m, t]
                    )
                    table[part] = after[part]
                    cache[here, slot, we] = table
                return cache[here, slot, we]

            return before

        for slot in self._slots(place, scene[0][0]):
            total = 0.0
            for reply, chance in replies.items():
                if lead:
                    after = second(place, reply, False)
                    total += chance * lead * self._half(spot, slot, True, after)
                if lead < 1:
                    after = second(place, slot, True)
                    total += chance * (1 - lead) * self._half(spot, reply, False, after)
            out[slot] = total
        if other is not None:
            replies = self._replies(spot, other)
            out[4] = sum(
                chance * second(other, reply, False)(ZERO, theirs)
                for reply, chance in replies.items()
            )
            out[4][(slice(None),) * self.ours.index(other) + (0,)] = np.nan
        return out

    def play(self, plan: Plan | TeamPlan | TeamSolution, dice: random.Random) -> str:
        """One imagined fight, from the notes alone."""
        turn, number = self.start, 0
        mine = theirs = ZERO
        moves = 0
        while moves < coaching.TURN_LIMIT:
            choice = coaching.pick(plan, turn, number)
            number += 1
            moves += turn.ask == "move"
            if turn.ask != "move":
                if choice != STAY:
                    turn, mine = self._enter(turn, choice - SWITCH), ZERO
                turn = replace(turn, ask="move")
                continue
            pair = self._pair(turn.place, turn.foe_place)
            target = turn.place if choice < SWITCH else choice - SWITCH
            state = turn.me.hp, turn.foe.hp, mine, theirs
            seen = self._answers(turn.place, turn.foe_place, target, state)
            reply = dice.choices(list(seen), seen.values())[0]
            order = [(choice, True), (reply, False)]
            if choice >= SWITCH:
                turn, mine, order = self._enter(turn, choice - SWITCH), ZERO, order[1:]
                pair = self._pair(turn.place, turn.foe_place)
            elif dice.random() >= pair.lead(mine, theirs, turn.me.speed):
                order.reverse()
            for slot, we in order:
                me, foe = turn.me, turn.foe
                user, target = (me, foe) if we else (foe, me)
                stages = (mine, theirs) if we else (theirs, mine)
                fresh = target.hp == target.max_hp
                where = setting(*stages, user.hp, user.max_hp, fresh)
                spread = (pair.mine if we else pair.theirs).spread(slot, where)
                _, hit, up, down = dice.choices(spread, [row[0] for row in spread])[0]
                change = (up, down) if we else (down, up)
                mine, theirs = add(mine, change[0]), add(theirs, change[1])
                left = min(target.max_hp, max(0, target.hp - hit))
                hurt = replace(target, hp=left)
                turn = self._put(turn, hurt, not we)
                if not left:
                    break
            if not turn.foe.hp:
                if not any(mon.hp for mon in turn.foes):
                    return WON
                turn, theirs = self._next(turn, dice), ZERO
            elif not turn.me.hp:
                if not any(mon.hp for mon in turn.team):
                    return LOST
                turn = replace(turn, ask="send")
            turn = replace(
                turn,
                me=replace(turn.me, stages=mine),
                foe=replace(turn.foe, stages=theirs),
            )
        return "too long"

    def _put(self, turn: Turn, mon, ours: bool) -> Turn:
        """The turn with one of the two that are out changed."""
        if ours:
            team = (*turn.team[: turn.place], mon, *turn.team[turn.place + 1 :])
            return replace(turn, me=mon, team=team)
        foes = (*turn.foes[: turn.foe_place], mon, *turn.foes[turn.foe_place + 1 :])
        return replace(turn, foe=mon, foes=foes)

    def _enter(self, turn: Turn, place: int) -> Turn:
        return replace(turn, me=replace(turn.team[place], stages=ZERO), place=place)

    def _next(self, turn: Turn, dice: random.Random) -> Turn:
        """After an opponent is beaten: level ups, and the next one."""
        other = self._other(turn.place)
        both = other is not None and turn.team[other].hp > 0
        seen = self._follows(scene_of(turn), turn.place, both)
        (foe, *_), grown = dice.choices(list(seen), seen.values())[0]
        team = tuple(
            replace(
                mon,
                level=level,
                max_hp=most,
                speed=quick,
                hp=mon.hp and min(most, mon.hp + max(0, most - mon.max_hp)),
            )
            for mon, (level, most, quick) in zip(turn.team, grown, strict=True)
        )
        ask = "offer" if both and self.offers else "move"
        return replace(
            turn,
            me=team[turn.place],
            foe=turn.foes[foe],
            foe_place=foe,
            team=team,
            ask=ask,
        )

    def predict(self, plan: TeamPlan, fights: int = 2000, seed: int = 0) -> float:
        """The chance that a plan wins, according to the notes."""
        dice = random.Random(seed)
        return sum(self.play(plan, dice) == WON for _ in range(fights)) / fights


@dataclass(frozen=True, eq=False)
class TeamSolution:
    """The chance of winning with each choice, for every position of a team battle."""

    odds: dict[Spot, np.ndarray]  # first axis: four moves, then a switch
    ours: tuple[int, ...]
    battle: dict | None = None  # from `battle_of`

    def __str__(self) -> str:
        return "The solver's choice each turn"

    def write(self, path: Path) -> None:
        """All the tables in one array, so that many workers can read one copy in
        memory, and then what they are, as text."""
        path.parent.mkdir(parents=True, exist_ok=True)
        size = sum(table.size for table in self.odds.values())
        header = {"descr": "<f2", "fortran_order": False, "shape": (size,)}
        shapes = [table.shape for table in self.odds.values()]
        about = [self.battle, self.ours, list(zip(self.odds, shapes, strict=True))]
        with path.open("wb") as file:
            np.lib.format.write_array_header_1_0(file, header)
            for table in self.odds.values():
                file.write(np.ascontiguousarray(table, "<f2").data)
            file.write(json.dumps(about).encode())

    @classmethod
    def read(cls, path: Path) -> TeamSolution:
        numbers = np.load(path, mmap_mode="r")
        with path.open("rb") as file:
            file.seek(numbers.offset + numbers.nbytes)
            battle, ours, tables = json.loads(file.read())
        odds, at = {}, 0
        for ((foes, now), place, mine, theirs), shape in tables:
            scene = tuple(foes), tuple(map(tuple, now))
            table = numbers[at : at + math.prod(shape)].reshape(shape)
            odds[scene, place, tuple(mine), tuple(theirs)] = table
            at += table.size
        return cls(odds, tuple(ours), battle)

    def _find(self, turn: Turn, place: int, mine: Stages) -> tuple[Spot, tuple]:
        """The nearest solved position with this one of ours out."""
        scene, theirs = scene_of(turn), turn.foe.stages
        spot = scene, place, mine, theirs
        if spot not in self.odds:
            gap = lambda a, b: sum(abs(x - y) for x, y in zip(a, b, strict=True))  # noqa: E731

            def distance(other: Spot) -> tuple:
                (foes, now), who, *stages = other
                return (
                    who != place,
                    foes != scene[0],
                    foes[0] != scene[0][0],
                    sum(map(gap, now, scene[1])),
                    gap(stages[0] + stages[1], mine + theirs),
                    other,
                )

            spot = min(self.odds, key=distance)
        hp = [turn.team[i].hp for i in self.ours] + [turn.foe.hp]
        most = self.odds[spot].shape[1:]
        return spot, tuple(min(n, size - 1) for n, size in zip(hp, most, strict=True))

    def chances(self, turn: Turn) -> dict[int, float]:
        """The chance of winning with every possible answer."""
        out = {}
        for choice in turn.choices():
            comes = choice >= SWITCH and turn.ask != "move"
            place = choice - SWITCH if comes else turn.place
            stages = ZERO if comes else turn.me.stages
            spot, at = self._find(turn, place, stages)
            odds = np.nan_to_num(self.odds[spot][(slice(None), *at)], nan=-1.0)
            if turn.ask == "move":
                out[choice] = float(odds[min(choice, 4)])
            else:
                out[choice] = float(odds.max())
        return out

    def choose(self, turn: Turn, number: int) -> int:
        chances = self.chances(turn)
        return max(chances, key=chances.get) if chances else 0


@dataclass(frozen=True)
class Stored:
    """A team solution in a file. Workers are handed this, because the tables
    themselves are too large to send along with every fight."""

    path: Path

    def __str__(self) -> str:
        return "The solver's choice each turn"

    def choose(self, turn: Turn, number: int) -> int:
        if self.path not in _loaded:
            _loaded.clear()
            _loaded[self.path] = TeamSolution.read(self.path)
        return _loaded[self.path].choose(turn, number)


_loaded: dict[Path, TeamSolution] = {}


def battle_of(game: str, turn: Turn) -> dict:
    """What a solution is made for: the game and everybody at the first question."""
    side = lambda mons: [  # noqa: E731
        [m.species, m.level, m.hp, m.max_hp, m.speed, m.status, list(m.moves)]
        for m in mons
    ]
    return {
        "game": game,
        "ours": side(turn.team or (turn.me,)),
        "theirs": side(turn.foes or (turn.foe,)),
    }


def _in_words(battle: dict) -> str:
    ours, theirs = (
        " and ".join(
            f"no. {species} at level {level} with {hp} of {most} HP"
            for species, level, hp, most, *_ in battle[side]
        )
        for side in ("ours", "theirs")
    )
    return f"{battle['game']}, {ours} against {theirs}"


def read_solution(path: Path, game: str, turn: Turn) -> Solution | Stored:
    """A solution for the battle that starts here. Any other is refused, because its
    chances would look as good and mean nothing."""
    with path.open("rb") as file:
        kind = file.read(6)
    if kind.startswith(b"PK"):
        raise ValueError(f"{path} is from an older version; run the solver again")
    try:
        many = kind == b"\x93NUMPY"
        solution = (TeamSolution if many else Solution).read(path)
        battle = solution.battle
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"{path} is not a solution") from None
    here = battle_of(game, turn)
    if battle is None and not many:
        if is_team(turn) or state_of(turn) not in solution.table:
            raise ValueError(f"{path} was made for another battle")
        print(
            f"Warning: {path} does not say which battle it was made for. The HP fit, "
            "but the Pokemon may not."
        )
    elif battle != here:
        made = _in_words(battle) if battle else "unknown"
        raise ValueError(
            f"{path} was made for another battle: {made}. "
            f"This is {_in_words(here)}, or their moves or speed differ."
        )
    return Stored(path) if many else solution


def is_team(turn: Turn) -> bool:
    """Is this for `TeamModel`: several on our side, or several on theirs?"""
    several = sum(mon.hp > 0 for mon in turn.foes) > 1
    return coaching.is_team(turn) or several


def check_team(turn: Turn) -> None:
    able = [mon for mon in turn.team if mon.hp]
    if len(able) > 2:
        raise ValueError(
            "more than two of our Pokemon can still fight, which is too many positions"
        )
    if any(mon.status for mon in (*able, *turn.foes)):
        raise ValueError("status conditions are not supported")
    for mon in able:
        check_moves(mon)
    if turn.me.speed == turn.foe.speed:
        raise ValueError(SAME_SPEED)
    size = max(foe.max_hp for foe in turn.foes) + 1
    for mon in able:
        size *= mon.max_hp + 1
    if size > CELLS:
        raise ValueError(f"{size:,} combinations of HP are too many to solve")


def state_of(turn: Turn) -> State:
    return turn.me.hp, turn.foe.hp, turn.me.stages, turn.foe.stages


def check_moves(mon: Mon) -> None:
    """Refuse one of ours whose moves would make the result nonsense."""
    if not any(mon.pp):
        raise ValueError(NO_PP)
    if any(move in HEALS and pp for move, pp in zip(mon.moves, mon.pp, strict=True)):
        raise ValueError(HEALING)


def check(turn: Turn) -> None:
    if turn.foe_left > turn.foe.hp:
        raise ValueError("the opponent has another Pokemon, which is not supported")
    if turn.me.status or turn.foe.status:
        raise ValueError("status conditions are not supported")
    if turn.me.speed == turn.foe.speed:
        raise ValueError(SAME_SPEED)
    check_moves(turn.me)


def _practise(
    job: tuple[bytes | Path, int, Solution | Stored | None],
) -> tuple[list[Note], bool]:
    """One fight with random moves. Each fight has its own favourites, so that long
    runs of one move are seen as well as mixtures. With a guide, two moves in three
    follow it, to learn more about the positions that good play reaches.

    In a team battle switches are about as rare as a single move, because every one
    gives the opponent a free turn.

    Also says whether the fight ended early because the game did not take an answer."""
    state, seed, guide = job
    battle, turn = coaching.begin(state, seed)
    start = turn
    dice, notes = random.Random(f"moves {seed}"), []
    weights = [dice.random() ** 2 + 0.02 for _ in turn.me.moves]
    liking = defaultdict(lambda: dice.random() ** 2 + 0.02)
    moves = 0
    while moves < coaching.TURN_LIMIT:
        usable = turn.choices()
        if turn.result or not usable:
            break
        moves += turn.ask == "move"
        if is_team(start):
            likes = [liking[turn.place, choice] for choice in usable]
        else:
            likes = [weights[slot] for slot in usable]
        slot = dice.choices(usable, likes)[0]
        if guide and dice.random() < 2 / 3:
            slot = guide.choose(turn, 0)
        try:
            after = battle.use(slot)
        except RuntimeError:  # one odd fight should not lose all the others
            return notes, True
        notes.append(Note(turn, slot, after))
        turn = after
    return notes, False


def practise(
    coach: Coach, state: bytes, fights: int, guide: Solution | Stored | None = None
) -> list[Note]:
    state = coach.share(state)
    jobs = [(state, next(coach.seeds), guide) for _ in range(fights)]
    played = list(coach.pool.map(_practise, jobs, chunksize=4))
    if stuck := sum(count for _, count in played):
        print(f"Warning: {stuck} practice fights got stuck.", file=sys.stderr)
    return [note for notes, _ in played for note in notes]


def learn(
    coach: Coach, state: bytes, start: Turn, fights: int, rounds: int = 3
) -> tuple[Model | TeamModel, Solution | Stored]:
    """Practise in rounds: the first at random, the others around the best play known
    so far."""
    battle = battle_of(coach.battle.layout.name, start)
    if is_team(start):
        return _learn_team(coach, state, start, fights, rounds, battle)
    notes: list[Note] = []
    solution, warned = None, ""
    for number in range(rounds):
        notes += practise(coach, state, fights // rounds, solution)
        warned = warned or _warn(notes)  # before the work that it may spoil
        model = Model(start, notes)
        solution = replace(model.solve(), battle=battle)
        best = max(solution.odds(start))
        print(
            f"Practice round {number + 1}: {len(notes):,} turns seen, "
            f"{len(solution.table):,} positions solved, best chance {best:.0%}.",
            flush=True,
        )
    _warn(notes, warned)
    return model, solution


def _warn(notes: list[Note], said: str = "") -> str:
    """Say what is not understood, unless just that was said before."""
    if (warning := not_understood(notes)) and warning != said:
        print(warning, flush=True)
    return warning


def _learn_team(
    coach: Coach, state: bytes, start: Turn, fights: int, rounds: int, battle: dict
) -> tuple[TeamModel, Stored]:
    notes: list[Note] = []
    solution, warned = None, ""
    for number in range(rounds):
        notes += practise(coach, state, fights // rounds, solution)
        warned = warned or _warn(notes)  # before the work that it may spoil
        model = TeamModel(start, notes)
        tables = replace(model.solve(), battle=battle)
        solution = Stored(coach.folder / f"solution{number}.npy")
        tables.write(solution.path)
        spots = len(tables.odds)
        positions = sum(table[0].size for table in tables.odds.values())
        print(
            f"Practice round {number + 1}: {len(notes):,} turns seen, "
            f"{positions:,} positions solved, "
            f"best chance {max(tables.chances(start).values()):.0%}.",
            flush=True,
        )
        if model.cap < 6:
            print(
                f"Simplified: stat changes beyond {model.cap} stages count as "
                f"{model.cap}, leaving {spots} combinations of them.",
                flush=True,
            )
        del tables  # before the next round makes its own
    _warn(notes, warned)
    return model, solution


def _rivals(model: TeamModel, start: Turn, names: Names) -> dict[TeamPlan, float]:
    """The simple plan that should win most often, and the best one that never opens
    with anything special, with their predicted chances."""
    usual = [
        tuple(slot for slot, pp in enumerate(mon.pp) if pp and mon.hp) or (0,)
        for mon in start.team
    ]
    guess = {
        plan: model.predict(plan, 200)
        for plan in coaching.team_plans(start, names, usual, 1)
    }
    ranked = sorted(guess, key=guess.get, reverse=True)
    plain = [plan for plan in ranked if not plan.steps]
    # The leaders were partly lucky, so they are judged again with other dice.
    close = {plan: model.predict(plan, 2000, 1) for plan in ranked[:5] + plain[:3]}
    best = max(close, key=close.get)
    repeat = max((plan for plan in close if not plan.steps), key=close.get)
    return {plan: close[plan] for plan in (best, repeat)}


def unused_file(text: str) -> Path:
    """An argparse type: a file to write that is not there yet. A solution takes many
    minutes to make, so none is ever replaced."""
    path = new_file(text)
    if path.exists():
        raise argparse.ArgumentTypeError(f"{text} already exists; choose a new name")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rewind_tree.solver",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("session")
    parser.add_argument("step", type=whole(0))
    parser.add_argument(
        "--practice", type=whole(3), default=600, help="practice fights"
    )
    parser.add_argument("--fights", type=whole(1), default=400, help="fights per plan")
    parser.add_argument("--workers", type=worker_count, help="6, or 3 for DS games")
    parser.add_argument("--seed", type=whole(0), default=0)
    parser.add_argument(
        "--solution", type=unused_file, help="save the solution, for `coach review`"
    )
    parser.add_argument(
        "--out", type=unused_file, help="also write the results as JSON"
    )
    args = parser.parse_args(argv)
    if args.solution and args.out and args.solution.resolve() == args.out.resolve():
        parser.error("--solution and --out need different names")
    folder = ROOT / "runs" / "play" / args.session
    try:
        with (folder / "log.jsonl").open(encoding="utf-8") as log:
            rom = Path(json.loads(log.readline())["rom"])
        saved_step = read_state(folder, args.step)
        with Coach(rom, args.workers, args.seed) as coach:
            state, start = coach.start(saved_step)
            known = [coach.battle.move_name(move) for move in start.me.moves]
            if is_team(start):
                check_team(start)
                names = coaching.team_names(coach.battle, start)
                hp = f"Our HP {coaching.our_hp(start)}, theirs {start.foe_left}."
                print(f"{hp} {coaching.list_moves(names)}")
                model, solution = learn(coach, state, start, args.practice)
                if args.solution:
                    args.solution.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(solution.path, args.solution)
                guess = _rivals(model, start, names)
                rivals = list(guess)
                best = max(TeamSolution.read(solution.path).chances(start).values())
            else:
                check(start)
                hp = f"Our HP {start.me.hp}, theirs {start.foe.hp}."
                print(f"{hp} {', '.join(known)}")
                model, solution = learn(coach, state, start, args.practice)
                opening = 3 if len(known) < 3 else 2
                if args.solution:
                    solution.write(args.solution)
                plans = [
                    plan
                    for plan in coaching.distinct_plans(len(known), opening)
                    if set(plan) <= set(model.slots)
                ]
                guess = {plan: model.predict(plan) for plan in plans}
                singles = max(((slot,) for slot in model.slots), key=guess.get)
                rivals = list(dict.fromkeys([max(plans, key=guess.get), singles]))
                best = max(solution.odds(start))
            finals = coach.play(state, [solution, *rivals], args.fights)
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    expected = [best, *(guess[plan] for plan in rivals)]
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
