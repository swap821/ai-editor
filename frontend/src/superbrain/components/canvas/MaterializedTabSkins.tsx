/**
 * The tab's skins: the living membrane, the organ point field, the reabsorb node and the outcome imprint.
 *
 * Moved verbatim out of MaterializedTab.tsx on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound. MaterializedTab.tsx re-exports
 * what it exported before, so every importer is unchanged.
 */
import type { MaterializedTabKind } from '@/lib/tabStore';
import * as THREE from 'three';
import { SurfaceDimensions } from './materializedTabConstants';
import { type OrganMaterialState } from '@/lib/organMaterialState';
import { type TurnMetabolismSnapshot } from '@/lib/turnMetabolism';
import { type OutcomeImprintSnapshot } from '@/lib/outcomeImprint';
import { type SurfaceGripMark, type SurfaceShapeGrammar } from '@/lib/surfaceShapeGrammar';
import { type MaterializedSurfaceSkin } from '@/lib/materializedSurfaceSkin';
import { type SurfaceTheme } from './materializedTab/theme';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useFrame } from '@react-three/fiber';

function makeMembraneVeinGeometry(width: number, height: number, kind: MaterializedTabKind): THREE.BufferGeometry {
  const halfW = width * 0.5;
  const halfH = height * 0.5;
  const centerYOffset = kind === 'input' ? 0 : kind === 'approval' ? -height * 0.03 : height * 0.02;
  const cy = centerYOffset;
  const z = 0;
  const points = [
    -halfW * 0.82,
    halfH * 0.68,
    z,
    -halfW * 0.22,
    halfH * 0.28 + cy,
    z,
    halfW * 0.82,
    halfH * 0.66,
    z,
    halfW * 0.22,
    halfH * 0.26 + cy,
    z,
    -halfW * 0.84,
    -halfH * 0.62,
    z,
    -halfW * 0.18,
    -halfH * 0.3 + cy,
    z,
    halfW * 0.84,
    -halfH * 0.6,
    z,
    halfW * 0.18,
    -halfH * 0.32 + cy,
    z,
    -halfW * 0.7,
    halfH * 0.18,
    z,
    halfW * 0.72,
    halfH * 0.1,
    z,
    -halfW * 0.64,
    -halfH * 0.16,
    z,
    halfW * 0.66,
    -halfH * 0.24,
    z,
  ];
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(points, 3));
  return geometry;
}

export function LivingMembraneSkin({
  dimensions,
  kind,
  material,
  metabolism,
  outcome,
  shapeGrammar,
  skin,
  surfaceGeometry,
  theme,
  membraneScale = 1,
  veinScale = 1,
  nodeScale = 1,
}: {
  dimensions: SurfaceDimensions;
  kind: MaterializedTabKind;
  material: OrganMaterialState;
  metabolism: TurnMetabolismSnapshot;
  outcome: OutcomeImprintSnapshot;
  shapeGrammar: SurfaceShapeGrammar;
  skin: MaterializedSurfaceSkin;
  surfaceGeometry: THREE.ShapeGeometry;
  theme: SurfaceTheme;
  /** Operator dial multipliers (window.__SURFACE) — default 1 = unchanged. */
  membraneScale?: number;
  veinScale?: number;
  nodeScale?: number;
}) {
  const metabolismColor = useMemo(() => new THREE.Color(metabolism.tint), [metabolism.tint]);
  const outcomeColor = useMemo(() => new THREE.Color(outcome.tint), [outcome.tint]);
  const membraneColor = useMemo(
    () =>
      theme.frame
        .clone()
        .lerp(metabolismColor, Math.min(0.28, metabolism.surfaceExcitation * 0.6))
        .lerp(outcomeColor, Math.min(0.18, outcome.surfaceGlow * 0.54)),
    [metabolism.surfaceExcitation, metabolismColor, outcome.surfaceGlow, outcomeColor, theme.frame],
  );
  const veinColor = useMemo(
    () =>
      theme.reach
        .clone()
        .lerp(metabolismColor, Math.min(0.68, metabolism.surfaceExcitation * 1.15))
        .lerp(outcomeColor, Math.min(0.62, outcome.rootGlow * 0.92)),
    [metabolism.surfaceExcitation, metabolismColor, outcome.rootGlow, outcomeColor, theme.reach],
  );
  const veinGeometry = useMemo(
    () => makeMembraneVeinGeometry(dimensions.width, dimensions.height, kind),
    [dimensions.height, dimensions.width, kind],
  );
  const nodePositions = useMemo(
    () => [
      [-dimensions.width * 0.43, dimensions.height * 0.38, dimensions.thickness + 0.019],
      [dimensions.width * 0.43, dimensions.height * 0.37, dimensions.thickness + 0.019],
      [-dimensions.width * 0.44, -dimensions.height * 0.36, dimensions.thickness + 0.019],
      [dimensions.width * 0.44, -dimensions.height * 0.35, dimensions.thickness + 0.019],
      [-dimensions.width * 0.46, 0, dimensions.thickness + 0.019],
      [dimensions.width * 0.46, -dimensions.height * 0.02, dimensions.thickness + 0.019],
    ] as [number, number, number][],
    [dimensions.height, dimensions.thickness, dimensions.width],
  );

  useEffect(() => {
    return () => veinGeometry.dispose();
  }, [veinGeometry]);

  return (
    <>
      <mesh position={[0, 0, dimensions.thickness + 0.004]} scale={[1.025, 1.025, 1]} renderOrder={9}>
        <primitive object={surfaceGeometry} attach="geometry" />
        <meshBasicMaterial
          color={membraneColor}
          transparent
          opacity={skin.membraneOpacity * material.tissue.membraneOpacityScale * membraneScale}
          blending={THREE.AdditiveBlending}
          depthWrite={false}
        />
      </mesh>
      <SurfaceThicknessGradientSkin dimensions={dimensions} material={material} shapeGrammar={shapeGrammar} theme={theme} />
      <RootGripDeformationSkin dimensions={dimensions} material={material} shapeGrammar={shapeGrammar} skin={skin} theme={theme} />
      <lineSegments geometry={veinGeometry} position={[0, 0, dimensions.thickness + 0.022]} renderOrder={10}>
        <lineBasicMaterial color={veinColor} transparent opacity={skin.veinOpacity * material.tissue.signalOpacityScale * veinScale} />
      </lineSegments>
      {nodePositions.map((position, index) => (
        <mesh key={`membrane-node-${kind}-${index}`} position={position} renderOrder={10}>
          <sphereGeometry args={[0.0095, 10, 8]} />
          <meshBasicMaterial
            color={veinColor}
            transparent
            opacity={skin.nodeOpacity * material.tissue.signalOpacityScale * nodeScale}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
      ))}
    </>
  );
}

function gripMarkLocalPosition(mark: SurfaceGripMark, dimensions: SurfaceDimensions, z: number): [number, number, number] {
  const halfW = dimensions.width * 0.5;
  const halfH = dimensions.height * 0.5;
  if (mark.edge === 'left') return [-halfW + mark.indentScene * 0.52, -halfH + dimensions.height * mark.u, z];
  if (mark.edge === 'right') return [halfW - mark.indentScene * 0.52, -halfH + dimensions.height * mark.u, z];
  if (mark.edge === 'top') return [-halfW + dimensions.width * mark.u, halfH - mark.indentScene * 0.52, z];
  return [-halfW + dimensions.width * mark.u, -halfH + mark.indentScene * 0.52, z];
}

function SurfaceThicknessGradientSkin({
  dimensions,
  material,
  shapeGrammar,
  theme,
}: {
  dimensions: SurfaceDimensions;
  material: OrganMaterialState;
  shapeGrammar: SurfaceShapeGrammar;
  theme: SurfaceTheme;
}) {
  const bands = [
    ...shapeGrammar.attachment.edges.map((edge) => ({
      edge,
      depth: shapeGrammar.thickness.attachmentDepth,
      opacity: shapeGrammar.thickness.opacity * material.tissue.membraneOpacityScale,
      key: `attachment-${edge}`,
    })),
    ...shapeGrammar.attachment.freeEdges.map((edge) => ({
      edge,
      depth: shapeGrammar.thickness.freeDepth,
      opacity: shapeGrammar.thickness.opacity * 0.36 * material.tissue.membraneOpacityScale,
      key: `free-${edge}`,
    })),
  ];
  const halfW = dimensions.width * 0.5;
  const halfH = dimensions.height * 0.5;
  return (
    <>
      {bands.map((band) => {
        const horizontal = band.edge === 'top' || band.edge === 'bottom';
        const position: [number, number, number] =
          band.edge === 'left'
            ? [-halfW + band.depth * 0.5, 0, dimensions.thickness + 0.012]
            : band.edge === 'right'
              ? [halfW - band.depth * 0.5, 0, dimensions.thickness + 0.012]
              : band.edge === 'top'
                ? [0, halfH - band.depth * 0.5, dimensions.thickness + 0.012]
                : [0, -halfH + band.depth * 0.5, dimensions.thickness + 0.012];
        return (
          <mesh key={band.key} position={position} renderOrder={10}>
            <planeGeometry args={horizontal ? [dimensions.width * 0.82, band.depth] : [band.depth, dimensions.height * 0.86]} />
            <meshBasicMaterial
              color={theme.frame}
              transparent
              opacity={band.opacity}
              blending={THREE.AdditiveBlending}
              depthWrite={false}
            />
          </mesh>
        );
      })}
    </>
  );
}

function RootGripDeformationSkin({
  dimensions,
  material,
  shapeGrammar,
  skin,
  theme,
}: {
  dimensions: SurfaceDimensions;
  material: OrganMaterialState;
  shapeGrammar: SurfaceShapeGrammar;
  skin: MaterializedSurfaceSkin;
  theme: SurfaceTheme;
}) {
  const gripColor = useMemo(() => new THREE.Color(theme.point), [theme.point]);
  const coreColor = useMemo(() => new THREE.Color(theme.outline), [theme.outline]);
  return (
    <>
      {shapeGrammar.gripMarks.map((mark, index) => {
        const position = gripMarkLocalPosition(mark, dimensions, dimensions.thickness + 0.026);
        const horizontal = mark.edge === 'top' || mark.edge === 'bottom';
        const scarBoost = shapeGrammar.surfaceClass === 'correction' ? 1.28 : 1;
        return (
          <group key={`shape-grip-${mark.edge}-${index}`} position={position} renderOrder={12}>
            <mesh scale={horizontal ? [mark.radiusScene * 1.25, mark.indentScene * 2.8, 0.16] : [mark.indentScene * 2.8, mark.radiusScene * 1.25, 0.16]}>
              <sphereGeometry args={[1, 14, 8]} />
              <meshBasicMaterial
                color={coreColor}
                transparent
                opacity={Math.min(0.56, skin.nodeOpacity * material.tissue.rootGripGain * mark.intensity * 1.2)}
                depthWrite={false}
              />
            </mesh>
            <mesh
              scale={
                horizontal
                  ? [mark.radiusScene * 0.64, mark.indentScene * 1.08, 0.12]
                  : [mark.indentScene * 1.08, mark.radiusScene * 0.64, 0.12]
              }
            >
              <sphereGeometry args={[1, 12, 8]} />
              <meshBasicMaterial
                color={gripColor}
                transparent
                opacity={Math.min(0.48, material.tissue.pointFieldOpacity * mark.intensity * scarBoost * 1.8)}
                blending={THREE.AdditiveBlending}
                depthWrite={false}
              />
            </mesh>
          </group>
        );
      })}
    </>
  );
}

function deterministic01(value: number): number {
  const base = Math.sin(value) * 43758.5453;
  return base - Math.floor(base);
}

function makePointFieldPositions(dimensions: SurfaceDimensions, kind: MaterializedTabKind, shapeGrammar: SurfaceShapeGrammar) {
  const count = shapeGrammar.puncta.count;
  // POSTER (phase 4): the tab is BUILT FROM POINTS — a dotted-particle border on
  // ALL FOUR edges + a sparse interior grain (not just the attachment edge). ~70%
  // of puncta ring the border, ~30% sprinkle the interior so the face reads as one
  // point-field organism, not flat glass. Deterministic (seeded) so it's stable.
  const BORDER_EDGES = ['top', 'right', 'bottom', 'left'] as const;
  const interiorStart = Math.floor(count * 0.7);
  const halfW = dimensions.width * 0.5;
  const halfH = dimensions.height * 0.5;
  return Array.from({ length: count }, (_, index) => {
    const n = index + 1;
    const xNorm = deterministic01(n * 12.9898);
    const yNorm = deterministic01(n * 78.233);
    const disruption =
      shapeGrammar.puncta.disruption > 0
        ? Math.sin(n * 3.41) * shapeGrammar.puncta.disruption * Math.min(dimensions.width, dimensions.height) * 0.08
        : 0;
    let x: number;
    let y: number;
    let isBorder: boolean;
    let density: number;
    if (index < interiorStart) {
      // BORDER ring — distribute evenly across all four edges.
      const edge = BORDER_EDGES[index % BORDER_EDGES.length];
      const t = deterministic01(n * 41.17); // position along the edge 0..1
      const inset = 0.06;
      if (edge === 'top') {
        x = (t - 0.5) * dimensions.width * (1 - inset * 2);
        y = halfH - dimensions.height * inset + disruption;
      } else if (edge === 'bottom') {
        x = (t - 0.5) * dimensions.width * (1 - inset * 2);
        y = -halfH + dimensions.height * inset + disruption;
      } else if (edge === 'left') {
        x = -halfW + dimensions.width * inset + disruption;
        y = (t - 0.5) * dimensions.height * (1 - inset * 2);
      } else {
        x = halfW - dimensions.width * inset + disruption;
        y = (t - 0.5) * dimensions.height * (1 - inset * 2);
      }
      isBorder = true;
      density = shapeGrammar.puncta.freeDensity;
    } else {
      // INTERIOR sparse grain across the face.
      x = (xNorm - 0.5) * dimensions.width * 0.88;
      y = (yNorm - 0.5) * dimensions.height * 0.88;
      isBorder = false;
      density = shapeGrammar.puncta.attachmentDensity * 0.6;
    }
    return {
      key: `organ-point-${kind}-${index}`,
      position: [Number(x.toFixed(4)), Number(y.toFixed(4)), dimensions.thickness + 0.03] as [number, number, number],
      scale: Number((0.72 + ((index * 37) % 11) / 30).toFixed(4)),
      phase: Number((index * 0.47).toFixed(4)),
      edge: isBorder, // border puncta read brighter than interior grain (see OrganPointFieldSkin)
      density: Number(density.toFixed(4)),
    };
  });
}

export function OrganPointFieldSkin({
  dimensions,
  focused,
  kind,
  material,
  reducedMotion,
  shapeGrammar,
  skin,
}: {
  dimensions: SurfaceDimensions;
  focused: boolean;
  kind: MaterializedTabKind;
  material: OrganMaterialState;
  reducedMotion: boolean;
  shapeGrammar: SurfaceShapeGrammar;
  skin: MaterializedSurfaceSkin;
}) {
  const pointRefs = useRef<THREE.Mesh[]>([]);
  const points = useMemo(() => makePointFieldPositions(dimensions, kind, shapeGrammar), [dimensions, kind, shapeGrammar]);
  const pointColor = useMemo(() => new THREE.Color(material.palette.point), [material.palette.point]);
  const liveColor = useMemo(() => new THREE.Color(material.palette.live), [material.palette.live]);

  useFrame((state) => {
    const baseOpacity = material.tissue.pointFieldOpacity * (0.48 + skin.nodeOpacity * 0.9) * (focused ? 1 : 0.78);
    pointRefs.current.forEach((point, index) => {
      if (!point) return;
      const spec = points[index];
      if (!spec) return;
      const pulse = reducedMotion ? 0.76 : 0.68 + 0.32 * (0.5 + 0.5 * Math.sin(state.clock.elapsedTime * 1.35 + spec.phase));
      const mat = point.material as THREE.MeshBasicMaterial;
      mat.color.copy(pointColor).lerp(liveColor, spec.edge ? 0.22 : 0.38);
      mat.opacity = Math.min(0.52, baseOpacity * pulse * (spec.edge ? 1.16 : 0.86) * (0.72 + spec.density));
      point.scale.setScalar(material.tissue.pointFieldScale * spec.scale * (0.72 + pulse * 0.24));
    });
  });

  return (
    <>
      {points.map((point, index) => (
        <mesh
          key={point.key}
          ref={(mesh) => {
            if (mesh) pointRefs.current[index] = mesh;
          }}
          position={point.position}
          renderOrder={11}
        >
          <sphereGeometry args={[0.0048, 8, 6]} />
          <meshBasicMaterial
            color={pointColor}
            transparent
            opacity={0}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
      ))}
    </>
  );
}

export function ReabsorbNode({
  position,
  color,
  disabled,
  onActivate,
}: {
  position: [number, number, number];
  color: string;
  disabled: boolean;
  onActivate: () => void;
}) {
  const [hovered, setHovered] = useState(false);
  return (
    <group
      position={position}
      scale={hovered && !disabled ? 1.16 : 1}
      onPointerOver={(event) => {
        event.stopPropagation();
        if (!disabled) setHovered(true);
      }}
      onPointerOut={(event) => {
        event.stopPropagation();
        setHovered(false);
      }}
      onClick={(event) => {
        event.stopPropagation();
        if (!disabled) onActivate();
      }}
    >
      <mesh renderOrder={15}>
        <sphereGeometry args={[0.027, 16, 12]} />
        <meshBasicMaterial
          color={color}
          transparent
          opacity={disabled ? 0.18 : hovered ? 0.86 : 0.5}
          blending={THREE.AdditiveBlending}
          depthWrite={false}
        />
      </mesh>
      <mesh rotation={[Math.PI / 2, 0, 0]} renderOrder={14}>
        <torusGeometry args={[0.042, 0.0035, 8, 36]} />
        <meshBasicMaterial
          color={color}
          transparent
          opacity={disabled ? 0.12 : hovered ? 0.48 : 0.24}
          blending={THREE.AdditiveBlending}
          depthWrite={false}
        />
      </mesh>
    </group>
  );
}

function makeOutcomeScarGeometry(width: number, height: number): THREE.BufferGeometry {
  const halfW = width * 0.5;
  const halfH = height * 0.5;
  const z = 0;
  const points = [
    -halfW * 0.38,
    halfH * 0.31,
    z,
    -halfW * 0.16,
    halfH * 0.1,
    z,
    halfW * 0.18,
    halfH * 0.22,
    z,
    halfW * 0.42,
    halfH * 0.02,
    z,
    -halfW * 0.34,
    -halfH * 0.16,
    z,
    -halfW * 0.08,
    -halfH * 0.36,
    z,
    halfW * 0.04,
    -halfH * 0.31,
    z,
    halfW * 0.35,
    -halfH * 0.15,
    z,
  ];
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(points, 3));
  return geometry;
}

export function OutcomeImprintSkin({
  dimensions,
  focused,
  outcome,
  reducedMotion,
}: {
  dimensions: SurfaceDimensions;
  focused: boolean;
  outcome: OutcomeImprintSnapshot;
  reducedMotion: boolean;
}) {
  const haloRef = useRef<THREE.Mesh>(null);
  const scarRef = useRef<THREE.LineSegments>(null);
  const nodeRefs = useRef<THREE.Mesh[]>([]);
  const imprintColor = useMemo(() => new THREE.Color(outcome.tint), [outcome.tint]);
  const scarGeometry = useMemo(
    () => makeOutcomeScarGeometry(dimensions.width, dimensions.height),
    [dimensions.height, dimensions.width],
  );
  const nodePositions = useMemo(
    () =>
      [
        [-dimensions.width * 0.38, dimensions.height * 0.32, dimensions.thickness + 0.047],
        [dimensions.width * 0.39, dimensions.height * 0.28, dimensions.thickness + 0.047],
        [-dimensions.width * 0.34, -dimensions.height * 0.34, dimensions.thickness + 0.047],
        [dimensions.width * 0.36, -dimensions.height * 0.31, dimensions.thickness + 0.047],
      ] as [number, number, number][],
    [dimensions.height, dimensions.thickness, dimensions.width],
  );

  useEffect(() => {
    return () => scarGeometry.dispose();
  }, [scarGeometry]);

  useFrame((state) => {
    const focusWeight = focused ? 1 : 0.26;
    const phaseRate = outcome.kind === 'scar' ? 6.2 : outcome.kind === 'verified' ? 2.4 : 1.6;
    const wave = reducedMotion ? 0.72 : 0.72 + 0.28 * (0.5 + 0.5 * Math.sin(state.clock.elapsedTime * phaseRate));
    const live = outcome.intensity * focusWeight * wave;

    if (haloRef.current) {
      const mat = haloRef.current.material as THREE.MeshBasicMaterial;
      mat.color.copy(imprintColor);
      mat.opacity = Math.min(0.42, outcome.ringOpacity * live);
      const scalePulse = reducedMotion ? 1 : 1 + live * (outcome.kind === 'scar' ? 0.05 : 0.09);
      haloRef.current.scale.set(scalePulse * 1.16, scalePulse * 0.74, 1);
    }

    if (scarRef.current) {
      const mat = scarRef.current.material as THREE.LineBasicMaterial;
      mat.color.copy(imprintColor);
      mat.opacity = Math.min(0.56, outcome.scarOpacity * live);
    }

    nodeRefs.current.forEach((node, index) => {
      if (!node) return;
      const mat = node.material as THREE.MeshBasicMaterial;
      const stagger = reducedMotion ? 0.85 : 0.7 + 0.3 * (0.5 + 0.5 * Math.sin(state.clock.elapsedTime * phaseRate + index));
      mat.color.copy(imprintColor);
      mat.opacity = Math.min(0.62, Math.max(outcome.ringOpacity, outcome.scarOpacity) * live * stagger);
      node.scale.setScalar(outcome.kind === 'scar' ? 0.75 + live * 0.3 : 0.68 + live * 0.42);
    });
  });

  if (outcome.kind === 'none' || outcome.intensity <= 0.001) return null;

  return (
    <>
      <mesh ref={haloRef} position={[0, 0, dimensions.thickness + 0.048]} renderOrder={11}>
        <torusGeometry args={[Math.min(dimensions.width, dimensions.height) * 0.32, 0.004, 8, 76]} />
        <meshBasicMaterial
          color={imprintColor}
          transparent
          opacity={0}
          blending={THREE.AdditiveBlending}
          depthWrite={false}
        />
      </mesh>
      <lineSegments ref={scarRef} geometry={scarGeometry} position={[0, 0, dimensions.thickness + 0.052]} renderOrder={12}>
        <lineBasicMaterial color={imprintColor} transparent opacity={0} />
      </lineSegments>
      {nodePositions.map((position, index) => (
        <mesh
          key={`outcome-imprint-node-${index}`}
          ref={(node) => {
            if (node) nodeRefs.current[index] = node;
          }}
          position={position}
          renderOrder={12}
        >
          <sphereGeometry args={[0.0105, 10, 8]} />
          <meshBasicMaterial
            color={imprintColor}
            transparent
            opacity={0}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
      ))}
    </>
  );
}
