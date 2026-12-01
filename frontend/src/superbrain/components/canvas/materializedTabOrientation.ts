import { HUD_BOW, HUD_DIST, HUD_REBUILD_EPS, HUD_SPREAD_X, HUD_SPREAD_Y, POINTS_SLAB_SCALE, UMBILICAL_RADIAL_SEGMENTS, UMBILICAL_SEGMENTS, _bodyShapeWorld, _camFwd, _camRight, _camUp, _cortexBounds, _cortexCorner, _cortexPixel, _cortexScreen, _hudCenterWorld, _hudClearStrip, _hudEndpoint, _hudMid, _hudOrigin, _hudPanelRim, _hudPanelUp, _hudParentScale, _hudPos, _hudUpPoint, clamp01 } from './materializedTabConstants';
import * as THREE from 'three';
import { WAITING_POINTS_SURFACE_SCALE } from '@/lib/livingWorkspaceLayout';
import { copyBodyShapeWorldFrame, copyCortexWorldBounds, getBrainDockScale, getSpineFusion } from '@/lib/spineFusionBus';
import { FOCUSED_HUD_NERVE_GAP, buildFocusedHudUmbilicalCurve, shouldUseFocusedHudUmbilical } from '@/lib/materializedSurfaceAnchors';
import { SEGMENT_ANCHORS } from '@/lib/spineAnatomy';
import { retargetTubeGeometry } from '@/lib/retargetTubeGeometry';
import type { Camera, RootState } from '@react-three/fiber';
import type { RefObject } from 'react';
import type { MaterializedSurfacePose } from '@/lib/materializedSurfacePose';
import type { MaterializedTabRecord } from '@/lib/tabStore';

export interface OrientMaterializedTabInputs {
  camera: Camera;
  curve: THREE.CatmullRomCurve3;
  curveRef: RefObject<THREE.CatmullRomCurve3 | null>;
  dimensions: { width: number; height: number; radius: number; thickness: number; htmlWidth: number; htmlHeight: number; tilt: [number, number, number]; };
  facesCamera: boolean;
  focused: boolean;
  hudTubeGeometryRef: RefObject<THREE.TubeGeometry | null>;
  isFocused: boolean;
  isHudTab: boolean;
  lastHudLocalRef: RefObject<THREE.Vector3 | null>;
  lastHudOriginRef: RefObject<THREE.Vector3 | null>;
  nerveReveal: number;
  orientationRef: RefObject<THREE.Group | null>;
  paintedWaitingCount: number | undefined;
  pose: MaterializedSurfacePose;
  reducedMotion: boolean;
  slabT: number;
  socketRef: RefObject<THREE.Mesh | null>;
  state: RootState;
  tab: MaterializedTabRecord;
  tubeGeometry: THREE.TubeGeometry;
  tubeRadius: number;
  tubeRef: RefObject<THREE.Mesh | null>;
  viewportWidth: number;
  waitingIndex: number;
  wholeBodyClearance: boolean;
  workspaceCount: number;
}

export function orientMaterializedTab({
  camera,
  curve,
  curveRef,
  dimensions,
  facesCamera,
  focused,
  hudTubeGeometryRef,
  isFocused,
  isHudTab,
  lastHudLocalRef,
  lastHudOriginRef,
  nerveReveal,
  orientationRef,
  paintedWaitingCount,
  pose,
  reducedMotion,
  slabT,
  socketRef,
  state,
  tab,
  tubeGeometry,
  tubeRadius,
  tubeRef,
  viewportWidth,
  waitingIndex,
  wholeBodyClearance,
  workspaceCount,
}: OrientMaterializedTabInputs, backgroundFitScale: number): number {
  if (orientationRef.current) {
    if (isHudTab) {
      // CAMERA-ANCHORED HUD: hold a fixed SCREEN position (center focus / corners),
      // independent of the being's rotation + the slow orbit. pose.targetLocal x/y
      // are screen right/up offsets; place at a fixed distance in front of the camera.
      _camFwd.set(0, 0, -1).applyQuaternion(camera.quaternion);
      _camRight.set(1, 0, 0).applyQuaternion(camera.quaternion);
      _camUp.set(0, 1, 0).applyQuaternion(camera.quaternion);
      let hudX = pose.targetLocal[0] * HUD_SPREAD_X;
      let hudY = pose.targetLocal[1] * HUD_SPREAD_Y;
      // SOUL P4/P5: the focus gently BREATHES; waiting tabs IDLE-bob (staggered),
      // so the orchestration feels alive. Small + slow, so the nerve (rebuilt on
      // movement) follows without churn. The nerve endpoint bobs with the tab.
      if (!reducedMotion) {
        const bob = isFocused
          ? Math.sin(state.clock.elapsedTime * 1.1) * 0.04
          : Math.sin(state.clock.elapsedTime * 1.5 + (waitingIndex ?? 0) * 1.3) * 0.08;
        hudY += bob;
      }
      // The product camera frames a presence pane while painting a larger
      // stage. Full-window authored offsets can put background slabs outside
      // that pane. Fit only those slabs; the DOM reader/decision/input owners
      // and standalone camera policy remain unchanged. A sphere envelope
      // accounts for tilt, birth/retraction overshoot and nearer perspective.
      if (tab.kind === 'content' && !isFocused && camera instanceof THREE.PerspectiveCamera && camera.view?.enabled) {
        const view = camera.view;
        const halfY = HUD_DIST * Math.tan(camera.getEffectiveFOV() * Math.PI / 360);
        const halfX = halfY * view.fullWidth / view.fullHeight;
        _hudParentScale.set(1, 1, 1);
        orientationRef.current.parent?.getWorldScale(_hudParentScale);
        const parentScale = Math.max(_hudParentScale.x, _hudParentScale.y, _hudParentScale.z);
        const referenceRadius = Math.hypot(dimensions.width, dimensions.height, dimensions.thickness) * 0.6
          * WAITING_POINTS_SURFACE_SCALE * POINTS_SLAB_SCALE * parentScale;
        const radius = referenceRadius * pose.scale / WAITING_POINTS_SURFACE_SCALE;
        // Tiny positive panes still have a bounded decorative representation;
        // readable content remains in the existing DOM owner. Proportional
        // padding yields first, not input/Stop or the result's identity.
        const marginX = halfX * 2 * Math.min(12, view.fullWidth / 5) / view.fullWidth;
        const marginY = halfY * 2 * Math.min(12, view.fullHeight / 5) / view.fullHeight;
        if (referenceRadius > 0 && halfX > marginX && halfY > marginY) {
          const hasCortex = wholeBodyClearance
            ? copyBodyShapeWorldFrame(_cortexBounds, _bodyShapeWorld)
            : copyCortexWorldBounds(_cortexBounds);
          if (!wholeBodyClearance) _bodyShapeWorld.identity();
          if (hasCortex) {
            // Project the current orbit pose before budgeting its side room.
            camera.updateWorldMatrix(true, false);
            _cortexScreen.makeEmpty();
            for (let corner = 0; corner < 8; corner++) {
              _cortexCorner.set(
                corner & 1 ? _cortexBounds.max.x : _cortexBounds.min.x,
                corner & 2 ? _cortexBounds.max.y : _cortexBounds.min.y,
                corner & 4 ? _cortexBounds.max.z : _cortexBounds.min.z,
              ).applyMatrix4(_bodyShapeWorld).project(camera);
              _cortexPixel.set(
                (((_cortexCorner.x + 1) * view.width / 2 + view.offsetX) / view.fullWidth * 2 - 1) * halfX,
                (1 - ((1 - _cortexCorner.y) * view.height / 2 + view.offsetY) / view.fullHeight * 2) * halfY,
              );
              _cortexScreen.expandByPoint(_cortexPixel);
            }
          }
          // A common largest-slab budget preserves ring scale hierarchy and
          // leaves travel room. Independent full-axis fitting can collapse
          // every waiting center onto zero and erase distinct work placements.
          backgroundFitScale = Math.min(1, (halfX - marginX) / (2 * referenceRadius * (1 + halfX / HUD_DIST)),
            (halfY - marginY) / (2 * referenceRadius * (1 + halfY / HUD_DIST)));
          const waitingCount = paintedWaitingCount ?? Math.max(0, workspaceCount - 1);
          // Even two or three waiting cards need shared rows. Independent
          // nearest-edge correction can collapse the authored corners.
          const crowdedRows = waitingCount > 4 || (wholeBodyClearance && waitingCount > 0) ? Math.ceil(waitingCount / 2) : 0;
          const rowGap = crowdedRows > 1 ? Math.min(marginY, (halfY - marginY) / (crowdedRows - 1)) : 0;
          let clearStripRadius = 0, clearStripHorizontal = false;
          if (crowdedRows > 0) {
            // Repeated corner rings hide each other's identity. Share one
            // largest-slab budget across two spinal branches instead, with
            // real vertical room for every waiting seat and its idle motion.
            const rowRadius = (halfY - marginY - (crowdedRows - 1) * rowGap / 2)
              / (crowdedRows + halfY / HUD_DIST);
            backgroundFitScale = Math.min(backgroundFitScale, rowRadius / referenceRadius);
            if (hasCortex) {
              // Reserve both branches against the same whole-body envelope. A
              // per-card edge correction can collapse adjacent rows together.
              const sideRadius = Math.min(halfX + _cortexScreen.min.x, halfX - _cortexScreen.max.x)
                - 3 * marginX;
              if (sideRadius > 0) backgroundFitScale = Math.min(backgroundFitScale,
                sideRadius / ((2 + halfX / HUD_DIST) * referenceRadius));
              else {
                // A paired branch needs room on BOTH sides. If one side is
                // exhausted, reserve one actual clear strip for all painted
                // identities instead of independently pushing cards together.
                const minX = -halfX + marginX * 1.1, maxX = halfX - marginX * 1.1;
                const minY = -halfY + marginY * 1.1, maxY = halfY - marginY * 1.1;
                const left = Math.min(maxX, _cortexScreen.min.x - marginX);
                const right = Math.max(minX, _cortexScreen.max.x + marginX);
                const bottom = Math.min(maxY, _cortexScreen.min.y - marginY);
                const top = Math.max(minY, _cortexScreen.max.y + marginY);
                // A fifth of each cell remains spare. These are SCREEN-space
                // radii; invert the nearer-perspective envelope below before
                // scaling the actual world geometry.
                const leftRadius = 0.4 * Math.max(0, Math.min(left - minX, (maxY - minY) / waitingCount));
                const rightRadius = 0.4 * Math.max(0, Math.min(maxX - right, (maxY - minY) / waitingCount));
                const bottomRadius = 0.4 * Math.max(0, Math.min(bottom - minY, (maxX - minX) / waitingCount));
                const topRadius = 0.4 * Math.max(0, Math.min(maxY - top, (maxX - minX) / waitingCount));
                clearStripRadius = Math.max(leftRadius, rightRadius, bottomRadius, topRadius);
                if (clearStripRadius > 0) {
                  if (clearStripRadius === leftRadius) _hudClearStrip.set(minX, minY, left, maxY);
                  else if (clearStripRadius === rightRadius) _hudClearStrip.set(right, minY, maxX, maxY);
                  else {
                    clearStripHorizontal = true;
                    if (clearStripRadius === bottomRadius) _hudClearStrip.set(minX, minY, maxX, bottom);
                    else _hudClearStrip.set(minX, top, maxX, maxY);
                  }
                  backgroundFitScale = Math.min(1, clearStripRadius / (referenceRadius
                    * (1 + Math.max(halfX, halfY) / HUD_DIST + clearStripRadius / HUD_DIST)));
                }
              }
            }
          }
          const fittedRadius = radius * backgroundFitScale;
          const limitX = Math.max(0, halfX * (1 - fittedRadius / HUD_DIST) - fittedRadius - marginX);
          const limitY = Math.max(0, halfY * (1 - fittedRadius / HUD_DIST) - fittedRadius - marginY);
          // Map the authored corner/ring coordinates monotonically into the
          // actual pane instead of hard-clamping distinct corners together.
          hudX = Math.tanh(hudX) * limitX;
          hudY = Math.tanh(hudY) * limitY;
          if (clearStripRadius > 0) {
            const commonRadius = referenceRadius * backgroundFitScale;
            const screenRadius = commonRadius * (1 + Math.max(halfX, halfY) / HUD_DIST)
              / (1 - commonRadius / HUD_DIST);
            const start = (clearStripHorizontal ? _hudClearStrip.x : _hudClearStrip.y) + screenRadius;
            const end = (clearStripHorizontal ? _hudClearStrip.z : _hudClearStrip.w) - screenRadius;
            const step = waitingCount > 1 ? (end - start) / (waitingCount - 1) : 0;
            const bobRoom = Math.max(0, step - 2 * screenRadius) / 4;
            const idleBob = reducedMotion ? 0 : THREE.MathUtils.clamp(
              Math.sin(state.clock.elapsedTime * 1.5 + waitingIndex * 1.3) * 0.08, -bobRoom, bobRoom);
            const along = waitingCount > 1
              ? THREE.MathUtils.clamp(start + waitingIndex * step + idleBob, start, end)
              : (start + end) / 2;
            hudX = clearStripHorizontal ? along : (_hudClearStrip.x + _hudClearStrip.z) / 2;
            hudY = clearStripHorizontal ? (_hudClearStrip.y + _hudClearStrip.w) / 2 : along;
          } else if (crowdedRows > 0) {
            const commonRadius = referenceRadius * backgroundFitScale;
            const branchX = Math.max(0, halfX * (1 - commonRadius / HUD_DIST) - commonRadius - marginX * 1.1);
            const branchY = Math.max(0, halfY * (1 - commonRadius / HUD_DIST) - commonRadius - marginY);
            const row = Math.floor(waitingIndex / 2);
            const idleBob = reducedMotion ? 0
              : THREE.MathUtils.clamp(Math.sin(state.clock.elapsedTime * 1.5 + waitingIndex * 1.3) * 0.08,
                -rowGap / 4, rowGap / 4);
            const side = waitingIndex % 2 === 0 ? -1 : 1;
            const step = crowdedRows > 1 ? 2 * branchY / (crowdedRows - 1) : 0;
            const screenRadius = commonRadius * (1 + halfY / HUD_DIST) / (1 - commonRadius / HUD_DIST);
            // Spend only spare inter-row room on a compact stagger; preserve
            // surface separation and the existing idle-motion allowance.
            const spare = Math.max(0, (step - 2 * screenRadius - rowGap / 2) / 2);
            const compactBlend = waitingCount > 4 ? clamp01((768 - viewportWidth) / 128) : 0;
            const stagger = Math.min(step * 0.18, spare) * compactBlend;
            const alternating = row % 2 === 0 ? side : -side;
            // Vary reach only within the actual side clearance: the body's
            // projected envelope and a full near-perspective slab radius stay clear.
            const sideRadius = commonRadius * (1 + halfX / HUD_DIST) / (1 - commonRadius / HUD_DIST);
            const innerEdge = hasCortex
              ? Math.max(0, side > 0 ? _cortexScreen.max.x : -_cortexScreen.min.x) + sideRadius + marginX
              : branchX * 0.45;
            const reachRoom = Math.max(0, branchX - innerEdge);
            const reachPattern = (1 + Math.sin((row + 1) * 2.4 + side * 0.9)) / 2;
            const inset = Math.min(branchX * 0.35, reachRoom) * reachPattern * compactBlend;
            hudX = side * (branchX - inset);
            hudY = THREE.MathUtils.clamp((crowdedRows > 1 ? branchY - row * step : 0)
              + alternating * stagger + idleBob, -branchY, branchY);
          }
          if (hasCortex && clearStripRadius === 0) {
            // Bounds-only fitting can leave a card over the actual head.
            // Choose the nearest clear edge, still inside the existing pane;
            // the same endpoint feeds its admitted-seat umbilical below.
            const left = _cortexScreen.min.x - fittedRadius - marginX;
            const right = _cortexScreen.max.x + fittedRadius + marginX;
            const bottom = _cortexScreen.min.y - fittedRadius - marginY;
            const top = _cortexScreen.max.y + fittedRadius + marginY;
            if (hudX > left && hudX < right && hudY > bottom && hudY < top) {
              let distance = Infinity, nextX = hudX, nextY = hudY;
              if (left >= -limitX && hudX - left < distance) { distance = hudX - left; nextX = left; }
              if (right <= limitX && right - hudX < distance) { distance = right - hudX; nextX = right; }
              if (bottom >= -limitY && hudY - bottom < distance) { distance = hudY - bottom; nextX = hudX; nextY = bottom; }
              if (top <= limitY && top - hudY < distance) { nextX = hudX; nextY = top; }
              hudX = nextX; hudY = nextY;
            }
          }
        }
      }
      _hudPos.copy(camera.position).addScaledVector(_camFwd, HUD_DIST)
        .addScaledVector(_camRight, hudX).addScaledVector(_camUp, hudY);
      const useFocusedHudNerve = shouldUseFocusedHudUmbilical(tab.kind, focused);
      const hudParent = orientationRef.current.parent;
      if (useFocusedHudNerve) _hudCenterWorld.copy(_hudPos);
      hudParent?.worldToLocal(_hudPos); // -> the tab group's local space
      orientationRef.current.position.copy(_hudPos);
      orientationRef.current.lookAt(camera.position);
      if (useFocusedHudNerve) {
        _hudPanelRim
          .copy(_hudCenterWorld)
          .addScaledVector(_camUp, -(dimensions.height * pose.scale * POINTS_SLAB_SCALE) / 2);
        hudParent?.worldToLocal(_hudPanelRim);
        _hudUpPoint.copy(_hudCenterWorld).add(_camUp);
        hudParent?.worldToLocal(_hudUpPoint);
        _hudPanelUp.copy(_hudUpPoint).sub(_hudPos).normalize();
        _hudEndpoint.copy(_hudPanelRim).addScaledVector(_hudPanelUp, -FOCUSED_HUD_NERVE_GAP);
      } else {
        _hudEndpoint.copy(_hudPos);
      }
      // Display order moves a waiting surface, never its anatomical identity.
      // Use the same admitted seat/fusion/dock origin as the DOM connection;
      // explicit unseated standalone placements keep their own local origin.
      const seat = typeof tab.seatIndex === 'number' && Number.isInteger(tab.seatIndex)
        ? SEGMENT_ANCHORS[tab.seatIndex] : undefined;
      if (seat) {
        _hudOrigin.copy(seat);
        const fusion = getSpineFusion();
        if (fusion.ready) _hudOrigin.multiplyScalar(fusion.spineScale).add(_hudMid.set(...fusion.weld));
      } else _hudOrigin.set(...tab.originLocal);
      _hudOrigin.multiplyScalar(getBrainDockScale() || 1);
      if (socketRef.current) socketRef.current.position.copy(_hudOrigin);
      // An attended content surface keeps one thin nerve, docked just outside its
      // lower rim. Approval and intake retain their existing authority/cord paths.
      if (isFocused && !useFocusedHudNerve) {
        if (tubeRef.current) tubeRef.current.visible = false;
        curveRef.current = null;
        lastHudLocalRef.current = null;
        lastHudOriginRef.current = null;
      } else {
        if (tubeRef.current) tubeRef.current.visible = true;
        // Redraw the nerve from the spine origin to the (moving) HUD tab — sparsely
        // (only once it has shifted enough) so the umbilical stays plugged in without
        // rebuilding the tube every frame.
        if (tubeRef.current?.geometry !== hudTubeGeometryRef.current
          || !lastHudLocalRef.current || lastHudLocalRef.current.distanceTo(_hudEndpoint) > HUD_REBUILD_EPS
          || !lastHudOriginRef.current || lastHudOriginRef.current.distanceTo(_hudOrigin) > HUD_REBUILD_EPS) {
          let c: THREE.CatmullRomCurve3;
          if (useFocusedHudNerve) {
            c = buildFocusedHudUmbilicalCurve(_hudOrigin, _hudPanelRim, _hudPanelUp);
          } else {
            _hudMid.copy(_hudOrigin).lerp(_hudPos, 0.5);
            _hudMid.y += HUD_BOW;
            c = new THREE.CatmullRomCurve3([_hudOrigin.clone(), _hudMid.clone(), _hudPos.clone()]);
          }
          curveRef.current = c;
          if (tubeRef.current) {
            const previous = hudTubeGeometryRef.current;
            const next = previous ?? new THREE.TubeGeometry(c, UMBILICAL_SEGMENTS, tubeRadius, UMBILICAL_RADIAL_SEGMENTS, false);
            if (previous) retargetTubeGeometry(previous, c, tubeRadius);
            // A new or retargeted tube must keep this frame's partial reach;
            // otherwise moving endpoints briefly reveal the whole nerve.
            const drawCount = next.getIndex()?.count ?? next.getAttribute('position').count;
            next.setDrawRange(0, Math.max(2, Math.floor(drawCount * nerveReveal)));
            hudTubeGeometryRef.current = next;
            tubeRef.current.geometry = next;
          }
          lastHudLocalRef.current = _hudEndpoint.clone();
          lastHudOriginRef.current = _hudOrigin.clone();
        }
      }
    } else {
      curveRef.current = null;
      lastHudLocalRef.current = null;
      lastHudOriginRef.current = null;
      if (socketRef.current) socketRef.current.position.set(...tab.originLocal);
      hudTubeGeometryRef.current?.dispose();
      hudTubeGeometryRef.current = null;
      if (tubeRef.current) {
        tubeRef.current.visible = true;
        if (tubeRef.current.geometry !== tubeGeometry) {
          tubeRef.current.geometry = tubeGeometry;
        }
      }
      orientationRef.current.position.copy(curve.getPointAt(slabT));
      if (facesCamera) orientationRef.current.lookAt(camera.position);
    }
  }
  return backgroundFitScale;
}
