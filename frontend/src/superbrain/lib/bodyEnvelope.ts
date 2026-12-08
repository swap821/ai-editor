import * as THREE from 'three';

/**
 * The body's occupied envelope for placing waiting work beside it (frontend
 * plan Phase O, poster phase 5: "each vertebra seats a tab"). Its height is
 * the whole field's; its width and depth come only from the points at or
 * above `columnFloorY` -- the head and the cord -- not from the root fan
 * spread on the ground beneath the cord. The fan is the widest part of the
 * field: a box around it filled the whole pane at rest, left the waiting
 * tabs no side room, and sent them to the pane's corners, too small to see,
 * with their nerves stretched across the face. Without a floor (no fused
 * cord) it is the plain box around every point.
 */
export function bodyColumnBounds(positions: ArrayLike<number>, columnFloorY: number | null): THREE.Box3 {
  const box = new THREE.Box3();
  if (columnFloorY === null) return box.setFromArray(positions);
  let minY = Infinity;
  let maxY = -Infinity;
  for (let i = 0; i + 2 < positions.length; i += 3) {
    const y = positions[i + 1];
    if (y < minY) minY = y;
    if (y > maxY) maxY = y;
    if (y >= columnFloorY) {
      box.min.x = Math.min(box.min.x, positions[i]);
      box.max.x = Math.max(box.max.x, positions[i]);
      box.min.z = Math.min(box.min.z, positions[i + 2]);
      box.max.z = Math.max(box.max.z, positions[i + 2]);
    }
  }
  if (!Number.isFinite(box.min.x) || !Number.isFinite(minY)) return new THREE.Box3().setFromArray(positions);
  box.min.y = minY;
  box.max.y = maxY;
  return box;
}
