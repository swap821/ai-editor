import { useEffect } from 'react';
import { getPendingApproval, subscribePendingApproval, type PendingApproval } from '@/lib/aiosAdapter';
import { deriveAnatomicalConductor } from '@/lib/anatomicalConductor';
import { subscribeCognition } from '@/lib/cognitionBus';
import {
  getCompletionReflexSnapshot,
  ingestCompletionReflexEvent,
  markCompletionReflexReabsorbing,
  useCompletionReflex,
} from '@/lib/completionReflex';
import {
  getApprovalSurfacePlacement,
  getContentSurfacePlacement,
  getInputSurfacePlacement,
  selectNextAvailableVertebraSeat,
} from '@/lib/materializedSurfaceAnchors';
import { deriveMaterializedSurfacePose } from '@/lib/materializedSurfacePose';
import { getOutcomeImprintSnapshot, useOutcomeImprint } from '@/lib/outcomeImprint';
import { deriveAnatomicalRootSystem } from '@/lib/anatomicalRootSystem';
import { deriveOrganMaterialState } from '@/lib/organMaterialState';
import { deriveOrganismLifecycle } from '@/lib/organismLifecycle';
import { deriveBodyPosture, type PhysicalBodyProjection } from '@/lib/bodyPosture';
import { setOrganismPhase } from '@/lib/organismPhaseBus';
import { deriveSpinalRootActuator } from '@/lib/spinalRootActuator';
import { deriveSurfaceShapeGrammar, SURFACE_SHAPE_DIMENSIONS } from '@/lib/surfaceShapeGrammar';
import {
  beginRetractingMaterializedTab,
  focusMaterializedTab,
  focusNextMaterializedTab,
  focusPreviousMaterializedTab,
  getFocusedMaterializedTab,
  getMaterializedTabByKind,
  getOccupiedVertebraSeats,
  getTabStoreSnapshot,
  isWorkMaterializationClaimed,
  showApprovalSurface,
  showContentSurface,
  updateMaterializedTab,
  upsertInputSurface,
  useTabStore,
  type MaterializedApprovalSurface,
  type MaterializedTabContent,
} from '@/lib/tabStore';
import { deriveLivingOrchestration } from '@/lib/livingOrchestrator';

import { getTurnMetabolismSnapshot, useTurnMetabolism } from '@/lib/turnMetabolism';
import AnatomicalConductorOverlay from './AnatomicalConductorOverlay';
import AttentionConductionPulse from './AttentionConductionPulse';
import CompletionMemoryBead from './CompletionMemoryBead';
import MaterializedTab from './MaterializedTab';
import ReabsorptionParticles from './ReabsorptionParticles';
import { readBeingMode } from '@/lib/beingMode';
import { POINTS_REABSORPTION_MS } from '@/lib/reabsorptionTiming';

// Point-field being: the per-tab umbilical (MaterializedTab) + the conversation/
// completion postures cover conduction. The anatomical conductor and the
// completion bead draw at body-local coords (the mesh spine; a slab's
// body-local target, where camera-held point-field slabs are not), so they
// stay off here. The attention pulse runs seat to seat on the fused cord.
const POINTS = readBeingMode() === 'points';

const DEV_STUB_CONTENT: MaterializedTabContent = {
  code: "export function hello(name = 'GAGOS') {\n  return `Hello, ${name}`;\n}\n",
  language: 'javascript',
  filepath: 'hello.js',
};

function normalizeContent(content: MaterializedTabContent | null): MaterializedTabContent | null {
  if (!content) return null;
  const code = String(content.code ?? '');
  if (!code.trim()) return null;
  return {
    code,
    language: String(content.language ?? 'text'),
    filepath: String(content.filepath ?? 'materialized.txt'),
    ...(Number.isSafeInteger(content.sourceEventId) && content.sourceEventId! >= 0
      ? { sourceEventId: content.sourceEventId } : {}),
  };
}

function normalizeApproval(pending: PendingApproval | null): MaterializedApprovalSurface | null {
  if (!pending) return null;
  return {
    requestRef: 'conversation-approval',
    summary: String(pending.summary ?? 'Approval required'),
    explanation: String(pending.explanation ?? ''),
    diff: String(pending.diff ?? ''),
    command: String(pending.command ?? ''),
    kindLabel: String(pending.kind ?? 'other'),
    filepath: String(pending.filepath ?? ''),
    content: String(pending.content ?? ''),
  };
}

function reabsorbInputSurface(): void {
  const input = getMaterializedTabByKind('input');
  if (input?.kind === 'input' && input.lifecycle !== 'retracting') {
    beginRetractingMaterializedTab(input.id);
  }
}

export default function MaterializationLayer({ reducedMotion, physical, breathRef }: { reducedMotion: boolean; physical?: PhysicalBodyProjection; breathRef?: { value: number } }) {
  const { tabs: retainedTabs, panels, focusId, attention } = useTabStore();
  // Readable overflow work has no free body anchor. Keep it in the DOM, not
  // an overlapping surface or a fictitious anatomical conduction.
  const tabs = retainedTabs.filter((tab) => !tab.recoverySeatPending);
  const metabolism = useTurnMetabolism();
  const outcome = useOutcomeImprint();
  const completion = useCompletionReflex();

  useEffect(
    () =>
      subscribeCognition((event) => {
        ingestCompletionReflexEvent(event, getFocusedMaterializedTab());
      }),
    [],
  );

  useEffect(
    () =>
      subscribeCognition((event) => {
        if (event.type !== 'knowledge-acquired' || event.label !== 'CODE EMITTED') return;
        // GagosChrome owns work materialization during its turn; skip so we don't
        // spawn a duplicate of the tab it will create from the same code emission.
        if (isWorkMaterializationClaimed()) return;
        // Only this admitted reaction owns its code. A shared cache may
        // belong to another request; a lore-only signal carries no artifact.
        const data = event.data;
        if (typeof data?.code !== 'string') return;
        const filepath = typeof data.filepath === 'string' ? data.filepath : '';
        const sourceEventId = typeof data.eventCursor === 'number'
          && Number.isSafeInteger(data.eventCursor) && data.eventCursor >= 0 ? data.eventCursor : undefined;
        if (!filepath.trim() && sourceEventId === undefined) return;
        const content = normalizeContent({
          code: data.code, language: typeof data.language === 'string' ? data.language : 'text',
          filepath, sourceEventId,
        });
        if (!content) return;
        // Passive observations may refresh a saved result, never undo Close.
        // Intentional submissions/reopening still use the existing store paths.
        const saved = getTabStoreSnapshot().recoverableTabs?.find((tab) => tab.kind === 'content'
          && tab.content?.filepath === content.filepath
          && (Boolean(content.filepath.trim()) || tab.content.sourceEventId === content.sourceEventId));
        if (saved) {
          updateMaterializedTab(saved.id, { content });
          return;
        }
        // Code is not permission settlement. Only the pending-approval owner
        // may retire that surface; it also keeps its occupied body anchor.
        const occupied = getOccupiedVertebraSeats();
        const candidateSeat = selectNextAvailableVertebraSeat(occupied);
        const seatIndex = occupied.includes(candidateSeat) ? null : candidateSeat;
        reabsorbInputSurface();
        showContentSurface(content, seatIndex === null
          ? { seatIndex: null, recoverySeatPending: true }
          : getContentSurfacePlacement(seatIndex));
      }),
    [],
  );

  useEffect(
    () =>
      subscribePendingApproval((pending) => {
        const approval = normalizeApproval(pending);
        if (approval) {
          const current = getMaterializedTabByKind('approval');
          const occupied = getOccupiedVertebraSeats();
          const seatIndex = current?.seatIndex ?? selectNextAvailableVertebraSeat(occupied);
          // The allocator's legacy fallback can be occupied at capacity. Keep
          // the real decision in the DOM without inventing an anatomical seat.
          const available = current?.seatIndex === seatIndex || !occupied.includes(seatIndex);
          reabsorbInputSurface();
          showApprovalSurface(approval, available ? getApprovalSurfacePlacement(seatIndex) : { seatIndex: null });
          return;
        }
        const current = getMaterializedTabByKind('approval');
        if (current?.kind === 'approval' && current.approval?.requestRef !== 'dev-approval') {
          beginRetractingMaterializedTab(current.id);
        }
      }),
    [],
  );

  // Attach an unseated, still-pending decision as soon as a real seat is free.
  // A closing surface retains its seat until its existing retirement finishes.
  useEffect(() => {
    const current = retainedTabs.find(tab => tab.kind === 'approval' && tab.lifecycle !== 'retracting'
      && tab.seatIndex === null && tab.approval?.requestRef === 'conversation-approval');
    if (!current || !getPendingApproval()) return;
    const occupied = getOccupiedVertebraSeats();
    const seat = selectNextAvailableVertebraSeat(occupied);
    if (occupied.includes(seat)) return;
    updateMaterializedTab(current.id, { ...getApprovalSurfacePlacement(seat), lifecycle: 'reaching', phaseStartedAt: performance.now() });
  }, [retainedTabs, panels]);

  useEffect(() => {
    if (completion.state !== 'settling' || !completion.targetId) return;
    const target = tabs.find((tab) => tab.id === completion.targetId);
    // Completion is a presentation cue, not permission to close a result.
    // Follow an explicit dismissal; never let its timer remove readable work.
    if (target?.lifecycle === 'retracting') markCompletionReflexReabsorbing(target.id);
  }, [completion.state, completion.targetId, tabs]);

  useEffect(() => {
    if (process.env.NODE_ENV === 'production') return undefined;
    const host = window as typeof window & {
      __materializeTab?: (content?: Partial<MaterializedTabContent>) => unknown;
      __materializeInput?: (text?: string) => unknown;
      __materializeApproval?: (partial?: Partial<MaterializedApprovalSurface>) => unknown;
      __demo?: (name: string) => unknown;
      __focusMaterializedTab?: (id: string) => void;
      __conductNextMaterializedTab?: () => unknown;
      __conductPreviousMaterializedTab?: () => unknown;
      __reabsorbMaterializedTab?: (id?: string) => void;
      __getMaterializedTabs?: typeof getTabStoreSnapshot;
      __getLivingOrchestration?: () => ReturnType<typeof deriveLivingOrchestration>;
      __getTurnMetabolism?: typeof getTurnMetabolismSnapshot;
      __getOutcomeImprint?: typeof getOutcomeImprintSnapshot;
      __getCompletionReflex?: typeof getCompletionReflexSnapshot;
      __getAnatomicalConductor?: () => ReturnType<typeof deriveAnatomicalConductor>;
      __getAnatomicalRootSystem?: () => ReturnType<typeof deriveAnatomicalRootSystem>;
      __getOrganismLifecycle?: () => ReturnType<typeof deriveOrganismLifecycle>;
      __getSpinalRootActuators?: () => unknown;
      __getOrganMaterialStates?: () => unknown;
      __getSurfaceShapeGrammars?: () => unknown;
    };
    host.__materializeTab = (content = {}) => {
      const next = normalizeContent({
        ...DEV_STUB_CONTENT,
        ...content,
      });
      if (!next) return null;
      const seatIndex = selectNextAvailableVertebraSeat(getOccupiedVertebraSeats());
      reabsorbInputSurface();
      return showContentSurface(next, getContentSurfacePlacement(seatIndex));
    };
    host.__materializeInput = (text = 'build a living input surface') => {
      return upsertInputSurface(text, getInputSurfacePlacement());
    };
    host.__materializeApproval = (partial = {}) => {
      const seatIndex = selectNextAvailableVertebraSeat(getOccupiedVertebraSeats());
      reabsorbInputSurface();
      return showApprovalSurface(
        {
          requestRef: 'dev-approval',
          summary: 'Approval required to materialize demo.py',
          explanation: 'Dev-only approval surface for embodied review.',
          diff: '+export const demo = true;\n',
          command: '',
          kindLabel: 'create',
          filepath: 'demo.py',
          content: 'export const demo = true;\n',
          ...partial,
        },
        getApprovalSurfacePlacement(seatIndex),
      );
    };
    host.__getMaterializedTabs = getTabStoreSnapshot;
    host.__focusMaterializedTab = focusMaterializedTab;
    host.__conductNextMaterializedTab = focusNextMaterializedTab;
    host.__conductPreviousMaterializedTab = focusPreviousMaterializedTab;
    host.__reabsorbMaterializedTab = beginRetractingMaterializedTab;

    host.__getLivingOrchestration = () => deriveLivingOrchestration(getTabStoreSnapshot());
    host.__getTurnMetabolism = getTurnMetabolismSnapshot;
    host.__getOutcomeImprint = getOutcomeImprintSnapshot;
    host.__getCompletionReflex = getCompletionReflexSnapshot;
    host.__getAnatomicalConductor = () => {
      const snapshot = getTabStoreSnapshot();
      const orchestration = deriveLivingOrchestration(snapshot);
      return deriveAnatomicalConductor({ tabs: snapshot.tabs, orchestration });
    };
    host.__getAnatomicalRootSystem = () => {
      const snapshot = getTabStoreSnapshot();
      const orchestration = deriveLivingOrchestration(snapshot);
      return deriveAnatomicalRootSystem({
        surfaces: orchestration.surfaces,
        metabolism: getTurnMetabolismSnapshot(),
        outcome: getOutcomeImprintSnapshot(),
      });
    };
    host.__getOrganismLifecycle = () => {
      const snapshot = getTabStoreSnapshot();
      const orchestration = deriveLivingOrchestration(snapshot);
      const currentMetabolism = getTurnMetabolismSnapshot();
      const currentOutcome = getOutcomeImprintSnapshot();
      const currentCompletion = getCompletionReflexSnapshot();
      const currentRootSystem = deriveAnatomicalRootSystem({
        surfaces: orchestration.surfaces,
        metabolism: currentMetabolism,
        outcome: currentOutcome,
      });
      return deriveOrganismLifecycle({
        orchestration,
        metabolism: currentMetabolism,
        outcome: currentOutcome,
        completion: currentCompletion,
        rootSystem: currentRootSystem,
      });
    };
    host.__getSpinalRootActuators = () => {
      const snapshot = getTabStoreSnapshot();
      const orchestration = deriveLivingOrchestration(snapshot);
      const currentMetabolism = getTurnMetabolismSnapshot();
      const currentOutcome = getOutcomeImprintSnapshot();
      return orchestration.surfaces.map(({ tab, focused, waitingIndex, role }) => ({
        id: tab.id,
        kind: tab.kind,
        lifecycle: tab.lifecycle,
        surfaceRole: role,
        ...deriveSpinalRootActuator({
          kind: tab.kind,
          lifecycle: tab.lifecycle,
          focused,
          waitingIndex,
          metabolism: currentMetabolism,
          outcome: currentOutcome,
        }),
      }));
    };
    host.__getOrganMaterialStates = () => {
      const snapshot = getTabStoreSnapshot();
      const orchestration = deriveLivingOrchestration(snapshot);
      const currentMetabolism = getTurnMetabolismSnapshot();
      const currentOutcome = getOutcomeImprintSnapshot();
      return orchestration.surfaces.map(({ tab, focused, waitingIndex, role }) => {
        const isFocused = tab.kind === 'input' || focused;
        const actuator = deriveSpinalRootActuator({
          kind: tab.kind,
          lifecycle: tab.lifecycle,
          focused: isFocused,
          waitingIndex,
          metabolism: currentMetabolism,
          outcome: currentOutcome,
        });
        return {
          id: tab.id,
          kind: tab.kind,
          lifecycle: tab.lifecycle,
          surfaceRole: role,
          ...deriveOrganMaterialState({
            kind: tab.kind,
            lifecycle: tab.lifecycle,
            focused: isFocused,
            waitingIndex,
            metabolism: currentMetabolism,
            outcome: currentOutcome,
            actuator,
          }),
        };
      });
    };
    host.__getSurfaceShapeGrammars = () => {
      const snapshot = getTabStoreSnapshot();
      const orchestration = deriveLivingOrchestration(snapshot);
      const currentMetabolism = getTurnMetabolismSnapshot();
      const currentOutcome = getOutcomeImprintSnapshot();
      return orchestration.surfaces.map(({ tab, focused, waitingIndex, role }) => {
        const isFocused = tab.kind === 'input' || focused;
        const pose = deriveMaterializedSurfacePose({
          kind: tab.kind,
          focused: isFocused,
          targetLocal: tab.targetLocal,
          waitingIndex,
        });
        const actuator = deriveSpinalRootActuator({
          kind: tab.kind,
          lifecycle: tab.lifecycle,
          focused: isFocused,
          waitingIndex,
          metabolism: currentMetabolism,
          outcome: currentOutcome,
        });
        const material = deriveOrganMaterialState({
          kind: tab.kind,
          lifecycle: tab.lifecycle,
          focused: isFocused,
          waitingIndex,
          metabolism: currentMetabolism,
          outcome: currentOutcome,
          actuator,
        });
        return {
          id: tab.id,
          kind: tab.kind,
          lifecycle: tab.lifecycle,
          surfaceRole: role,
          ...deriveSurfaceShapeGrammar({
            kind: tab.kind,
            lifecycle: tab.lifecycle,
            focused: isFocused,
            waitingIndex,
            role: material.role,
            originLocal: tab.originLocal,
            targetLocal: pose.targetLocal,
            dimensions: SURFACE_SHAPE_DIMENSIONS[tab.kind],
            rootGripCount: tab.kind === 'input' ? 0 : 4,
            actuator,
          }),
        };
      });
    };
    return () => {
      delete host.__materializeTab;
      delete host.__materializeInput;
      delete host.__materializeApproval;
      delete host.__demo;
      delete host.__focusMaterializedTab;
      delete host.__conductNextMaterializedTab;
      delete host.__conductPreviousMaterializedTab;
      delete host.__reabsorbMaterializedTab;
      delete host.__getMaterializedTabs;
      delete host.__getLivingOrchestration;
      delete host.__getTurnMetabolism;
      delete host.__getOutcomeImprint;
      delete host.__getCompletionReflex;
      delete host.__getAnatomicalConductor;
      delete host.__getAnatomicalRootSystem;
      delete host.__getOrganismLifecycle;
      delete host.__getSpinalRootActuators;
      delete host.__getOrganMaterialStates;
      delete host.__getSurfaceShapeGrammars;
    };
  }, []);

  const orchestration = deriveLivingOrchestration({ tabs, focusId, attention });
  // This count is only the render-placement budget, not active/admitted work.
  // A still-painted retiring slab must reserve its row until it disappears.
  const paintedWorkspaceCount = tabs.filter(tab => tab.kind !== 'input' && tab.seatIndex !== null).length;
  const paintedWaitingCount = orchestration.surfaces.filter(({ tab, focused }) => tab.kind !== 'input' && tab.seatIndex !== null && !focused).length;
  const anatomy = deriveAnatomicalConductor({ tabs, orchestration });
  const rootSystem = deriveAnatomicalRootSystem({ surfaces: orchestration.surfaces, metabolism, outcome });
  const organism = deriveOrganismLifecycle({ orchestration, metabolism, outcome, completion, rootSystem });
  const completionVisible = organism.completionState !== 'idle' && organism.completionState !== 'held';

  // Publish the live phase to the scene-root frame loop (drives the spectral-v1
  // body posture color/flow). Hook stays above the early return so it runs every
  // render, including at rest when this layer renders nothing.
  useEffect(() => {
    setOrganismPhase(organism.phase);
  }, [organism.phase]);

  const bodyPosture = deriveBodyPosture({ phase: organism.phase, physical });

  if (orchestration.surfaces.length === 0 && !completionVisible) return null;

  return (
    <>
      {!POINTS && (
        <>
          <AnatomicalConductorOverlay anatomy={anatomy} rootSystem={rootSystem} reducedMotion={reducedMotion} bodyPosture={bodyPosture} />
          <CompletionMemoryBead reflex={completion} reducedMotion={reducedMotion} />
        </>
      )}
      {/* Phase O: attention moving between tabs travels the spine as a bead,
          vertebra to vertebra. Its path is built from the tabs' seats, which
          are already on the fused cord in the points being. */}
      <AttentionConductionPulse tabs={tabs} attention={orchestration.attention} reducedMotion={reducedMotion} />
      {/* The input surface is brainstem-anatomy and is rendered by BrainstemIntake
          (the brainstem owns intake). The vertebra-seated work/approval/content
          surfaces are rendered here. Excluding kind:'input' collapses the former
          duplicate input render (one renderer per surface). */}
      {orchestration.surfaces
        .filter(({ tab }) => tab.kind !== 'input' && tab.seatIndex !== null)
        .map(({ tab, focused, waitingIndex }) => (
          <MaterializedTab
            key={tab.id}
            tab={tab}
            reducedMotion={reducedMotion}
            breathRef={breathRef}
            focused={focused}
            waitingIndex={waitingIndex}
            workspaceCount={paintedWorkspaceCount}
            paintedWaitingCount={paintedWaitingCount}
            wholeBodyClearance={orchestration.focusId === null}
            posture={bodyPosture}
            metabolism={metabolism}
            outcome={outcome}
          />
        ))}
      {/* CorticalNerve (cortex -> work surface) REMOVED (operator call 2026-06-23):
          the nerve reaching from the brain cortex to the panel read as weird. The
          tab keeps its vertebra umbilical; only this extra cortical reach is gone. */}
      {/* Phase 7: a retracting work slab dissolves into motes that stream up the
          spine back into the brain (points being). */}
      {POINTS &&
        orchestration.surfaces
          .filter(({ tab }) => tab.kind !== 'input' && tab.seatIndex !== null && tab.lifecycle === 'retracting')
          .map(({ tab }) => (
            <ReabsorptionParticles
              key={`reabsorb-${tab.id}`}
              origin={tab.originLocal}
              seatIndex={tab.seatIndex}
              startedAt={tab.phaseStartedAt}
              durationMs={POINTS_REABSORPTION_MS}
              color={completion.tint}
              reducedMotion={reducedMotion}
            />
          ))}
    </>
  );
}
