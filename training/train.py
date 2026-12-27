"""Teach an AI to play one game, with or against somebody.

    python training/train.py <game>

It learns by playing with itself (proximal policy optimisation). In most rounds the
newest version plays on both sides. In the others one side is an older version, by
chance: then an opponent cannot get used to a single style, and a teammate learns to
play with others who are worse. `env.mjs` runs the machines, and what is seen of them is
in `web/play/partners/<game>.json`.

Everything goes to `runs/partner/<game>/`: `last.pt` to go on from, `log.jsonl`, and a
network for the page after each `--save` million steps.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from collections import deque
from pathlib import Path

import numpy as np
import torch
from torch import nn

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


class Machines:
    """Several `env.mjs`, each with some machines, as one."""

    def __init__(self, game: str, programs: int, each: int, most: int, seed: int):
        self.count = programs * each
        self.each = each
        self.programs = [
            subprocess.Popen(
                [
                    "node",
                    HERE / "env.mjs",
                    game,
                    str(each),
                    str(seed + 977 * i),
                    str(most),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                bufsize=0,
            )
            for i in range(programs)
        ]
        for program in self.programs:
            self.shape = json.loads(self._read(program, 1024))
        self.size, self.actions = self.shape["size"], self.shape["actions"]
        self.teacher = self.shape.pop("teacher")

    @staticmethod
    def _read(program: subprocess.Popen, length: int) -> bytearray:
        data = bytearray(length)
        view, at = memoryview(data), 0
        while at < length:
            got = program.stdout.readinto(view[at:])
            if not got:
                raise RuntimeError("a program with machines has stopped")
            at += got
        return data

    def see(self) -> list[np.ndarray]:
        n, parts = self.each, []
        length = 4 * (2 * n * self.size + 2 * n + 5 * n + 2 * n)
        for program in self.programs:
            data = np.frombuffer(self._read(program, length), np.float32)
            first = 2 * n * self.size
            seen, rewards, ends, taught = np.split(
                data, [first, first + 2 * n, first + 7 * n]
            )
            parts.append(
                (
                    seen.reshape(n, 2, self.size),
                    rewards.reshape(n, 2),
                    ends.reshape(n, 5),
                    taught.reshape(n, 2),
                )
            )
        return [np.concatenate(part) for part in zip(*parts, strict=True)]

    def act(self, actions: np.ndarray) -> None:
        for i, program in enumerate(self.programs):
            part = actions[i * self.each : (i + 1) * self.each]
            program.stdin.write(part.astype(np.uint8).tobytes())

    def close(self) -> None:
        for program in self.programs:
            program.stdin.close()
            program.wait(20)


def layers(*sizes: int, last: float) -> nn.Sequential:
    parts: list[nn.Module] = []
    for i, (a, b) in enumerate(zip(sizes, sizes[1:], strict=False)):
        layer = nn.Linear(a, b)
        final = i == len(sizes) - 2
        nn.init.orthogonal_(layer.weight, last if final else 2**0.5)
        nn.init.zeros_(layer.bias)
        parts += [layer] if final else [layer, nn.ReLU()]
    return nn.Sequential(*parts)


class Eyes(nn.Module):
    """Puts together what is seen. Of many things each goes through the same layers, and
    the largest numbers of all of them go on. See `Network` in partner.js."""

    def __init__(self, shape: dict):
        super().__init__()
        self.flat, self.groups = shape["flat"], shape["groups"]
        self.each = nn.ModuleList(
            nn.Sequential(*layers(one["width"], *shape["each"], last=2**0.5), nn.ReLU())
            for one in self.groups
        )
        self.width = self.flat + len(self.groups) * shape["each"][-1]

    def forward(self, seen: torch.Tensor) -> torch.Tensor:
        parts, at = [seen[..., : self.flat]], self.flat
        for one, each in zip(self.groups, self.each, strict=True):
            size = one["count"] * one["width"]
            things = seen[..., at : at + size].unflatten(-1, (one["count"], -1))
            parts.append((each(things) * things[..., :1]).amax(-2))
            at += size
        return torch.cat(parts, -1)


class Player(nn.Module):
    """`actor` is what the page gets. `critic` guesses how the round goes on."""

    def __init__(self, shape: dict):
        super().__init__()
        eyes, more = Eyes(shape), Eyes(shape)
        self.actor = nn.Sequential(
            eyes, layers(eyes.width, *shape["layers"], shape["actions"], last=0.01)
        )
        wide = [2 * one for one in shape["layers"]]
        self.critic = nn.Sequential(more, layers(more.width, *wide, 1, last=1.0))

    def value(self, seen: torch.Tensor) -> torch.Tensor:
        return self.critic(seen).squeeze(-1)


def pick(logits: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
    """An action by chance, and the logarithm of its chance."""
    chances = logits.log_softmax(-1)
    noise = -torch.empty_like(logits).exponential_().log()
    did = (chances + noise).argmax(-1)
    return did, chances.gather(-1, did.unsqueeze(-1)).squeeze(-1)


class Notebook:
    """What was seen lately and what the teacher would do then, to learn it again."""

    def __init__(self, room: int, size: int, device: torch.device):
        self.seen = torch.zeros(room, size, dtype=torch.half, device=device)
        self.taught = torch.zeros(room, dtype=torch.long, device=device)
        self.room, self.count, self.at = room, 0, 0

    def add(self, seen: torch.Tensor, taught: torch.Tensor) -> None:
        known = taught >= 0
        seen, taught = seen[known], taught[known]
        places = (self.at + torch.arange(len(seen), device=seen.device)) % self.room
        self.seen[places], self.taught[places] = seen.half(), taught
        self.at = (self.at + len(seen)) % self.room
        self.count = min(self.room, self.count + len(seen))

    def some(self, many: int) -> tuple[torch.Tensor, torch.Tensor]:
        places = torch.randint(self.count, (many,), device=self.seen.device)
        return self.seen[places].float(), self.taught[places]


def for_the_page(player: Player, path: Path) -> None:
    """The weights as numbers of 16 bits, by layers: see `Network` in partner.js."""
    parts = []
    for layer in player.actor.modules():
        if isinstance(layer, nn.Linear):
            parts += [layer.weight.T.contiguous().flatten(), layer.bias]
    data = torch.cat(parts).detach().cpu().numpy().astype("<f2")
    path.write_bytes(data.tobytes())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game")
    parser.add_argument("--programs", type=int, default=5)
    parser.add_argument("--each", type=int, default=24)
    parser.add_argument(
        "--steps", type=float, default=100, help="millions, of all players"
    )
    parser.add_argument("--rollout", type=int, default=64)
    parser.add_argument("--rate", type=float, default=3e-4)
    parser.add_argument("--gamma", type=float, default=0.995)
    parser.add_argument(
        "--back", type=float, default=0.95, help="how far gains reach back (lambda)"
    )
    parser.add_argument("--entropy", type=float, default=0.01)
    parser.add_argument("--older", type=float, default=0.3, help="part of the rounds")
    parser.add_argument(
        "--taught", type=float, default=0, help="millions of steps with a teacher"
    )
    parser.add_argument(
        "--school",
        type=float,
        default=0,
        help="millions of steps at first that only teach it to do as the teacher does",
    )
    parser.add_argument(
        "--others",
        type=float,
        default=0,
        help="part of the rounds with somebody idle or with the teacher",
    )
    parser.add_argument(
        "--again", type=int, default=30, help="lessons from its notes after each turn"
    )
    parser.add_argument("--seconds", type=int, default=90, help="the longest round")
    parser.add_argument("--save", type=float, default=5, help="millions of steps")
    parser.add_argument("--minutes", type=float, default=0, help="stop after this time")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--fresh", action="store_true", help="forget what was learned")
    parser.add_argument("--name", help="another folder than that of the game")
    o = parser.parse_args()

    torch.manual_seed(o.seed)
    rng = np.random.default_rng(o.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    out = ROOT / "runs" / "partner" / (o.name or o.game)
    out.mkdir(parents=True, exist_ok=True)
    skip = json.loads((ROOT / f"web/play/partners/{o.game}.json").read_text("utf-8"))[
        "skip"
    ]
    machines = Machines(o.game, o.programs, o.each, o.seconds * 60 // skip, o.seed)
    n, size, actions = machines.count, machines.size, machines.actions
    player = Player(machines.shape).to(device)
    best = torch.optim.Adam(player.parameters(), lr=o.rate, eps=1e-5)
    done = 0
    pool: list[dict] = []
    if (out / "last.pt").exists() and not o.fresh:
        kept = torch.load(out / "last.pt", map_location=device, weights_only=True)
        player.load_state_dict(kept["player"])
        best.load_state_dict(kept["best"])
        done, pool = kept["steps"], kept["pool"]
    older = [Player(machines.shape).to(device).requires_grad_(False) for _ in range(2)]
    print(f"{n} machines, {size} numbers, {actions} actions, on {device}", flush=True)

    def change_older() -> None:
        for one in older:
            if pool:
                # The newer half more often.
                at = int(len(pool) * (1 - rng.random() ** 1.5 * 0.999))
                one.actor.load_state_dict(pool[min(at, len(pool) - 1)])
            else:
                one.actor.load_state_dict(player.actor.state_dict())

    def remember() -> None:
        pool.append(
            {k: v.detach().clone() for k, v in player.actor.state_dict().items()}
        )
        if len(pool) > 60:  # keep some of every age
            del pool[int(rng.integers(1, len(pool) - 10))]

    if not pool:
        remember()
    change_older()
    # Which side an older version plays in each machine, or -1, and which one.
    IDLE, TEACHER = len(older), len(older) + 1

    def somebody(count: int) -> tuple[np.ndarray, np.ndarray]:
        chance = rng.random(count)
        which = rng.integers(0, len(older), count)
        strangers = rng.integers(IDLE, TEACHER + bool(machines.teacher), count)
        which = np.where(chance < o.others, strangers, which)
        there = chance < o.others + o.older
        return np.where(there, rng.integers(0, 2, count), -1), which

    side, who = somebody(n)
    notes = Notebook(1_200_000, size, device) if done < o.school * 1e6 else None
    T, total = o.rollout, int(o.steps * 1e6)
    seen_ = torch.zeros(T, n, 2, size, device=device)
    did_ = torch.zeros(T, n, 2, dtype=torch.long, device=device)
    chance_, reward_, value_ = (torch.zeros(T, n, 2, device=device) for _ in range(3))
    taught_ = torch.zeros(T, n, 2, dtype=torch.long, device=device)
    over_, mine_ = torch.zeros(T, n, device=device), torch.zeros(T, n, 2, device=device)
    against: deque = deque(maxlen=400)  # how rounds with an older version went
    rounds: deque = deque(maxlen=400)
    begun, began_at = time.time(), done
    next_save, next_pool = done + o.save * 1e6, done + 1e6
    seen, _, _, taught = machines.see()
    seen = torch.from_numpy(seen).to(device)
    turn = 0
    while done < total and not (o.minutes and time.time() - begun > 60 * o.minutes):
        turn += 1
        for group in best.param_groups:
            group["lr"] = o.rate * max(0.1, 1 - done / total)
        with torch.no_grad():
            for t in range(T):
                did, chance = pick(player.actor(seen))
                for k, one in enumerate(older):
                    where = np.nonzero((side >= 0) & (who == k))[0]
                    if len(where):
                        at = torch.from_numpy(where).to(device)
                        s = torch.from_numpy(side[where]).to(device)
                        did[at, s] = pick(one.actor(seen[at, s]))[0]
                advice = torch.from_numpy(taught.astype(np.int64)).to(device)
                taught_[t] = advice
                for k in (IDLE, TEACHER):
                    where = np.nonzero((side >= 0) & (who == k))[0]
                    if len(where):
                        at = torch.from_numpy(where).to(device)
                        s = torch.from_numpy(side[where]).to(device)
                        did[at, s] = 0 if k == IDLE else advice[at, s].clamp(min=0)
                mine = torch.ones(n, 2, device=device)
                at = np.nonzero(side >= 0)[0]
                mine[torch.from_numpy(at), torch.from_numpy(side[at])] = 0
                seen_[t], did_[t], mine_[t] = seen, did, mine
                chance_[t], value_[t] = chance, player.value(seen)
                machines.act(did.cpu().numpy())
                now, reward, ends, taught = machines.see()
                seen = torch.from_numpy(now).to(device)
                reward_[t] = torch.from_numpy(reward.copy()).to(device)
                over = ends[:, 0]
                over_[t] = torch.from_numpy((over > 0).astype(np.float32)).to(device)
                for i in np.nonzero(over == 2)[0]:
                    # It was only cut short: what would have come counts.
                    reward_[t, i] += o.gamma * value_[t, i]
                for i in np.nonzero(over)[0]:
                    a, b = ends[i, 1:3]
                    rounds.append(ends[i].copy())
                    if side[i] >= 0 and who[i] < IDLE:
                        won = np.sign(a - b) * (1 if side[i] == 1 else -1)
                        against.append(won)
                    side[i], who[i] = (one[0] for one in somebody(1))
            last = player.value(seen)
            gain = torch.zeros(n, 2, device=device)
            gains = torch.zeros(T, n, 2, device=device)
            for t in reversed(range(T)):
                goes_on = (1 - over_[t]).unsqueeze(-1)
                after = last if t == T - 1 else value_[t + 1]
                surprise = reward_[t] + o.gamma * after * goes_on - value_[t]
                gains[t] = gain = surprise + o.gamma * o.back * goes_on * gain
            aims = gains + value_
        done += T * n * 2
        flat = mine_.reshape(-1).nonzero().squeeze(-1)
        all_seen, all_did = seen_.reshape(-1, size), did_.reshape(-1)
        all_taught = taught_.reshape(-1)
        # At school only the teacher matters, and then less and less.
        school = done < o.school * 1e6
        after = (done - o.school * 1e6) / (o.taught * 1e6) if o.taught else 1
        lesson = 1.0 if school else max(0.0, 1 - after)
        if notes and not school:
            notes = None
        if notes:
            notes.add(all_seen, all_taught)
        all_chance, all_gain, all_aim = (
            chance_.reshape(-1),
            gains.reshape(-1),
            aims.reshape(-1),
        )
        changes = []
        for _ in range(3):
            for part in flat[torch.randperm(len(flat), device=device)].split(4096):
                if len(part) < 64:  # a rest, too small to compare its gains
                    continue
                chances = player.actor(all_seen[part]).log_softmax(-1)
                chance = chances.gather(-1, all_did[part].unsqueeze(-1)).squeeze(-1)
                ratio = (chance - all_chance[part]).exp()
                g = all_gain[part]
                g = (g - g.mean()) / (g.std() + 1e-8)
                act = -torch.min(ratio * g, ratio.clamp(0.8, 1.2) * g).mean()
                guess = (
                    0.5 * (player.value(all_seen[part]) - all_aim[part]).pow(2).mean()
                )
                spread = -(chances.exp() * chances).sum(-1).mean()
                loss = 0.5 * guess
                if not school:
                    loss = loss + act - o.entropy * spread
                if lesson:
                    advice = all_taught[part]
                    known = (advice >= 0).float()
                    likely = chances.gather(-1, advice.clamp(min=0).unsqueeze(-1))
                    loss = loss - lesson * (likely.squeeze(-1) * known).mean()
                best.zero_grad(set_to_none=True)
                loss.backward()
                nn.utils.clip_grad_norm_(player.parameters(), 0.5)
                best.step()
                changes.append(torch.stack((guess, spread)).detach())
        for _ in range(o.again if notes else 0):
            some, advice = notes.some(4096)
            loss = nn.functional.cross_entropy(player.actor(some), advice)
            best.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(player.parameters(), 0.5)
            best.step()
        if done >= next_pool:
            next_pool = done + max(1e6, done * 0.03)
            remember()
        change_older()
        late = o.minutes and time.time() - begun > 60 * o.minutes
        if done >= next_save or done >= total or late:
            next_save = done + o.save * 1e6
            torch.save(
                {
                    "player": player.state_dict(),
                    "best": best.state_dict(),
                    "steps": done,
                    "pool": pool,
                },
                out / "last.pt",
            )
            for_the_page(player, out / f"{done // 1_000_000:04d}.bin")
        if turn % 10 == 0:
            guess, spread = torch.stack(changes).mean(0).tolist()
            line = {
                "millions": round(done / 1e6, 2),
                "minutes": round((time.time() - begun) / 60, 1),
                "a second": round((done - began_at) / (time.time() - begun)),
                "against older": round(float(np.mean(against)), 3) if against else None,
                "a round": [round(float(x), 2) for x in np.mean(rounds, axis=0)]
                if rounds
                else None,
                "guess": round(float(guess), 4),
                "spread": round(float(spread), 3),
            }
            with (out / "log.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps(line) + "\n")
            print(json.dumps(line), flush=True)
    machines.close()


if __name__ == "__main__":
    main()
