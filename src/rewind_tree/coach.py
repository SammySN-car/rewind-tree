"""Find out which plan wins a Pokemon battle, by playing it many times.

    python -m rewind_tree.coach plans SESSION STEP
    python -m rewind_tree.coach review SESSION STEP "Growl Tackle Tackle"
    python -m rewind_tree.coach review SESSION STEP "Growl Wingull WaterGun"

SESSION and STEP name a step saved by `rewind_tree.play` after a battle has begun but
before its first question. A plan is a list of moves; its last move is repeated until
the battle ends.

In FireRed and Emerald our side may have several Pokemon. A plan then has a few opening
answers, such as a move or a switch, and one usual move for each Pokemon, repeated from
then on. For a review, write one word for each question the game asked: a move, the
name of the Pokemon that came in, or Stay when an offer to switch was declined.

`plans` tries every opening of a few moves, keeps the better half again and again,
then plays the finalists in new battles that played no part in choosing them.

`review` plays the given moves once and, at every turn, estimates the chance of
winning with each move. That separates a bad choice from bad luck. The chances depend
on what is played afterwards: --then, or else the best single move to repeat.

Every fight is played in the real game. Each starts from just before the opponent
chooses its move, with a new random seed, so the coach never knows that choice.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import itertools
import json
import math
import os
import random
import re
import sys
import tempfile
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from statistics import NormalDist
from typing import Protocol

import numpy as np
from PIL import Image

from . import ROOT, new_file, whole, worker_count
from .battle import STAY, SWITCH, Battle, Mon, Turn
from .battle_ds import DSBattle
from .play import find_core, read_state

TURN_LIMIT = 40  # choices of a move or a switch; the game's other questions are extra
FINALISTS = 3

Plan = tuple[int, ...]


class Policy(Protocol):
    """Anything that chooses a move from what is on the screen."""

    def choose(self, turn: Turn, number: int) -> int: ...


@dataclass(frozen=True)
class First:
    """One given move, and good play from then on."""

    slot: int
    then: Policy

    def choose(self, turn: Turn, number: int) -> int:
        return self.then.choose(turn, number - 1) if number else self.slot


Names = tuple[tuple[str, tuple[str, ...]], ...]  # each of our Pokemon, and its moves


@dataclass(frozen=True)
class TeamPlan:
    """A fixed plan for several Pokemon: one opening step for each question the game
    asks, then each Pokemon repeats its usual move.

    A step is (place, slot) for a move of the Pokemon in that place, or (place, None)
    to send it out. A step that does not fit the question is skipped: the usual move is
    used, an offer to switch is declined, and after a faint the first Pokemon that can
    fight comes in."""

    steps: tuple[tuple[int, int | None], ...]
    usual: tuple[int, ...]  # by place
    names: Names = field(default=(), compare=False, repr=False)

    def choose(self, turn: Turn, number: int) -> int:
        able = turn.choices()
        if number < len(self.steps):
            place, slot = self.steps[number]
            here = turn.ask == "move" and place == turn.place
            step = SWITCH + place if slot is None else slot if here else None
            if step in able:
                return step
        if turn.ask == "offer":
            return STAY
        usual = self.usual[turn.place]
        if turn.ask == "send" or able and usual not in able:
            return able[0]
        return usual

    def __str__(self) -> str:
        words = []
        for step, group in itertools.groupby(self.steps):
            (place, slot), count = step, len(list(group))
            name, moves = self.names[place]
            word = f"switch to {name}" if slot is None else moves[slot]
            words.append(word + (f" x{count}" if count > 1 else ""))
        usual = " and ".join(
            f"{moves[slot]} with {name}"
            for slot, (name, moves) in zip(self.usual, self.names, strict=True)
            if moves
        )
        text = f"{', '.join(words)}, then {usual}" if words else usual
        return text[0].upper() + text[1:]


def is_team(turn: Turn) -> bool:
    return sum(mon.hp > 0 for mon in turn.team) > 1


def pick(plan: Plan | Policy, turn: Turn, number: int) -> int:
    if isinstance(plan, tuple):
        return plan[min(number, len(plan) - 1)]
    return plan.choose(turn, number)


@dataclass(frozen=True)
class Fight:
    plan: Plan
    result: str
    turns: int
    hp: int  # our team's, without what a level up on the final turn added
    foe_hp: int  # left in the opponent's whole team


@dataclass(frozen=True)
class Odds:
    plan: Plan
    fights: int
    wins: int
    average_hp: float  # over the wins
    unfinished: int = 0  # out of PP, over TURN_LIMIT or stuck; not counted as wins
    average_foe_hp: float = 0.0  # over the fights that were not won

    @property
    def rate(self) -> float:
        return self.wins / self.fights if self.fights else 0.0

    @property
    def interval(self) -> tuple[float, float]:
        return wilson(self.wins, self.fights)


def wilson(wins: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for a win rate, which behaves near 0% and 100%."""
    if not total:
        return 0.0, 1.0
    rate, extra = wins / total, z * z / total
    middle = (rate + extra / 2) / (1 + extra)
    spread = z * ((rate * (1 - rate) + extra / 4) / total) ** 0.5 / (1 + extra)
    return max(0.0, middle - spread), min(1.0, middle + spread)


def difference(a: Odds, b: Odds, comparisons: int = 1) -> tuple[float, float]:
    """95% interval for a's win rate minus b's (Newcombe's method 10), widened when
    it is one of several comparisons."""
    z = NormalDist().inv_cdf(1 - 0.025 / comparisons)
    (a_low, a_high), (b_low, b_high) = (wilson(o.wins, o.fights, z) for o in (a, b))
    gap = a.rate - b.rate
    return (
        gap - math.hypot(a.rate - a_low, b_high - b.rate),
        gap + math.hypot(a_high - a.rate, b.rate - b_low),
    )


def too_close(odds: list[Odds]) -> list[Odds]:
    """The entries whose win rate cannot be told apart from the best one's."""
    best, pairs = max(odds, key=_rank), max(1, math.comb(len(odds), 2))
    return [o for o in odds if o is not best and difference(best, o, pairs)[0] <= 0]


def is_ds(rom: Path) -> bool:
    return Path(rom).suffix.lower() == ".nds"


def open_battle(rom: Path, folder: Path) -> Battle | DSBattle:
    if is_ds(rom):
        return DSBattle(find_core(rom), rom, folder)
    return Battle(find_core(rom), rom, folder)


_battle: Battle | DSBattle | None = None
_position: tuple[Path, bytes] | None = None


def begin(state: bytes | Path, seed: int) -> tuple[Battle | DSBattle, Turn]:
    """In a worker: load a position, with new luck, and go to its decision."""
    global _position
    if isinstance(state, Path):
        if not _position or _position[0] != state:
            _position = state, state.read_bytes()
        state = _position[1]
    _battle.machine.load(state)
    if isinstance(_battle, DSBattle):
        _battle.machine.draw(False)  # twice as fast; reviews are filmed elsewhere
    _battle.reseed(random.Random(seed).getrandbits(32))
    return _battle, _battle.advance()


def _open(rom: str, folder: str) -> None:
    global _battle
    work = Path(folder) / str(os.getpid())
    work.mkdir(parents=True, exist_ok=True)
    _battle = open_battle(Path(rom), work)


def our_hp(turn: Turn, before: Turn | None = None) -> int:
    """HP left in our whole team, without what level ups since `before` added."""
    ours, start = (t.team or (t.me,) for t in (turn, before or turn))
    return sum(
        mon.hp - max(0, mon.max_hp - old.max_hp)
        for mon, old in zip(ours, start, strict=True)
    )


def _fight(job: tuple[bytes | Path, Plan, int]) -> Fight:
    state, plan, seed = job
    battle, turn = begin(state, seed)
    turns = 0
    for number in itertools.count():
        if turn.ask == "move" and turns == TURN_LIMIT:
            break
        slot = pick(plan, turn, number)
        if slot < STAY and not turn.me.pp[slot]:
            return Fight(plan, "no PP", turns, our_hp(turn), turn.foe_left)
        turns += turn.ask == "move"
        try:
            after = battle.use(slot)
        except RuntimeError:  # one odd fight should not lose all the others
            return Fight(plan, "stuck", turns - 1, our_hp(turn), turn.foe_left)
        if after.result:
            hp = our_hp(after, turn)
            return Fight(plan, after.result, turns, hp, after.foe_left)
        turn = after
    return Fight(plan, "too long", TURN_LIMIT, our_hp(turn), turn.foe_left)


class Coach:
    """Runs battles in parallel. Use as a context manager."""

    def __init__(self, rom: Path, workers: int | None = None, seed: int = 0) -> None:
        # Each DS worker needs about 600 MB of memory.
        workers = workers or (3 if is_ds(rom) else 6)
        self._folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.folder = Path(self._folder.name)
        self.seeds = itertools.count(seed * 1_000_000)
        self.battle = open_battle(rom, Path(self._folder.name))
        self.pool = ProcessPoolExecutor(
            workers, initializer=_open, initargs=(str(rom), self._folder.name)
        )

    def __enter__(self) -> Coach:
        return self

    def __exit__(self, *error: object) -> None:
        self.pool.shutdown(cancel_futures=True)
        self._folder.cleanup()

    def start(self, state: bytes) -> tuple[bytes, Turn]:
        """Go from a saved step to just before its battle's first decision."""
        self.battle.machine.load(state)
        if not self.battle.in_battle():
            raise ValueError("no battle has begun at this step")
        if isinstance(self.battle, DSBattle) and self.battle.party_size() != 1:
            raise ValueError("DS battles need exactly one Pokemon on our side")
        self.battle.quick()
        self.battle.settle()
        if isinstance(self.battle, Battle) and self.battle.double():
            raise ValueError("double battles are not supported")
        turn = self.battle.advance(remember=True)
        if turn.result or not self.battle.undecided:
            raise ValueError("choose a step from before the battle's first question")
        return self.battle.undecided, turn

    def share(self, state: bytes) -> bytes | Path:
        """A DS position is 20 MB, so workers read it from a file instead."""
        if len(state) < 2_000_000:
            return state
        path = Path(self._folder.name) / f"{hashlib.sha256(state).hexdigest()}.position"
        if not path.exists():
            path.write_bytes(state)
        return path

    def play(self, state: bytes, plans: list[Plan], fights: int) -> list[Odds]:
        state = self.share(state)
        jobs = [
            (state, plan, next(self.seeds)) for plan in plans for _ in range(fights)
        ]
        played = list(self.pool.map(_fight, jobs, chunksize=4))
        stuck = sum(fight.result == "stuck" for fight in played)
        if stuck:
            print(f"Warning: {stuck} fights got stuck, a fault here.", file=sys.stderr)
        odds = []
        for index, plan in enumerate(plans):
            group = played[index * fights : (index + 1) * fights]
            won = [fight for fight in group if fight.result == "won"]
            hp = sum(fight.hp for fight in won) / len(won) if won else 0.0
            rest = [fight for fight in group if fight.result != "won"]
            foe_hp = sum(fight.foe_hp for fight in rest) / len(rest) if rest else 0.0
            ended = sum(fight.result in ("lost", "draw") for fight in rest)
            odds.append(Odds(plan, len(group), len(won), hp, len(rest) - ended, foe_hp))
        return odds

    def search(
        self,
        state: bytes,
        moves: int,
        opening: int,
        first: int,
        final: int,
        report: Callable[[list[Odds]], None] = lambda odds: None,
        field: list[Plan | Policy] | None = None,
    ) -> tuple[list[list[Odds]], list[Odds]]:
        """Halve the field until three plans are left, doubling the fights each
        round, then judge those three on fresh battles only. Without a `field`, it is
        every plan with this many moves and this long an opening."""
        field = field or distinct_plans(moves, opening)
        rounds, fights = [], first
        while len(field) > FINALISTS:
            odds = sorted(self.play(state, field, fights), key=_rank, reverse=True)
            rounds.append(odds)
            report(odds)
            field = [entry.plan for entry in odds[: max(FINALISTS, len(field) // 2)]]
            fights *= 2
        finals = self.play(state, field, final)
        return rounds, sorted(finals, key=_rank, reverse=True)

    def usual_moves(
        self,
        state: bytes,
        turn: Turn,
        names: Names,
        fights: int,
        report: Callable[[list[Odds]], None] = lambda odds: None,
    ) -> list[tuple[int, ...]]:
        """The two most promising moves to repeat, for each of our Pokemon. Trying
        every combination for a whole team would take too long."""
        keep = [(0,)] * len(turn.team)
        order = sorted(range(len(turn.team)), key=lambda place: place != turn.place)
        for place in order:
            mon = turn.team[place]
            slots = [slot for slot, pp in enumerate(mon.pp) if pp]
            if not mon.hp or not slots:
                continue
            others = [slots[0] for slots in keep]
            lead = () if place == turn.place else ((place, None),)
            plans = [
                TeamPlan(lead, (*others[:place], slot, *others[place + 1 :]), names)
                for slot in slots
            ]
            odds = sorted(self.play(state, plans, fights), key=_rank, reverse=True)
            report(odds)
            keep[place] = tuple(entry.plan.usual[place] for entry in odds[:2])
        return keep

    def review(
        self,
        state: bytes,
        choices: Plan | Policy,
        then: Plan | Policy,
        fights: int,
        luck: int = 0,
    ) -> list[dict]:
        """Play `choices` once; at each turn rate every move, followed by `then`."""
        battle, story, before = self.battle, [], state
        battle.machine.load(state)
        battle.reseed(random.Random(f"review {luck}").getrandbits(32))
        if isinstance(battle, DSBattle):
            battle.machine.draw(True)
        turn = battle.advance()
        turns = 0
        for number in itertools.count():
            if turn.ask == "move" and turns == TURN_LIMIT:
                break
            turns += turn.ask == "move"
            slot = pick(choices, turn, number)
            if slot < STAY and not turn.me.pp[slot]:
                # The simulated fights end here too, and count as unfinished.
                name = battle.move_name(turn.me.moves[slot])
                message = f"{name} has no PP left at question {number + 1}"
                if not story:
                    raise ValueError(message)
                print(f"{message}, so the review stops there.")
                break
            slots = list(turn.choices())
            fixed = isinstance(then, tuple)
            plans = [(slot, *then) if fixed else First(slot, then) for slot in slots]
            odds = self.play(before, plans, fights)
            battle.machine.film()
            after = battle.use(slot, remember=True)
            film = battle.machine.cut()
            story.append(
                {
                    "turn": number + 1,
                    "hp": turn.me.hp,
                    "foe_hp": turn.foe_left,
                    "chose": slot,
                    "odds": dict(zip(slots, odds, strict=True)),
                    "result": after.result,
                    "before": turn,
                    "after": after,
                    "film": film,
                }
            )
            if after.result:
                break
            turn, before = after, battle.undecided
        return story


def _rank(odds: Odds) -> tuple[float, float, float]:
    """Plans that never win are ranked by how close they came."""
    return odds.rate, odds.average_hp, -odds.average_foe_hp


def fights_needed(plans: int, first: int, final: int) -> int:
    total = 0
    while plans > FINALISTS:
        total += plans * first
        plans, first = max(FINALISTS, plans // 2), first * 2
    return total + plans * final


def distinct_plans(moves: int, opening: int) -> list[Plan]:
    """Every plan with up to `opening` moves before the repeated one. Plans that
    only differ by spelling out the repetition are the same plan."""
    plans = set()
    for plan in itertools.product(range(moves), repeat=opening + 1):
        while len(plan) > 1 and plan[-1] == plan[-2]:
            plan = plan[:-1]
        plans.add(plan)
    return sorted(plans, key=lambda plan: (len(plan), plan))


def openings(turn: Turn, most: int) -> list[tuple[tuple[int, int | None], ...]]:
    """Every way to begin with at most so many moves and switches. Two switches in a
    row are left out: the second could have been the first."""
    out: list[tuple[tuple[int, int | None], ...]] = [()]
    grown = [((), turn.place)]
    for _ in range(most):
        longer = []
        for steps, place in grown:
            if not steps or steps[-1][1] is not None:
                longer += [
                    ((*steps, (other, None)), other)
                    for other, mon in enumerate(turn.team)
                    if mon.hp and other != place
                ]
            pp = turn.team[place].pp
            longer += [
                ((*steps, (place, slot)), place) for slot, left in enumerate(pp) if left
            ]
        out += [steps for steps, _ in longer]
        grown = longer
    return out


def team_plans(
    turn: Turn, names: Names, usual: list[tuple[int, ...]], opening: int
) -> list[TeamPlan]:
    """Every opening with every usual move, leaving out openings whose last move is
    the usual one anyway."""
    return [
        TeamPlan(steps, moves, names)
        for steps in openings(turn, opening)
        for moves in itertools.product(*usual)
        if not steps or steps[-1][1] != moves[steps[-1][0]]
    ]


def team_names(battle: Battle, turn: Turn) -> Names:
    """What to call our Pokemon and their moves. A second one of a kind gets a 2."""
    seen: dict[str, int] = {}
    names = []
    for mon in turn.team:
        name = battle.species_name(mon.species)
        seen[name] = seen.get(name, 0) + 1
        name += f" {seen[name]}" if seen[name] > 1 else ""
        names.append((name, tuple(battle.move_name(move) for move in mon.moves)))
    return tuple(names)


def list_moves(names: Names) -> str:
    return "; ".join(f"{name}: {', '.join(moves)}" for name, moves in names)


def answers(battle: Battle, turn: Turn, names: Names) -> dict[int, str]:
    """Every possible answer to the game's question, in words."""
    verb = "Send out" if turn.ask == "send" else "Switch to"
    return {
        choice: f"{verb} {names[choice - SWITCH][0]}"
        if choice >= SWITCH
        else f"Stay with {names[turn.place][0]}"
        if choice == STAY
        else battle.move_name(turn.me.moves[choice])
        for choice in turn.choices()
    }


def plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


class Script:
    """The answers that were given in a battle to review: the typed words in turn, then
    the last move again as long as it can be used, then `after`."""

    def __init__(
        self, text: str, battle: Battle, names: Names, after: Policy | None = None
    ) -> None:
        self.words, self.battle, self.names = text.split(), battle, names
        self.after, self.last = after, ""

    def choose(self, turn: Turn, number: int) -> int:
        short = {
            plain(words.removeprefix("Switch to ").removeprefix("Send out ")): choice
            for choice, words in answers(self.battle, turn, self.names).items()
        }
        if STAY in short.values():
            short["stay"] = STAY
        if self.words and plain(self.words[0]) in short:
            word = plain(self.words.pop(0))
            self.last = word if short[word] < STAY else ""
            return short[word]
        if turn.ask != "move":
            return turn.choices()[0]
        if self.words:
            raise ValueError(
                f"no answer {self.words[0]!r} to question {number + 1}; "
                f"choose from {', '.join(short)}"
            )
        return short[self.last] if self.last in short else self.after.choose(turn, 0)


def read_usual(text: str, turn: Turn, names: Names) -> TeamPlan:
    """A plan written as "Mudkip:WaterGun Wingull:Growl". Others use their first."""
    usual = [0] * len(names)
    for word in text.split():
        who, _, move = map(plain, word.partition(":"))
        place = next((i for i, (name, _) in enumerate(names) if plain(name) == who), -1)
        moves = [plain(name) for name in names[place][1]] if place >= 0 else []
        if move not in moves:
            raise ValueError(f"cannot read {word!r}; write a plan as Pokemon:Move")
        usual[place] = moves.index(move)
    return TeamPlan((), tuple(usual), names)


def describe(plan: Plan | Policy, known: list[str]) -> str:
    if not isinstance(plan, tuple):
        return str(plan)
    parts = []
    for slot, group in itertools.groupby(plan[:-1]):
        count = len(list(group))
        parts.append(known[slot] + (f" x{count}" if count > 1 else ""))
    last = known[plan[-1]]
    return f"{', '.join(parts)}, then {last}" if parts else f"{last} every turn"


def table(odds: list[Odds], known: list[str]) -> str:
    lines = [
        "| Plan | Won | Win rate (95% range) | Average HP left when won | Unfinished |",
        "|---|---|---|---|---|",
    ]
    for entry in odds:
        low, high = entry.interval
        lines.append(
            f"| {describe(entry.plan, known)} | {entry.wins}/{entry.fights} "
            f"| {entry.rate:.0%} ({low:.0%} to {high:.0%}) "
            f"| {entry.average_hp:.1f} | {entry.unfinished} |"
        )
    return "\n".join(lines)


def verdict(odds: list[Odds], known: list[str]) -> str:
    best = max(odds, key=_rank)
    if not best.wins:
        return "No plan won a single fight."
    if len(odds) == 1:
        return "Only one plan was possible."
    close = too_close(odds)
    if close:
        others = " or ".join(f'"{describe(entry.plan, known)}"' for entry in close)
        return (
            f'Too close to call: "{describe(best.plan, known)}" came first, but its '
            f"lead over {others} could be luck."
        )
    return f'"{describe(best.plan, known)}" won clearly more often than the others.'


def judge(
    chose: int, options: dict[int, Odds], known: list[str] | dict[int, str]
) -> str:
    """Was the chosen move a mistake, as far as these fights can tell?"""
    best = max(options.values(), key=_rank)
    if len(options) == 1:
        return "No other choice."
    if not best.wins:
        return "No move won any fight from here."
    mine = options.get(chose)
    if mine is None or mine is best:
        return "The best choice, or level with it."
    low, _ = difference(best, mine, math.comb(len(options), 2))
    if low <= 0:
        return "Too close to call."
    cost = best.rate - mine.rate
    better = next(slot for slot, odds in options.items() if odds is best)
    return f"{known[better]} was better, by about {cost * 100:.0f} points."


def read_plan(text: str, known: list[str]) -> Plan:
    slots = {plain(name): slot for slot, name in enumerate(known)}
    try:
        return tuple(slots[plain(word)] for word in text.split())
    except KeyError as error:
        raise ValueError(f"no move {error}; choose from {', '.join(slots)}") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rewind_tree.coach",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("task", choices=["plans", "review"])
    parser.add_argument("session")
    parser.add_argument("step", type=whole(0))
    parser.add_argument("moves", nargs="?", default="", help="for review")
    parser.add_argument("--then", default="", help="plan assumed after each choice")
    parser.add_argument(
        "--solution",
        type=Path,
        help="assume good play after each choice: a file from rewind_tree.solver",
    )
    parser.add_argument(
        "--opening", type=whole(0), help="moves before the repeated one"
    )
    parser.add_argument(
        "--first", type=whole(1), default=16, help="fights in round one"
    )
    parser.add_argument(
        "--fights",
        type=whole(1),
        help="per finalist (200), or per move and turn (100); fewer for DS games",
    )
    parser.add_argument("--luck", type=int, default=0, help="which run to review")
    parser.add_argument("--workers", type=worker_count, help="6, or 3 for DS games")
    parser.add_argument("--seed", type=whole(0), default=0)
    parser.add_argument("--page", type=new_file, help="write a review as a web page")
    parser.add_argument("--out", type=new_file, help="also write the results as JSON")
    args = parser.parse_args(argv)
    if args.task == "review" and not args.moves.strip():
        parser.error('review needs the moves that were played, such as "Growl Tackle"')
    folder = ROOT / "runs" / "play" / args.session
    try:
        with (folder / "log.jsonl").open(encoding="utf-8") as log:
            rom = Path(json.loads(log.readline())["rom"])
        saved_step = read_state(folder, args.step)
        with Coach(rom, args.workers, args.seed) as coach:
            state, turn = coach.start(saved_step)
            known = [coach.battle.move_name(move) for move in turn.me.moves]
            hp = f"Our HP {our_hp(turn)}, theirs {turn.foe_left}."
            names = team_names(coach.battle, turn) if is_team(turn) else ()
            moves = list_moves(names) if names else ", ".join(known)
            print(f"{hp} Moves: {moves}", flush=True)
            run = _plans if args.task == "plans" else _review
            saved = run(coach, state, known, args, turn, names)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(saved, indent=1), encoding="utf-8")
    return 0


def _plans(
    coach: Coach,
    state: bytes,
    known: list[str],
    args: argparse.Namespace,
    turn: Turn,
    names: Names,
) -> dict:
    slow = isinstance(coach.battle, DSBattle)
    opening, fights = args.opening, args.fights or (60 if slow else 200)
    if opening is None and names:
        opening = 1  # one of ours may have a single move and still open with a switch
    elif opening is None:  # the longest that keeps the field to 16 plans
        opening = 0 if len(known) == 1 else 3 if len(known) == 2 and not slow else 1
    numbers, field, first_odds = itertools.count(1), None, []
    if names:

        def report(odds: list[Odds]) -> None:
            first_odds.append(odds)
            print(f"\nWhich move to repeat\n{table(odds, known)}", flush=True)

        usual = coach.usual_moves(state, turn, names, args.first, report)
        field = team_plans(turn, names, usual, opening)
    count = len(field or distinct_plans(len(known), opening))
    total = fights_needed(count, args.first, fights)
    total += sum(entry.fights for odds in first_odds for entry in odds)
    print(f"{count} plans, {total:,} fights in all.", flush=True)
    rounds, finals = coach.search(
        state,
        len(known),
        opening,
        args.first,
        fights,
        lambda odds: print(
            f"\nRound {next(numbers)}\n{table(odds, known)}", flush=True
        ),
        field,
    )
    print(
        f"\nFinal, on new battles\n{table(finals, known)}\n\n{verdict(finals, known)}"
    )
    if any(entry.unfinished for entry in finals):
        print(
            "Unfinished fights ran out of PP, passed "
            f"{TURN_LIMIT} turns or got stuck. They count as not won."
        )

    def saved(odds: Odds) -> dict:
        return asdict(odds) | ({"plan": str(odds.plan)} if names else {})

    return {
        "moves": dict(names) or known,
        "rounds": [[saved(entry) for entry in odds] for odds in first_odds + rounds],
        "finals": [saved(entry) for entry in finals],
        "verdict": verdict(finals, known),
    }


def _review(
    coach: Coach,
    state: bytes,
    known: list[str],
    args: argparse.Namespace,
    turn: Turn,
    names: Names,
) -> dict:
    fights = args.fights or (30 if isinstance(coach.battle, DSBattle) else 100)
    choices = () if names else read_plan(args.moves, known)
    if args.solution:
        from .solver import read_solution  # which itself needs this module

        then = read_solution(args.solution, coach.battle.layout.name, turn)
    elif names and args.then:
        then = read_usual(args.then, turn, names)
    elif names:
        usual = coach.usual_moves(state, turn, names, args.first)
        field = team_plans(turn, names, usual, 0)
        then = coach.search(state, 0, 0, args.first, fights, field=field)[1][0].plan
    elif args.then:
        then = read_plan(args.then, known)
    else:
        singles = coach.play(state, [(slot,) for slot in range(len(known))], fights)
        then = max(singles, key=_rank).plan
    print(
        f"Chances assume {describe(then, known)} after each choice. "
        f"{fights} fights per move and turn; 95% ranges in brackets."
    )
    if names:
        choices = Script(args.moves, coach.battle, names, then)
    story = coach.review(state, choices, then, fights, args.luck)
    single, unit = known, "Question" if names else "Turn"
    for entry in story:
        before, parts = entry["before"], []
        known = answers(coach.battle, before, names) if names else single
        entry["known"] = known
        for slot, odds in entry["odds"].items():
            low, high = odds.interval
            part = f"{known[slot]} {odds.rate:.0%} ({low:.0%} to {high:.0%})"
            if odds.unfinished:
                part += f" with {odds.unfinished} unfinished"
            parts.append(part)
        entry["judgement"] = judge(entry["chose"], entry["odds"], known)
        print(
            f"{unit} {entry['turn']}: HP {_hp(before, names)} against "
            f"{entry['foe_hp']}. "
            f"{', '.join(parts)}. Chose {known[entry['chose']]}. {entry['judgement']}"
            + (f" {entry['result'].capitalize()}." if entry["result"] else "")
        )
    if args.page:
        from .fight_page import write_html  # which itself needs this module

        page = fight_data(coach.battle, story, known, then)
        print(f"Page: {write_html(page, args.page).resolve()}")
    for entry in story:
        entry["odds"] = {
            slot: {
                "wins": odds.wins,
                "fights": odds.fights,
                "unfinished": odds.unfinished,
            }
            for slot, odds in entry["odds"].items()
        }
        for key in ("before", "after", "film", "known"):
            del entry[key]
    return {
        "moves": dict(names) or single,
        "then": describe(then, known),
        "fights": fights,
        "turns": story,
    }


def _hp(turn: Turn, names: Names) -> str:
    if not names:
        return str(turn.me.hp)
    each = [f"{n} {mon.hp}" for (n, _), mon in zip(names, turn.team, strict=True)]
    return ", ".join(each)


def fight_data(
    battle: Battle | DSBattle, story: list[dict], known: list[str], then: Plan | Policy
) -> dict:
    """The fight in the form that `fight_page` draws. `known` is used where an entry
    of the story does not bring its own names for the choices."""

    def side(mon: Mon) -> dict:
        name = battle.species_name(mon.species)
        return {
            "name": name,
            "level": mon.level,
            "hp": mon.hp,
            "max_hp": mon.max_hp,
        }

    turns = []
    for entry in story:
        before, after = entry["before"], entry["after"]
        slots, names = list(entry["odds"]), entry.get("known", known)
        # What the assumed plan would play here, if it goes by the position alone.
        by_position = not isinstance(then, tuple) or len(then) == 1
        if isinstance(then, TeamPlan):
            by_position = not then.steps
        follows = pick(then, before, 0) if by_position else None
        turns.append(
            ({"follows": slots.index(follows)} if follows in slots else {})
            | {
                "turn": entry["turn"],
                "me": side(before.me) | team_hp(before),
                "foe": side(before.foe) | {"team_hp": before.foe_left},
                "options": [
                    {
                        "move": names[slot],
                        "pp": before.me.pp[slot] if slot < STAY else None,
                        "wins": odds.wins,
                        "fights": odds.fights,
                        "unfinished": odds.unfinished,
                        "low": odds.interval[0],
                        "high": odds.interval[1],
                    }
                    for slot, odds in entry["odds"].items()
                ],
                "chose": slots.index(entry["chose"]),
                "judgement": entry["judgement"],
                "events": team_events(before, after, battle.species_name)
                if is_team(before) or before.place != after.place
                else events(before, after),
                "pictures": pictures(entry["film"]),
            }
        )
    last = story[-1]["after"]
    return {
        "game": f"Pokemon {battle.layout.name}",
        "title": f"{turns[0]['me']['name']} against {turns[0]['foe']['name']}",
        "policy": describe(then, known),
        "solved": not isinstance(then, tuple | TeamPlan),
        "fights": turns[0]["options"][0]["fights"],
        "result": last.result or "unfinished",
        "turns": turns,
        "end": {
            "me": side(last.me) | team_hp(last),
            "foe": side(last.foe) | {"team_hp": last.foe_left},
            "pictures": [],
        },
    }


def events(before: Turn, after: Turn) -> list[str]:
    """What a turn did, as far as the numbers show."""
    gained = max(0, after.me.max_hp - before.me.max_hp)
    lost = before.me.hp - (after.me.hp - gained)
    hurt = before.foe_left - after.foe_left
    out = [f"We lost {lost} HP." if lost > 0 else "We lost no HP."]
    out.append(f"The foe lost {hurt} HP." if hurt > 0 else "The foe lost no HP.")
    if after.me.level > before.me.level:
        out.append(f"We grew to level {after.me.level}.")
    return out


def team_hp(turn: Turn) -> dict:
    return {"team_hp": our_hp(turn)} if len(turn.team) > 1 else {}


def team_events(before: Turn, after: Turn, name: Callable[[int], str]) -> list[str]:
    """The same for several Pokemon."""
    out = []
    for old, new in zip(before.team, after.team, strict=True):
        who, lost = name(new.species), old.hp - our_hp(_only(new), _only(old))
        if lost > 0:
            out.append(f"{who} lost {lost} HP{'' if new.hp else ' and fainted'}.")
        if new.level > old.level:
            out.append(f"{who} grew to level {new.level}.")
    out = out or ["We lost no HP."]
    if after.place != before.place:
        out.append(f"{name(after.me.species)} came in.")
    hurt = before.foe_left - after.foe_left
    out.append(f"The foe lost {hurt} HP." if hurt > 0 else "The foe lost no HP.")
    if after.foe_place != before.foe_place:
        verb = "is about to send out" if after.ask == "offer" else "sent out"
        out.append(f"The foe {verb} {name(after.foe.species)}.")
    return out


def _only(mon: Mon) -> Turn:
    return Turn(mon, mon)


def pictures(film: list[np.ndarray], most: int = 14) -> list[str]:
    """At most so many pictures, evenly spread, as data for a web page."""
    if len(film) > most:
        film = [film[round(i * (len(film) - 1) / (most - 1))] for i in range(most)]
    out = []
    for picture in film:
        file = io.BytesIO()
        Image.fromarray(picture).save(file, "PNG", optimize=True)
        out.append(
            "data:image/png;base64," + base64.b64encode(file.getvalue()).decode()
        )
    return out


if __name__ == "__main__":
    raise SystemExit(main())
