// The light on the being's head: where its lamp stands, and the waves that run over it.
//
// The lamp stands where its attention is: at rest above left, where eyes expect the light;
// at your words while you write and while it answers; at the open room during work. A thread
// lights up only where the lamp stands square to it, so whenever the lamp moves, a glint
// runs along all folds at once. While it thinks the light comes from inside, and the lamp
// gives way.
//
// The waves are those of a human brain: what you sent runs from the back to the front as it
// is taken in; then, as long as it thinks, they run from the front to the back.
import * as THREE from 'three';

export type HeadAttention = 'rest' | 'listens' | 'thinks' | 'speaks' | 'works';

/** In the eye's space: to the right, up, towards you; and how bright. */
const LAMPS: Record<HeadAttention, [number, number, number, number]> = {
  rest: [-0.6, 0.6, 0.55, 1],
  listens: [-0.86, 0.15, 0.5, 1.1],
  thinks: [-0.6, 0.6, 0.55, 0.65],
  speaks: [-0.67, 0.33, 0.66, 1.25],
  works: [0.75, 0.4, 0.5, 1],
};
/** How fast the lamp goes to its new place. */
const TURNS = 1.8;
/** How far it strays at rest: a glint creeps along the folds, nothing else moves. */
const STRAYS = 0.12;
/** From behind the head to before it; one wave takes a second and a half. */
const BACK = -0.6, FRONT = 0.7, SPEED = 0.85, BRIGHT = 1.8;

export class HeadLight {
  /** Direction and brightness, as the shader reads them. */
  readonly lamp = new THREE.Vector4(...LAMPS.rest);
  /** Where the crest of the wave is, and how bright. */
  readonly wave = new THREE.Vector2(BACK, 0);
  private readonly from = new THREE.Vector4(...LAMPS.rest);
  private readonly goal = new THREE.Vector4();
  private before: HeadAttention = 'rest';
  private takesIn = false;

  /** *still*: reduced motion. The lamp is at its place at once and nothing runs. */
  tick(seconds: number, now: number, attention: HeadAttention, still: boolean): void {
    const { from, goal, lamp, wave } = this;
    goal.set(...LAMPS[attention]);
    from.lerp(goal, still ? 1 : 1 - Math.exp(-TURNS * seconds));
    const stray = still ? 0 : STRAYS;
    lamp.copy(from);
    lamp.x += stray * Math.sin(now * 0.31);
    lamp.y += stray * Math.sin(now * 0.23 + 1);
    const length = Math.hypot(lamp.x, lamp.y, lamp.z);
    lamp.set(lamp.x / length, lamp.y / length, lamp.z / length, from.w);

    const thinks = attention === 'thinks' && !still;
    if (thinks && this.before !== 'thinks') { this.takesIn = true; wave.x = BACK; }
    this.before = attention;
    wave.y = still ? 0 : THREE.MathUtils.damp(wave.y, thinks ? BRIGHT : 0, 5, seconds);
    if (wave.y < 0.01 && !thinks) { wave.y = 0; return; }
    wave.x += (this.takesIn ? SPEED : -SPEED) * seconds;
    if (wave.x > FRONT) { this.takesIn = false; wave.x = FRONT; }
    if (wave.x < BACK) wave.x = FRONT;
  }
}
