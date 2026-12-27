/* How cars and the ball move in Mega KharBal Deluxe, written once more from its engine.mjs
   (https://github.com/Jan-Sikusi/mega-kharbal-deluxe), so that the example player can try a shot in its
   head before it takes it. It was compared with the running game, frame by frame. Speeds are in
   quarters of a dot. Walls that cars drive up, turns in the air and other cars are left out. */

export const CARS = [0x8000, 0x8020, 0x8300, 0x8320], BALL = 0x8040, DRAG = 0x80b6;
export const UP = 1, DOWN = 2, LEFT = 4, RIGHT = 8, BOOST = 16, JUMP = 32;
export const CEILING = 252, TANK = 138, GOAL = [-2, 226], CROSSBAR = 108;
const DRAGS = [0, 11, 7, 3];

export const word = (ram, at) => (ram[at] | ram[at + 1] << 8) << 16 >> 16;
const cut = (value, low, high) => value < low ? low : value > high ? high : value;

const IN_CAR = {x: 0, y: 2, z: 4, v: 6, prev: 8, fuel: 12, dir: 18, vx: 0x200, vy: 0x202, fx: 0x204, fy: 0x206, fz: 0x208,
  spent: 0x210, pitch: 0x218, held: 0x21e};
const IN_BALL = {x: 0, y: 2, z: 4, vx: 6, vy: 8, vz: 10, fx: 16, fy: 18, fz: 20};
export const newCar = () => ({...IN_CAR, surface: 0, falls: 0, fire: 0});
export const newBall = () => ({...IN_BALL, clock: 0, falls: 0, drag: 0, hit: 0});
export function readCar(ram, which, car) {
  const at = CARS[which];
  for (const name in IN_CAR) car[name] = word(ram, at + IN_CAR[name]);
  car.surface = word(ram, 0x8c00 + 8 * which);
  car.falls = word(ram, 0x8c46 + 8 * which);
  car.fire = 0;
  return car;
}
export function readBall(ram, ball) {
  for (const name in IN_BALL) ball[name] = word(ram, BALL + IN_BALL[name]);
  ball.clock = word(ram, 0x80b8);
  ball.falls = word(ram, 0x8c36);
  ball.drag = DRAGS[word(ram, DRAG)] ?? 0;
  ball.hit = 0;
  return ball;
}

/* The four corners are round: whoever is outside is put back, and loses what leads out. */
function corner(one, r, twice) {
  let dx = one.x - 160, dy = one.y - 112;
  if (dx < 0) { if ((dx += 796) >= 0) return; } else if ((dx -= 796) <= 0) return;
  if (dy < 0) { if ((dy += 240) >= 0) return; } else if ((dy -= 240) <= 0) return;
  const error = dx * dx + dy * dy - r * r;
  if (error <= 0) return;
  one.x -= Math.trunc((error + 2 * r) * dx / (2 * r * r));
  one.y -= Math.trunc((error + 2 * r) * dy / (2 * r * r));
  const dot = dx * one.vx + dy * one.vy;
  if (dot <= 0) return;
  one.vx -= Math.trunc(twice * dot * dx / (r * r));
  one.vy -= Math.trunc(twice * dot * dy / (r * r));
}

/* The second jump throws a ball that is just ahead of the car, unless that is the wrong way. */
function flick(car, ball, way) {
  const dx = ball.x - car.x, dy = ball.y - car.y, dz = ball.z - car.z;
  if (dz < -8 || dz > 23 || Math.abs(dx) > 22 || Math.abs(dy) > 19) return;
  if (dx < -4 && way & RIGHT || dx > 4 && way & LEFT || dy < -4 && way & DOWN || dy > 4 && way & UP) return;
  ball.vz = 26;
  ball.clock = 0;
  ball.hit = 1;
  if (way & 12) ball.vx = (way & RIGHT ? 1 : -1) * (way & 3 ? 23 : 32);
  if (way & 3) ball.vy = (way & DOWN ? 1 : -1) * (way & 12 ? 23 : 32);
  car.dir = way;
}

/* One frame of a car with these buttons. */
export function drive(car, pad, ball) {
  car.fire = 0;
  const flies = car.z !== 0, way = pad & 15;
  if (!flies && way) car.dir = way;
  if (pad & JUMP && !(car.prev & JUMP)) {
    if (!car.z) {
      car.v = 18;
      car.held = way;
    } else if (!car.spent) {
      car.spent = 1;
      if (!way) car.v = 16;
      else {
        if (ball) flick(car, ball, way);
        car.v = 6;
        car.vx = (pad & RIGHT ? 1 : pad & LEFT ? -1 : 0) * (pad & 3 ? 15 : 21);
        car.vy = (pad & DOWN ? 1 : pad & UP ? -1 : 0) * (pad & 12 ? 15 : 21);
      }
    }
  }
  if (pad & BOOST && car.fuel) {
    car.fire = 1;
    car.fuel--;
    if (car.z) {
      const climb = cut(8 * car.pitch, -18, 16);
      let more = cut(climb - car.v, -4, 4);
      if (!climb) more = cut(more, -3, 4);
      car.v += more;
    }
  }
  if (!car.fire && !(pad & BOOST) && !car.z && !car.v) car.fuel = Math.min(TANK, car.fuel + 3);
  const thrust = car.dir, push = (v, neg, pos, slant) => {
    let target = 0, most = 1;
    if (!flies && way || car.fire) {
      most = 2;
      const d = (thrust & pos ? 1 : 0) - (thrust & neg ? 1 : 0);
      if (d) {
        target = d * (thrust & slant ? 11 : 16);
        if (car.fire) {
          most = 4;
          target = d * (thrust & slant ? 18 : 26);
          if (car.pitch) {
            const steep = Math.abs(car.pitch) === 2;
            most = steep ? 2 : 3;
            target -= d * (steep ? 10 : 3);
          }
        }
      }
    }
    if (car.z) {
      if (!car.fire) target = v;
      else most = target ? 3 : 4;
    }
    return v + cut(target - v, -most, most);
  };
  car.vx = push(car.vx, LEFT, RIGHT, 3);
  car.fx += car.vx; car.x += car.fx >> 2; car.fx &= 3;
  car.vy = push(car.vy, UP, DOWN, 12);
  car.fy += car.vy; car.y += car.fy >> 2; car.fy &= 3;
  car.x = cut(car.x, -716, 1036);
  car.y = cut(car.y, -208, 432);
  if (car.z || car.v) {
    car.fz += car.v; car.z += car.fz >> 2; car.fz &= 3;
    if (!car.fire && ++car.falls < 8) car.v--;
    else if (!car.fire) car.falls = 0;
    if (car.z >= CEILING) {
      car.z = CEILING;
      car.fz = 0;
      if (car.v > 0) car.v = -(car.v >> 1);
      if (car.v > -4) car.v = -4;
    }
    if (car.z <= 0) car.z = car.v = car.fz = car.pitch = car.spent = car.held = 0;
  }
  corner(car, 80, 1);
  car.prev = pad;
}

/* One frame of the ball by itself. */
export function roll(ball) {
  ball.fx += ball.vx; ball.x += ball.fx >> 2; ball.fx &= 3;
  ball.fy += ball.vy; ball.y += ball.fy >> 2; ball.fy &= 3;
  if (ball.drag && !ball.z && !ball.vz && ++ball.clock >= ball.drag) {
    ball.clock = 0;
    const {vx, vy} = ball;
    ball.vx -= vx > 16 ? 2 : vx > 0 ? 1 : vx < -16 ? -2 : vx < 0 ? -1 : 0;
    ball.vy -= vy > 16 ? 2 : vy > 0 ? 1 : vy < -16 ? -2 : vy < 0 ? -1 : 0;
  }
  ball.fz += ball.vz; ball.z += ball.fz >> 2; ball.fz &= 3;
  if (ball.z > CEILING) {
    ball.z = CEILING;
    ball.vz = -ball.vz;
  }
  if (ball.z <= 0) {
    ball.z = ball.fz = 0;
    ball.vz = ball.vz > -6 ? 0 : -ball.vz >> 1;
  } else if (++ball.falls < 3) ball.vz--;
  else ball.falls = 0;
}

/* The ball at the walls. Returns 1 for a goal on the right, -1 for one on the left. */
export function bounce(ball) {
  corner(ball, 72, 2);
  const bank = (v, sign) => {
    if (ball.z > 12 || v * sign < 4) return -v;
    if (v * sign > ball.vz) ball.vz = cut(v * sign, 0, 36);
    return 0;
  };
  if (ball.y < -204) [ball.y, ball.vy] = [-204, bank(ball.vy, -1)];
  if (ball.y > 428) [ball.y, ball.vy] = [428, bank(ball.vy, 1)];
  const side = ball.x > 1028 ? 1 : ball.x < -708 ? -1 : 0;
  if (!side) return 0;
  if (ball.y >= GOAL[0] && ball.y <= GOAL[1] && ball.z <= CROSSBAR) return side;
  ball.vx = bank(ball.vx, side);
  ball.x = side > 0 ? 1028 : -708;
  return 0;
}

/* A car touches the ball. A car is as heavy as three balls. */
export function strike(car, ball) {
  let high = Math.abs(ball.z - car.z), reach = 0;
  if (high >= 20) return;
  if (high >= 15) {
    if (!car.z || !ball.z && car.v <= 0) return;
    reach = 1;
  }
  high -= 15;
  const dx = Math.abs(ball.x - car.x) - 19, dy = Math.abs(ball.y - car.y) - 16;
  if (dx >= 0 || dy >= 0) return;
  const along = () => {
    ball.vx = cut(ball.vx + (car.vx >> 1), -28, 28);
    ball.vy = cut(ball.vy + (car.vy >> 1), -28, 28);
  };
  if (!reach && ball.z < car.z && ball.z && high >= dx && high >= dy) {
    ball.z = cut(car.z - 15, 0, CEILING);
    ball.fz = 0;
    const apart = ball.vz - car.v;
    if (apart <= 0) return;
    const half = apart >> 1;
    car.v += half;
    ball.vz = cut(ball.vz - apart - half, -36, 0);
    ball.hit = 1;
    return along();
  }
  if (!reach && ball.z > car.z && high >= dx && high >= dy) {
    ball.z = car.z + 15;
    ball.fz = 0;
    if (ball.z > CEILING) {
      [ball.z, car.z, car.v, car.fz, ball.vz] = [CEILING, CEILING - 15, 0, 0, 0];
      return;
    }
    const apart = car.v - ball.vz;
    if (apart <= 0) return;
    const half = apart >> 1;
    car.v -= half;
    ball.vz = cut(ball.vz + apart + half, 0, 36);
    ball.clock = 0;
    ball.hit = 1;
    return along();
  }
  const flat = dx >= dy;   // which way is the shorter one out
  const [r, low, most] = flat ? [19, -716, 1036] : [16, -208, 432];
  const [a, b] = flat ? [car.x, ball.x] : [car.y, ball.y];
  const sign = b >= a ? r : -r;
  let [av, bv, bo] = flat ? [car.vx, ball.vx, ball.vy] : [car.vy, ball.vy, ball.vx];
  const ao = flat ? car.vy : car.vx, off = flat ? ball.y - car.y : ball.x - car.x;
  let hit = av - bv;
  if (reach && (sign > 0 ? hit <= 0 : hit >= 0)) return;
  const place = cut(b - sign, low, most);
  if (flat) [car.x, ball.x, car.fx, ball.fx] = [place, place + sign, 0, 0];
  else [car.y, ball.y, car.fy, ball.fy] = [place, place + sign, 0, 0];
  if (sign >= 0 ? hit <= 0 : hit >= 0) return;
  ball.clock = 0;
  ball.hit = 1;
  const hard = Math.abs(hit);
  if (!car.fire && !car.spent && !ball.z && !ball.vz && car.z <= 9 && car.z >= 1 && car.v >= 14 && hard <= 18) {
    if (flat) [ball.vx, ball.vy] = [av, ao];
    else [ball.vy, ball.vx] = [av, ao];
    ball.vz = 29;
    return;
  }
  const half = hit >> 1;
  av -= half;
  bv = cut(bv + hit + half, -28, 28);
  bo = cut(bo + off, -24, 24);
  if (!car.z && !ball.z && car.fire && hard >= 8) ball.vz = 18;
  const above = ball.z - car.z;
  if (above >= 7) {
    let up = (hard >> 1) + above;
    if (car.v > 0) up += car.v;
    if (up > ball.vz) ball.vz = cut(up, 0, 36);
  } else if (car.z) {
    ball.vz = 16;
    const facing = sign >= 0 ? (flat ? RIGHT : DOWN) : flat ? LEFT : UP;
    if (car.dir & facing && car.pitch) {
      const steep = Math.abs(car.pitch) === 2;
      if (Math.abs(car.pitch) <= 2) {
        ball.vz = car.pitch > 0 ? (steep ? 34 : 24) : steep ? -16 : -8;
        bv = Math.trunc(bv * (steep ? 5 : 7) / 8);
      }
    }
  }
  if (flat) [car.vx, ball.vx, ball.vy] = [av, bv, bo];
  else [car.vy, ball.vy, ball.vx] = [av, bv, bo];
}

/* One frame of one car and the ball. Returns 1 or -1 for a goal, as `bounce` does. */
export function step(car, ball, pad) {
  drive(car, pad, ball);
  roll(ball);
  strike(car, ball);
  const goal = bounce(ball);
  if (!goal) strike(car, ball);
  return goal;
}
