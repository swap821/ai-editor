import { BEAD_COUNT, CONDUCTOR_BEAD_COUNT, CONDUCTOR_PUNCTA_PER_ROOT, POINTS, passSurfaceRaycast, skipDelegatedSurfaceRaycast } from './materializedTabConstants';
import { beginRetractingMaterializedTab, focusMaterializedTab } from '@/lib/tabStore';
import type { MaterializedTabRecord } from '@/lib/tabStore';
import * as THREE from 'three';
import { WorkspaceEdgeDust } from './materializedTab/WorkspaceEdgeDust';
import { LivingMembraneSkin, OrganPointFieldSkin, OutcomeImprintSkin, ReabsorbNode } from './MaterializedTabSkins';
import { Text } from '@react-three/drei';
import { WorkTabLiveDashboard } from './materializedTab/WorkTabLiveDashboard';
import { ApprovalActionButton } from './materializedTab/ApprovalActionButton';
import type { MaterializedTextPreview } from '@/lib/materializedTextPreview';
import type { RefObject } from 'react';
import type { VertebraConductorRoots } from '@/lib/vertebraConductorRoots';
import type { TurnMetabolismSnapshot } from '@/lib/turnMetabolism';
import type { OrganMaterialState } from '@/lib/organMaterialState';
import type { OutcomeImprintSnapshot } from '@/lib/outcomeImprint';
import type { MaterializedSurfacePose } from '@/lib/materializedSurfacePose';
import type { SurfaceShapeGrammar } from '@/lib/surfaceShapeGrammar';
import type { MaterializedSurfaceSkin } from '@/lib/materializedSurfaceSkin';
import type { SurfaceDial } from '@/lib/surfaceDialBus';
import type { SurfaceTheme } from '@/components/canvas/materializedTab/theme';

export interface MaterializedTabSurfaceInputs {
  approvalBusy: boolean;
  approvalOverflowLabel: string;
  approvalPreview: MaterializedTextPreview;
  beadRefs: RefObject<THREE.Mesh[]>;
  bodyRef: RefObject<THREE.Mesh | null>;
  buttonDisabled: boolean;
  conductor: VertebraConductorRoots;
  conductorBeadRefs: RefObject<THREE.Mesh[]>;
  conductorCoreRefs: RefObject<THREE.Mesh[]>;
  conductorGeometries: THREE.TubeGeometry[];
  conductorPunctaRefs: RefObject<THREE.Mesh[]>;
  conductorRefs: RefObject<THREE.Mesh[]>;
  contentOverflowLabel: string;
  contentPreview: MaterializedTextPreview;
  dimensions: { width: number; height: number; radius: number; thickness: number; htmlWidth: number; htmlHeight: number; tilt: [number, number, number]; };
  domWorkPlane: boolean;
  edgeDustRef: RefObject<THREE.ShaderMaterial | null>;
  focused: boolean;
  footerLabel: string;
  frameRef: RefObject<THREE.LineSegments | null>;
  gripNodeRefs: RefObject<THREE.Mesh[]>;
  handleApprove: () => Promise<void>;
  handleReject: () => Promise<void>;
  hasOutputPane: boolean;
  headerLabel: string;
  inputDisplay: string;
  interactive: boolean;
  isFocused: boolean;
  labelRef: RefObject<THREE.Object3D | null>;
  metabolism: TurnMetabolismSnapshot;
  metabolismColor: THREE.Color;
  organMaterial: OrganMaterialState;
  orientationRef: RefObject<THREE.Group | null>;
  outcome: OutcomeImprintSnapshot;
  pose: MaterializedSurfacePose;
  reducedMotion: boolean;
  revealedCount: number;
  rootNodeRef: RefObject<THREE.Mesh | null>;
  shapeGrammar: SurfaceShapeGrammar;
  skin: MaterializedSurfaceSkin;
  slabBodyGeometry: THREE.ExtrudeGeometry;
  slabFrameGeometry: THREE.EdgesGeometry<THREE.ShapeGeometry>;
  slabRef: RefObject<THREE.Group | null>;
  slabShape: THREE.Shape;
  slabShapeGeometry: THREE.ShapeGeometry;
  socketRef: RefObject<THREE.Mesh | null>;
  streaming: boolean;
  surfaceDial: SurfaceDial;
  surfaceRef: RefObject<THREE.Group | null>;
  tab: MaterializedTabRecord;
  theme: SurfaceTheme;
  tubeGeometry: THREE.TubeGeometry;
  tubeRef: RefObject<THREE.Mesh | null>;
  verifyOutputPreview: MaterializedTextPreview;
  verifyVerdict: "pass" | "fail" | undefined;
  waitingIndex: number;
}

export function MaterializedTabSurface({
  approvalBusy,
  approvalOverflowLabel,
  approvalPreview,
  beadRefs,
  bodyRef,
  buttonDisabled,
  conductor,
  conductorBeadRefs,
  conductorCoreRefs,
  conductorGeometries,
  conductorPunctaRefs,
  conductorRefs,
  contentOverflowLabel,
  contentPreview,
  dimensions,
  domWorkPlane,
  edgeDustRef,
  focused,
  footerLabel,
  frameRef,
  gripNodeRefs,
  handleApprove,
  handleReject,
  hasOutputPane,
  headerLabel,
  inputDisplay,
  interactive,
  isFocused,
  labelRef,
  metabolism,
  metabolismColor,
  organMaterial,
  orientationRef,
  outcome,
  pose,
  reducedMotion,
  revealedCount,
  rootNodeRef,
  shapeGrammar,
  skin,
  slabBodyGeometry,
  slabFrameGeometry,
  slabRef,
  slabShape,
  slabShapeGeometry,
  socketRef,
  streaming,
  surfaceDial,
  surfaceRef,
  tab,
  theme,
  tubeGeometry,
  tubeRef,
  verifyOutputPreview,
  verifyVerdict,
  waitingIndex,
}: MaterializedTabSurfaceInputs) {
  return (
    <group
      ref={surfaceRef}
      visible={!domWorkPlane}
      raycast={domWorkPlane ? skipDelegatedSurfaceRaycast : passSurfaceRaycast}
      onClick={(event) => {
        if (tab.kind === 'input' || domWorkPlane) return;
        event.stopPropagation();
        focusMaterializedTab(tab.id);
      }}
    >
      {/* The vertebra umbilical (spine -> panel) — kept. (Operator: the nerve to
          remove was the CORTEX one, not this vertebra cord.) */}
      <mesh ref={tubeRef} geometry={tubeGeometry} renderOrder={6} frustumCulled={false}>
        <meshStandardMaterial
          color={theme.reach.clone()}
          emissive={theme.reach.clone()}
          emissiveIntensity={1.02}
          roughness={0.18}
          metalness={0.22}
          transparent
          opacity={0.92}
        />
      </mesh>
    
      {/* Points being (poster phase 5): a state-tinted SOCKET glow at the vertebra
          this tab's umbilical roots on — "each vertebra seats a tab; nerves carry the
          state". The seat reads the tab's LIVE metabolism colour, so an occupied
          vertebra glows with its tab's status (thinking/working/complete/error). Sits
          on the visible cord via the same fused originLocal the umbilical starts from;
          additive, depthWrite off, so it adds light to the spine. */}
      {POINTS && (
        <mesh ref={socketRef} position={tab.originLocal} renderOrder={7} frustumCulled={false}>
          <sphereGeometry args={[0.05, 16, 12]} />
          <meshBasicMaterial
            color={metabolismColor}
            transparent
            opacity={0.85}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
      )}
    
      {/* Points being: keep ONLY the main umbilical (tubeRef above); drop the
          per-root tube fan + all the node/bead/puncta dots so the nerve reads
          as one clean filament (poster look). */}
      {!POINTS && (
      <>
      {conductorGeometries.map((geometry, index) => (
        <mesh
          key={`vertebra-conductor-core-${tab.id}-${conductor.roots[index]?.id ?? index}`}
          ref={(mesh) => {
            if (mesh) conductorCoreRefs.current[index] = mesh;
          }}
          geometry={geometry}
          renderOrder={4}
          frustumCulled={false}
        >
          <meshStandardMaterial
            color="#010308"
            emissive={conductor.actuator.secondaryTint}
            emissiveIntensity={0.18}
            roughness={0.24}
            metalness={0.12}
            transparent
            opacity={Math.min(0.28, (conductor.roots[index]?.opacity ?? 0) * 0.72)}
            depthWrite={false}
          />
        </mesh>
      ))}
    
      {conductorGeometries.map((geometry, index) => (
        <mesh
          key={`vertebra-conductor-${tab.id}-${conductor.roots[index]?.id ?? index}`}
          ref={(mesh) => {
            if (mesh) conductorRefs.current[index] = mesh;
          }}
          geometry={geometry}
          renderOrder={5}
          frustumCulled={false}
        >
          <meshBasicMaterial
            color={theme.reach.clone()}
            transparent
            opacity={conductor.roots[index]?.opacity ?? 0}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
      ))}
    
      {conductor.rootNode ? (
        <mesh ref={rootNodeRef} position={conductor.rootNode} renderOrder={6}>
          <sphereGeometry args={[0.018, 12, 10]} />
          <meshBasicMaterial
            color={conductor.actuator.tint}
            transparent
            opacity={conductor.nodeOpacity * pose.tubeOpacity}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
      ) : null}
    
      {conductor.gripNodes.map((position, index) => (
        <mesh
          key={`vertebra-grip-${tab.id}-${index}`}
          ref={(mesh) => {
            if (mesh) gripNodeRefs.current[index] = mesh;
          }}
          position={position}
          renderOrder={6}
        >
          <sphereGeometry args={[0.013, 10, 8]} />
          <meshBasicMaterial
            color={conductor.roots[index]?.tint ?? conductor.actuator.tint}
            transparent
            opacity={conductor.nodeOpacity * pose.tubeOpacity * 0.86}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
      ))}
    
      {Array.from({ length: Math.min(CONDUCTOR_BEAD_COUNT, conductor.roots.length) }, (_, index) => (
        <mesh
          key={`vertebra-conductor-bead-${tab.id}-${index}`}
          ref={(mesh) => {
            if (mesh) conductorBeadRefs.current[index] = mesh;
          }}
          renderOrder={7}
        >
          <sphereGeometry args={[0.0105, 10, 8]} />
          <meshBasicMaterial
            color={conductor.roots[index]?.tint ?? conductor.actuator.tint}
            transparent
            opacity={(conductor.roots[index]?.opacity ?? 0) * pose.tubeOpacity}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
      ))}
    
      {conductor.roots.flatMap((root, rootIndex) =>
        Array.from({ length: CONDUCTOR_PUNCTA_PER_ROOT }, (_, punctaIndex) => {
          const index = rootIndex * CONDUCTOR_PUNCTA_PER_ROOT + punctaIndex;
          return (
            <mesh
              key={`vertebra-root-puncta-${tab.id}-${root.id}-${punctaIndex}`}
              ref={(mesh) => {
                if (mesh) conductorPunctaRefs.current[index] = mesh;
              }}
              renderOrder={7}
            >
              <sphereGeometry args={[0.0085, 8, 6]} />
              <meshBasicMaterial
                color={root.tint}
                transparent
                opacity={0}
                blending={THREE.AdditiveBlending}
                depthWrite={false}
              />
            </mesh>
          );
        }),
      )}
      </>
      )}
    
      {Array.from({ length: BEAD_COUNT }, (_, index) => (
        <mesh
          key={`materialized-bead-${tab.id}-${index}`}
          ref={(mesh) => {
            if (mesh) beadRefs.current[index] = mesh;
          }}
          renderOrder={7}
        >
          <sphereGeometry args={[0.015, 12, 12]} />
          <meshBasicMaterial color={theme.reach.clone()} transparent opacity={0.76} />
        </mesh>
      ))}
    
      <group ref={orientationRef}>
        <group ref={slabRef} name={`gagos-workspace-${tab.id}`}>
          <group rotation={dimensions.tilt}>
            {POINTS && tab.kind === 'content' && !isFocused && waitingIndex < 2 &&
              <WorkspaceEdgeDust ref={edgeDustRef} shape={slabShape} depth={dimensions.thickness} reach={theme.reach} live={theme.live} />}
            <mesh ref={bodyRef} renderOrder={8}>
              <primitive object={slabBodyGeometry} attach="geometry" />
              {/* Points being (operator call 2026-06-23): a real DISPLAY the brain
                  holds up — a FLAT, fully-opaque, self-lit matte black TV screen
                  (you don't see void/brain through it). emissive==color at full
                  intensity = backlit-uniform regardless of scene lights; matte
                  (roughness 1 / no metal) kills the glassy sheen. depthWrite stays
                  on so it occludes. Mesh mode keeps the original translucent glass. */}
              <meshStandardMaterial
                color={POINTS ? '#1a1e27' : theme.body}
                emissive={POINTS ? '#1a1e27' : theme.outline}
                emissiveIntensity={POINTS ? 1 : 0.13}
                roughness={POINTS ? 1 : organMaterial.tissue.roughness}
                metalness={POINTS ? 0 : organMaterial.tissue.metalness}
                transparent={!POINTS}
                opacity={POINTS ? 1 : 0.88}
              />
            </mesh>
            {/* Step 3: soften the hard cyan border into a membrane RIM (was a crisp
                0.7 outline = the "card border" tell). Low opacity so the contour
                reads as a lit membrane edge, not a panel frame. */}
            <lineSegments
              ref={frameRef}
              geometry={slabFrameGeometry}
              position={[0, 0, dimensions.thickness + 0.001]}
              renderOrder={9}
            >
              {/* Points: a softened membrane RIM, not a neon frame (polish #2/#4:
                  "reduce generic cyan rectangle outline"). Still defined enough to
                  read the black screen on the black void, but the focused/active
                  surface keeps a brighter rim than waiting ones so hierarchy reads —
                  the dominant work surface, not a row of equal cards. */}
              <lineBasicMaterial
                color={POINTS ? theme.reach.clone() : theme.frame.clone()}
                transparent
                opacity={POINTS ? (isFocused ? 0.66 : 0.42) : surfaceDial.rimOpacity}
              />
            </lineSegments>
            {/* Points being: the membrane veins/dots + surface point-field dots
                are dropped by default so the slab reads as clean dark glass
                (poster look). The operator's window.__SURFACE dial un-gates them
                in the points being for live tissue tuning (default-off = no
                change); in mesh mode they always render. */}
            {(!POINTS || surfaceDial.membrane) && (
              <LivingMembraneSkin
                dimensions={dimensions}
                kind={tab.kind}
                material={organMaterial}
                metabolism={metabolism}
                outcome={outcome}
                shapeGrammar={shapeGrammar}
                skin={skin}
                surfaceGeometry={slabShapeGeometry}
                theme={theme}
                membraneScale={surfaceDial.membraneOpacity}
                veinScale={surfaceDial.veinOpacity}
                nodeScale={surfaceDial.nodeOpacity}
              />
            )}
            {(!POINTS || surfaceDial.pointSkin) && (
              <OrganPointFieldSkin
                dimensions={dimensions}
                focused={isFocused}
                kind={tab.kind}
                material={organMaterial}
                reducedMotion={reducedMotion}
                shapeGrammar={shapeGrammar}
                skin={skin}
              />
            )}
            {/* Points being: the OLD "tab is BUILT FROM POINTS" dotted-particle skin
                (border + interior grain) is RETIRED (operator call 2026-06-23) — it
                speckled the screen with dots. The tab is now a clean opaque TV
                screen, so no point-field skin. (Recoverable via the window.__SURFACE
                pointSkin dial below if ever wanted.) */}
            {POINTS && surfaceDial.pointSkin && tab.kind !== 'input' && (
              <OrganPointFieldSkin
                dimensions={dimensions}
                focused={isFocused}
                kind={tab.kind}
                material={organMaterial}
                reducedMotion={reducedMotion}
                shapeGrammar={shapeGrammar}
                skin={skin}
              />
            )}
            {tab.kind !== 'input' ? (
              <OutcomeImprintSkin
                dimensions={dimensions}
                focused={isFocused}
                outcome={outcome}
                reducedMotion={reducedMotion}
              />
            ) : null}
    
            {tab.kind === 'input' ? (
              <>
                <mesh position={[0, 0, dimensions.thickness + 0.006]} scale={[0.84, 0.56, 1]} renderOrder={9}>
                  <primitive object={slabShapeGeometry} attach="geometry" />
                  <meshBasicMaterial color={POINTS ? '#23272f' : theme.plate} transparent={!POINTS} opacity={POINTS ? 1 : skin.plateOpacity * organMaterial.tissue.plateOpacityScale} />
                </mesh>
                <Text
                  ref={labelRef}
                  position={[0, dimensions.height * 0.34, dimensions.thickness + 0.02]}
                  color={theme.header}
                  fontSize={0.036}
                  maxWidth={dimensions.width * 0.76}
                  anchorX="center"
                  anchorY="middle"
                  outlineWidth={0.003}
                  outlineColor={theme.outline}
                  renderOrder={10}
                >
                  {headerLabel}
                </Text>
                <Text
                  position={[-dimensions.width * 0.36, 0, dimensions.thickness + 0.022]}
                  color={theme.text}
                  fontSize={0.07}
                  maxWidth={dimensions.width * 0.72}
                  lineHeight={1.14}
                  anchorX="left"
                  anchorY="middle"
                  textAlign="left"
                  outlineWidth={0.004}
                  outlineColor={theme.outline}
                  renderOrder={10}
                >
                  {inputDisplay}
                </Text>
                <Text
                  position={[0, -dimensions.height * 0.34, dimensions.thickness + 0.02]}
                  color={theme.accent}
                  fontSize={0.03}
                  anchorX="center"
                  anchorY="middle"
                  outlineWidth={0.002}
                  outlineColor={theme.outline}
                  renderOrder={10}
                >
                  {footerLabel}
                </Text>
              </>
            ) : tab.kind === 'content' ? (
              <>
                <mesh position={[0, -0.01, dimensions.thickness + 0.006]} scale={[0.88, 0.72, 1]} renderOrder={9}>
                  <primitive object={slabShapeGeometry} attach="geometry" />
                  {/* Points: a solid dark backing so the luminous code READS (the
                      dark-glass body alone let the starfield bleed through). */}
                  <meshBasicMaterial color={POINTS ? '#23272f' : theme.plate} transparent={!POINTS} opacity={POINTS ? 1 : skin.plateOpacity * organMaterial.tissue.plateOpacityScale} />
                </mesh>
                {/* Points (#9 title readability): a solid dark title bar behind the
                    filename — the title sits just above the content well, right where
                    the spine plunges into the active panel, so without a backing it
                    collides with the roots. This reads it as a proper "titled screen"
                    (title bar + content well) = more intentionally art-directed. */}
                {POINTS && (
                  <mesh position={[0, dimensions.height * 0.38, dimensions.thickness + 0.007]} renderOrder={9}>
                    <planeGeometry args={[dimensions.width * 0.64, dimensions.height * 0.12]} />
                    <meshBasicMaterial color="#23272f" />
                  </mesh>
                )}
                <mesh position={[0, dimensions.height * 0.31, dimensions.thickness + 0.008]} renderOrder={9}>
                  <planeGeometry args={[dimensions.width * 0.78, dimensions.height * 0.1]} />
                  <meshBasicMaterial
                    color={theme.frame}
                    transparent
                    opacity={skin.headerBandOpacity * organMaterial.tissue.headerOpacityScale * surfaceDial.titleOpacity}
                  />
                </mesh>
                <Text
                  ref={labelRef}
                  position={[0, dimensions.height * 0.38, dimensions.thickness + 0.014]}
                  color={theme.header}
                  fontSize={0.048}
                  maxWidth={dimensions.width * 0.78}
                  anchorX="center"
                  anchorY="middle"
                  outlineWidth={0.003}
                  outlineColor={theme.outline}
                  renderOrder={10}
                >
                  {headerLabel}
                </Text>
                <Text
                  position={[-dimensions.width * 0.38, dimensions.height * 0.22, dimensions.thickness + 0.02]}
                  color={theme.accent}
                  fontSize={0.022}
                  anchorX="left"
                  anchorY="middle"
                  outlineWidth={0.002}
                  outlineColor={theme.outline}
                  renderOrder={10}
                >
                  {footerLabel}
                </Text>
                {streaming ? (
                  <Text
                    key={`writing-${tab.id}`}
                    position={[
                      -dimensions.width * 0.38,
                      dimensions.height * 0.16,
                      dimensions.thickness + 0.02,
                    ]}
                    color={POINTS ? theme.header : theme.text}
                    fontSize={POINTS ? 0.034 : 0.025}
                    anchorX="left"
                    anchorY="middle"
                    outlineWidth={0.0016}
                    outlineColor={theme.outline}
                    renderOrder={10}
                  >
                    {'writing...|'}
                  </Text>
                ) : null}
                {contentPreview.lines.slice(0, revealedCount).map((line, index, shown) => (
                  <Text
                    key={`content-line-${tab.id}-${index}`}
                    position={[
                      -dimensions.width * 0.38,
                      dimensions.height * 0.16 - index * (POINTS ? 0.046 : 0.035),
                      dimensions.thickness + 0.02,
                    ]}
                    color={POINTS ? theme.header : theme.text}
                    fontSize={POINTS ? 0.034 : 0.025}
                    anchorX="left"
                    anchorY="middle"
                    outlineWidth={0.0016}
                    outlineColor={theme.outline}
                    renderOrder={10}
                  >
                    {(line || ' ') +
                      (index === shown.length - 1 && revealedCount < contentPreview.lines.length
                        ? '▌'
                        : '')}
                  </Text>
                ))}
                {/* Poster phase 6: the FOCUSED work tab shows the work as it
                    happens — a live data-viz panel bound to the real metricsStore
                    (right half; code reads on the left). */}
                {/* Right half: live metrics by default — but the run OUTPUT when this
                    slab has a verify result (the work's result beats decoration). */}
                {focused && !hasOutputPane && (
                  <WorkTabLiveDashboard
                    width={dimensions.width}
                    height={dimensions.height}
                    z={dimensions.thickness + 0.02}
                    theme={theme}
                  />
                )}
                {/* PREVIEW: the work's RESULT — a verdict badge in the title band
                    (always-clear strip) + the multi-line run output on the right. */}
                {focused && verifyVerdict ? (
                  <Text
                    position={[0, dimensions.height * 0.3, dimensions.thickness + 0.018]}
                    color={verifyVerdict === 'pass' ? '#54f0a0' : '#ff8a8a'}
                    fontSize={POINTS ? 0.026 : 0.02}
                    anchorX="center"
                    anchorY="middle"
                    maxWidth={dimensions.width * 0.72}
                    outlineWidth={0.0016}
                    outlineColor={theme.outline}
                    renderOrder={11}
                  >
                    {verifyVerdict === 'pass' ? 'verified' : 'failed'}
                  </Text>
                ) : null}
                {focused && hasOutputPane ? (
                  <group>
                    <Text
                      position={[dimensions.width * 0.08, dimensions.height * 0.2, dimensions.thickness + 0.02]}
                      color={theme.muted}
                      fontSize={0.018}
                      anchorX="left"
                      anchorY="middle"
                      outlineWidth={0.0014}
                      outlineColor={theme.outline}
                      renderOrder={11}
                    >
                      OUTPUT
                    </Text>
                    {verifyOutputPreview.lines.map((line, i) => (
                      <Text
                        key={`out-${tab.id}-${i}`}
                        position={[
                          dimensions.width * 0.08,
                          dimensions.height * 0.13 - i * (POINTS ? 0.04 : 0.031),
                          dimensions.thickness + 0.02,
                        ]}
                        color={verifyVerdict === 'pass' ? '#bdeedd' : '#f3c0c0'}
                        fontSize={POINTS ? 0.024 : 0.018}
                        anchorX="left"
                        anchorY="middle"
                        maxWidth={dimensions.width * 0.42}
                        outlineWidth={0.0014}
                        outlineColor={theme.outline}
                        renderOrder={11}
                      >
                        {line || ' '}
                      </Text>
                    ))}
                  </group>
                ) : null}
                <Text
                  position={[0, -dimensions.height * 0.42, dimensions.thickness + 0.014]}
                  color={theme.muted}
                  fontSize={0.024}
                  anchorX="center"
                  anchorY="middle"
                  outlineWidth={0.0016}
                  outlineColor={theme.outline}
                  renderOrder={10}
                >
                  {contentOverflowLabel}
                </Text>
                {!POINTS && (
                  <ReabsorbNode
                    position={[dimensions.width * 0.45, dimensions.height * 0.4, dimensions.thickness + 0.04]}
                    color={theme.text}
                    disabled={!interactive}
                    onActivate={() => beginRetractingMaterializedTab(tab.id)}
                  />
                )}
              </>
            ) : (
              <>
                <mesh position={[0, 0, dimensions.thickness + 0.006]} scale={[0.86, 0.62, 1]} renderOrder={9}>
                  <primitive object={slabShapeGeometry} attach="geometry" />
                  <meshBasicMaterial color={POINTS ? '#23272f' : theme.plate} transparent={!POINTS} opacity={POINTS ? 1 : skin.plateOpacity * organMaterial.tissue.plateOpacityScale} />
                </mesh>
                <Text
                  ref={labelRef}
                  position={[0, dimensions.height * 0.38, dimensions.thickness + 0.014]}
                  color={theme.header}
                  fontSize={0.048}
                  maxWidth={dimensions.width * 0.78}
                  anchorX="center"
                  anchorY="middle"
                  outlineWidth={0.003}
                  outlineColor={theme.outline}
                  renderOrder={10}
                >
                  {headerLabel}
                </Text>
                <Text
                  position={[-dimensions.width * 0.36, dimensions.height * 0.21, dimensions.thickness + 0.02]}
                  color={theme.text}
                  fontSize={0.033}
                  maxWidth={dimensions.width * 0.68}
                  lineHeight={1.18}
                  anchorX="left"
                  anchorY="middle"
                  textAlign="left"
                  outlineWidth={0.0024}
                  outlineColor={theme.outline}
                  renderOrder={10}
                >
                  {tab.approval?.summary || 'Approval required'}
                </Text>
                {tab.approval?.explanation ? (
                  <Text
                    position={[-dimensions.width * 0.36, dimensions.height * 0.12, dimensions.thickness + 0.02]}
                    color={theme.accent}
                    fontSize={0.021}
                    maxWidth={dimensions.width * 0.68}
                    lineHeight={1.25}
                    anchorX="left"
                    anchorY="middle"
                    textAlign="left"
                    outlineWidth={0.0016}
                    outlineColor={theme.outline}
                    renderOrder={10}
                  >
                    {tab.approval.explanation}
                  </Text>
                ) : null}
                {approvalPreview.lines.map((line, index) => (
                  <Text
                    key={`approval-line-${tab.id}-${index}`}
                    position={[
                      -dimensions.width * 0.36,
                      dimensions.height * 0.01 - index * 0.031,
                      dimensions.thickness + 0.02,
                    ]}
                    color={theme.text}
                    fontSize={0.02}
                    anchorX="left"
                    anchorY="middle"
                    outlineWidth={0.0016}
                    outlineColor={theme.outline}
                    renderOrder={10}
                  >
                    {line || ' '}
                  </Text>
                ))}
                <Text
                  position={[0, -dimensions.height * 0.42, dimensions.thickness + 0.014]}
                  color={theme.muted}
                  fontSize={0.024}
                  anchorX="center"
                  anchorY="middle"
                  outlineWidth={0.0014}
                  outlineColor={theme.outline}
                  renderOrder={10}
                >
                  {approvalOverflowLabel}
                </Text>
                {tab.kind === 'approval' ? (
                  <>
                    <ApprovalActionButton
                      label={approvalBusy ? 'WORKING' : 'APPROVE'}
                      position={[-0.32, -dimensions.height * 0.36, dimensions.thickness + 0.048]}
                      fill="#2d8f79"
                      outline="#75f2d0"
                      disabled={buttonDisabled}
                      onActivate={() => {
                        void handleApprove();
                      }}
                    />
                    <ApprovalActionButton
                      label={approvalBusy ? 'WAIT' : 'REJECT'}
                      position={[0.32, -dimensions.height * 0.36, dimensions.thickness + 0.048]}
                      fill="#9d4257"
                      outline="#ff8aa2"
                      disabled={buttonDisabled}
                      onActivate={() => {
                        void handleReject();
                      }}
                    />
                    {!POINTS && (
                      <ReabsorbNode
                        position={[dimensions.width * 0.45, dimensions.height * 0.4, dimensions.thickness + 0.04]}
                        color={theme.text}
                        disabled={!interactive || approvalBusy}
                        onActivate={() => beginRetractingMaterializedTab(tab.id)}
                      />
                    )}
                  </>
                ) : null}
              </>
            )}
          </group>
        </group>
      </group>
    </group>
  );
}
