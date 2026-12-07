import { describe, expect, it, vi } from 'vitest';
import * as THREE from 'three';
import { orientMaterializedTab } from './materializedTabOrientation';

type Inputs = Parameters<typeof orientMaterializedTab>[0];

describe('orientMaterializedTab', () => {
  it('restores the non-HUD tube and places the tab along its curve', () => {
    const camera = new THREE.PerspectiveCamera();
    camera.position.set(0, 0, 10);
    const curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(0, 0, 0),
      new THREE.Vector3(2, 4, 0),
    ]);
    const orientation = new THREE.Group();
    const socket = new THREE.Mesh();
    const tubeGeometry = new THREE.TubeGeometry(curve);
    const hudGeometry = new THREE.TubeGeometry(curve);
    const dispose = vi.spyOn(hudGeometry, 'dispose');
    const tube = new THREE.Mesh(hudGeometry);
    tube.visible = false;

    const inputs = {
      camera,
      curve,
      curveRef: { current: curve },
      facesCamera: true,
      hudTubeGeometryRef: { current: hudGeometry },
      isHudTab: false,
      lastHudLocalRef: { current: new THREE.Vector3(1, 2, 3) },
      lastHudOriginRef: { current: new THREE.Vector3(4, 5, 6) },
      orientationRef: { current: orientation },
      slabT: 0.5,
      socketRef: { current: socket },
      tab: { originLocal: [3, 2, 1] },
      tubeGeometry,
      tubeRef: { current: tube },
    } as unknown as Inputs;

    expect(orientMaterializedTab(inputs, 0.75)).toBe(0.75);
    expect(orientation.position.distanceTo(curve.getPointAt(0.5))).toBeLessThan(1e-6);
    expect(orientation.getWorldDirection(new THREE.Vector3()).dot(
      camera.position.clone().sub(orientation.position).normalize(),
    )).toBeCloseTo(1);
    expect(socket.position.toArray()).toEqual([3, 2, 1]);
    expect(inputs.curveRef.current).toBeNull();
    expect(inputs.lastHudLocalRef.current).toBeNull();
    expect(inputs.lastHudOriginRef.current).toBeNull();
    expect(inputs.hudTubeGeometryRef.current).toBeNull();
    expect(dispose).toHaveBeenCalledOnce();
    expect(tube.visible).toBe(true);
    expect(tube.geometry).toBe(tubeGeometry);
  });

  it('leaves orientation state untouched when the orientation ref is empty', () => {
    const curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(),
      new THREE.Vector3(1, 0, 0),
    ]);
    const inputs = {
      orientationRef: { current: null },
      curveRef: { current: curve },
    } as unknown as Inputs;

    expect(orientMaterializedTab(inputs, 0.4)).toBe(0.4);
    expect(inputs.curveRef.current).toBe(curve);
  });
});
