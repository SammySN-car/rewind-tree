/* How the ball, the players and their shots work in Pickleball: 1985 Edition, written once more from its
   ball.c, player.c and court.py (https://github.com/mercurious/nes-pickleball), so that the example
   player can try a shot in its head before it takes it. It was compared with the running game, frame by
   frame. Places are in dots, of which each has 256 parts here. Slots 0 and 1 are the near team, below
   the net, and 2 and 3 the far one. */

export const DROPS = 2, FLIES = 3, RALLY = 4, DEAD = 5;            // what the game does
export const NET = 136, FAR = 72, NEAR = 200, LINES = [156, 116], MIDDLE = 128;   // the lines of the court
export const [HARD, SOFT, LOB] = [0, 1, 2];
export const [NONE, OUT, NETTED, LET, SHORT, WRONG, SERVE, TWO, DOUBLE, KITCHEN, PASSED] = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12];
export const LAST = 9;   // the frame of a swing after which it is too late
const DOT = 256, OVER = 26 * DOT, HIGH = 9, FIRST = 3, SWING = 14;
export const left = y => 72 - (y - 72 >> 2), right = y => 184 + (y - 72 >> 2);

export const word = (ram, at) => ram[at] | ram[at + 1] << 8;
const signed = (ram, at) => word(ram, at) << 16 >> 16;
const trunc = Math.trunc;

export const newBall = () => ({x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0, bounces: 0, shots: 0, hitter: 255, right: 0, lets: 1,
  state: 0, why: 0, loser: 0});
export function readBall(ram, ball) {
  ball.x = word(ram, 0x1a);
  ball.y = word(ram, 0x1c);
  ball.z = signed(ram, 0x1e);
  ball.vx = signed(ram, 0x20);
  ball.vy = signed(ram, 0x22);
  ball.vz = signed(ram, 0x24);
  ball.bounces = ram[0x27];
  ball.shots = ram[0x28];
  ball.hitter = ram[0x29];
  ball.right = ram[0x2a];
  ball.state = ram[0x3b];
  ball.lets = ram[0x48f];
  ball.why = ball.loser = 0;
  return ball;
}
export const newPlayer = () => ({slot: 0, x: 0, y: 0, speed: 0, swings: 0, kind: 0, back: 0, after: 0});
export function readPlayer(ram, slot, one) {
  one.slot = slot;
  one.x = word(ram, 0x2b + 2 * slot);
  one.y = word(ram, 0x33 + 2 * slot);
  one.speed = signed(ram, 0x464 + 2 * slot);
  one.swings = ram[0x44c + slot];
  one.kind = ram[0x450 + slot];
  one.back = ram[0x454 + slot];
  one.after = ram[0x45c + slot];
  return one;
}

const end = (ball, why, loser) => Object.assign(ball, {state: DEAD, why, loser});

/* One frame of the ball. It is over with DEAD, and then `loser` is the team that lost. */
export function fly(ball) {
  if (ball.state === DROPS) {
    ball.z += ball.vz;
    ball.vz -= 20;
    if (ball.z <= 0) end(ball, SERVE, ball.hitter >> 1);
    return;
  }
  const was = ball.y, team = ball.hitter >> 1;
  ball.x += ball.vx;
  ball.y += ball.vy;
  ball.z = ball.z + ball.vz << 16 >> 16;   // above 128 dots it counts as below the ground, and comes down at once
  ball.vz -= 20;
  ball.vx -= ball.vx < 0 ? -(-ball.vx >> 7) : ball.vx >> 7;
  ball.vy -= ball.vy < 0 ? -(-ball.vy >> 7) : ball.vy >> 7;
  if (was < NET * DOT !== ball.y < NET * DOT) {
    if (ball.z < HIGH * DOT - 256) return end(ball, NETTED, team);
    if (ball.z < HIGH * DOT + 128) {
      ball.vy >>= 1;
      ball.vz = 160;
      if (ball.shots === 1 && ball.lets) return end(ball, LET, 0);
    }
  }
  if (ball.z <= 0 && ball.vz < 0) {
    ball.z = 0;
    ball.vz = -(ball.vz - (ball.vz >> 2) - (ball.vz >> 3));
    if (ball.vz < 64) ball.vz = 0;
    ball.vx -= ball.vx >> 3;
    ball.vy -= ball.vy >> 3;
    ball.bounces++;
    const x = ball.x >> 8, y = ball.y >> 8, side = y < NET ? 1 : 0;
    if (ball.bounces > 1) return end(ball, DOUBLE, side);
    if (side === team) return end(ball, NETTED, team);
    if (y < FAR || y > NEAR || x < left(y) || x > right(y)) return end(ball, OUT, team);
    if (ball.shots === 1) {
      if (side ? y >= LINES[1] : y <= LINES[0]) return end(ball, SHORT, team);
      if (ball.right ? x < MIDDLE : x > MIDDLE) return end(ball, WRONG, team);
      ball.state = RALLY;
    }
    return;
  }
  if (ball.y < 2 * DOT || ball.y > 236 * DOT || ball.x < 2 * DOT || ball.x > 252 * DOT)
    end(ball, ball.bounces ? PASSED : OUT, ball.bounces ? (ball.y < NET * DOT ? 1 : 0) : team);
}

export const isNear = slot => slot < 2;
export const inKitchen = ({slot, y}) => isNear(slot) ? y >> 8 <= LINES[0] : y >> 8 >= LINES[1];

/* How far the ball is in front of a player, or null if it is out of reach. */
export function lead({slot, x, y}, ball) {
  const near = isNear(slot);
  if (ball.z >= OVER || near !== ball.y >= NET * DOT + (near ? 1 : 0) || ball.hitter >> 1 === slot >> 1) return null;
  const across = ball.x - x >> 8, along = ball.y - y >> 8, ahead = near ? -along : along;
  return across < -18 || across > 18 || ahead < -6 || ahead > 14 ? null : ahead;
}

/* Somebody at a pad hits the ball. */
export function hit(one, ball) {
  const {slot, kind} = one, near = isNear(slot), volley = !ball.bounces;
  if ((ball.shots === 1 || ball.shots === 2) && volley) return end(ball, TWO, slot >> 1);
  if (volley && inKitchen(one)) return end(ball, KITCHEN, slot >> 1);
  const z = Math.max(ball.z, 2 * DOT), d = Math.max(4, near ? one.y - NET * DOT >> 8 : NET * DOT - one.y >> 8);
  let [speed, deep] = kind === HARD ? [ball.z >= 14 * DOT ? 832 : 704, 52] : kind === LOB ? [282, 56]
    : d <= 26 ? [230, 12] : [358, 14];
  let time = 0;
  for (let tries = 0; tries < 4; tries++) {
    time = Math.min(120, Math.max(4, trunc((d + deep) * DOT / speed)));
    const there = trunc(d * DOT / speed) & 255;
    ball.vz = 10 * time - trunc(z / time);
    if ((z >> 8) + ((ball.vz >> 4) * there >> 4) - ((there * there >> 4) * 5 >> 3) >= HIGH + 2 || speed <= 160) break;
    speed -= kind === HARD ? 128 : 48;
  }
  speed += (speed >> 3) * time >> 6;
  const ahead = near ? one.y - ball.y >> 8 : ball.y - one.y >> 8, aim = Math.max(-10, Math.min(10, 4 - ahead));
  let across = trunc(aim * speed / 32);
  if (one.back) across = -across;
  if (!near) across = -across;
  ball.vx = across + trunc(trunc((MIDDLE * DOT - ball.x << 16 >> 16) / time) / 2);
  ball.vy = near ? -speed : speed;
  ball.z = Math.max(ball.z, 2 * DOT);
  ball.bounces = 0;
  ball.hitter = slot;
  ball.shots++;
}

/* One frame of somebody at a pad. `swing` is the kind of a shot that begins now, or -1. */
export function act(one, dx, dy, swing, ball) {
  const {slot} = one, near = isNear(slot);
  let speed = one.speed + (one.speed * ((one.y >> 8) - LINES[1]) >> 8);
  if (one.after) one.after--;
  if (one.swings) speed >>= 1;
  one.x = Math.min(236 * DOT, Math.max(20 * DOT, one.x + dx * speed));
  one.y = Math.min((near ? 226 : NET - 6) * DOT, Math.max((near ? NET + 6 : 46) * DOT, one.y + dy * speed));
  if (one.swings) {
    one.swings++;
    if (one.swings >= FIRST && one.swings <= LAST && lead(one, ball) !== null) {
      const volley = !ball.bounces;
      hit(one, ball);
      if (ball.state === DEAD) return;
      one.after = volley ? 12 : 0;
      one.swings = LAST + 1;
    }
    if (one.swings > SWING) one.swings = 0;
  } else if (swing >= 0) {
    one.swings = 1;
    one.kind = swing;
    one.back = near ? +(ball.x < one.x) : +(ball.x > one.x);
  }
}
