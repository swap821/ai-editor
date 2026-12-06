import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import GagosChrome from './GagosChrome';

const state = vi.hoisted(() => ({
  stopped: false,
  pending: null,
  stopTurn: vi.fn(),
}));

vi.mock('../livingMirror/CompactWorkingChrome', () => ({
  CompactWorkingChrome: ({ children }) => <div>{children}</div>,
}));
vi.mock('../livingMirror/compactChromeFocus', () => ({ restoreCompactControlFocus: vi.fn() }));
vi.mock('../superbrain/lib/aiosAdapter', () => ({
  getPendingApproval: vi.fn(),
  previewIntent: vi.fn(),
  fetchOnboardingState: vi.fn(() => new Promise(() => {})),
  getSwarmMode: () => false,
}));
vi.mock('./swarmCognitionBridge', () => ({ initSwarmCognitionBridge: () => () => {} }));
vi.mock('../superbrain/components/ui/ApprovalPanel', () => ({ default: () => <div>Expert approval</div> }));
vi.mock('../livingMirror/ExpertAccountDialog', () => ({ ExpertAccountDialog: () => null }));
vi.mock('../superbrain/lib/sovereignIdentity', () => ({
  refreshSovereignStatus: vi.fn(),
  subscribeSovereignStatus: () => () => {},
}));
vi.mock('../superbrain/lib/swarmHUDStore', () => ({ subscribeSwarmHUD: () => () => {} }));
vi.mock('./spineFlashBridge', () => ({ triggerSpineFlash: vi.fn() }));
vi.mock('./voiceSpeak', () => ({ useVoiceSpeak: () => ({}) }));
vi.mock('../superbrain/lib/commandDockState', () => ({ deriveCommandDockState: () => ({}) }));
vi.mock('../superbrain/lib/intentRouting', () => ({ isWorkIntent: () => false }));
vi.mock('../superbrain/lib/reducedMotion', () => ({ useReducedMotion: () => false }));
vi.mock('../superbrain/lib/tabStore', () => ({
  useTabStore: () => ({ tabs: [] }),
  updateMaterializedTab: vi.fn(),
  beginRetractingMaterializedTab: vi.fn(),
  focusMaterializedTab: vi.fn(),
  getTabStoreSnapshot: () => ({ tabs: [] }),
  reopenMaterializedTab: vi.fn(),
  setWorkResultOutcome: vi.fn(),
}));
vi.mock('../config', () => ({ API_BASE: '' }));
vi.mock('./hooks/useCognitionBus', () => ({
  useCognitionBus: () => ({
    brainChip: {},
    pendingApproval: state.pending,
    convPhase: 'idle',
    setPendingApproval: vi.fn(),
  }),
}));
vi.mock('./hooks/useWorkMaterialization', () => ({
  useWorkMaterialization: () => ({
    messages: [],
    pushMessage: vi.fn(),
    draft: '',
    stopTurn: state.stopTurn,
    writingTabIdRef: { current: null },
    workTabIdsRef: { current: [] },
    turnTokenRef: { current: 0 },
  }),
  extractStreamingCode: vi.fn(),
}));
vi.mock('./hooks/useVoiceInput', () => ({
  useVoiceInput: () => ({ backendVoice: {}, voiceState: 'idle' }),
}));
vi.mock('../livingMirror/ExperienceModeSwitch', () => ({
  ExperienceModeSwitch: () => null,
}));
vi.mock('../livingMirror/experience/workspaceVisibility', () => ({ isWorkspacePanelVisible: () => false }));
vi.mock('../livingMirror/GuidedApprovalPanel', () => ({
  default: () => <div>Guided approval</div>,
}));
vi.mock('../livingMirror/GuidedAccountPanel', () => ({ GuidedAccountPanel: () => null }));
vi.mock('../livingMirror/voicePresentation', () => ({
  presentVoiceStatus: () => ({ status: '' }),
  voiceStatusNeedsAttention: () => false,
}));
vi.mock('../livingMirror/experience/receipts', () => ({ deriveReceipt: vi.fn() }));
vi.mock('../livingMirror/being/useBeingPresentation', () => ({
  useBeingPresentation: () => ({ signals: state.stopped ? ['emergency-stop'] : [] }),
}));
vi.mock('../livingMirror/being/presentationFromStores', () => ({ beingStatusText: () => '' }));
vi.mock('../livingMirror/emergencyStopPresentation', () => ({
  useEmergencyStopPresentation: () => 'clear',
}));
vi.mock('./gagosChromeHelpers', () => ({
  HINT_DISMISSED_KEY: 'hint-dismissed',
  CHAT_MODELS: [{ id: undefined, name: 'Local' }],
  chatModelEntry: () => ({ id: undefined, name: 'Local' }),
}));
vi.mock('./GagosChromeParts', () => ({
  ExpertSwarmHUD: () => null,
  ExpertCouncilDashboard: () => null,
  ExpertOperatorProfileCard: () => null,
  ExpertTrustHalo: () => null,
}));
vi.mock('./GagosConversation', () => ({
  GagosConversation: ({ inputRef, emergencyStopped }) => (
    <div>
      <input ref={inputRef} aria-label="Chat input" />
      <span>{emergencyStopped ? 'Requests blocked' : 'Requests available'}</span>
    </div>
  ),
}));
vi.mock('./approvalSettlement', () => ({ makeApprovalSettledHandler: vi.fn() }));
vi.mock('./hooks/useSpokenBrief', () => ({ useSpokenBrief: vi.fn() }));

describe('GagosChrome', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})));
    vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false })));
    state.stopped = false;
    state.pending = null;
    state.stopTurn.mockClear();
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('focuses the chat input through the skip control', () => {
    render(<GagosChrome />);

    fireEvent.click(screen.getByRole('button', { name: 'Skip to the chat' }));

    expect(document.activeElement).toBe(screen.getByRole('textbox', { name: 'Chat input' }));
  });

  it('reports focus changes to the host in integrated mode', () => {
    const onBeingFocusChange = vi.fn();
    render(<GagosChrome integrated onBeingFocusChange={onBeingFocusChange} />);

    fireEvent.click(screen.getByRole('button', {
      name: 'Focus on the being; hide conversation history and workspace navigation',
    }));

    expect(onBeingFocusChange).toHaveBeenCalledWith(true);
  });

  it('holds a pending approval and stops the local turn during an emergency', () => {
    state.stopped = true;
    state.pending = { action: 'write' };

    render(<GagosChrome />);

    expect(state.stopTurn).toHaveBeenCalledWith(true);
    expect(screen.getByRole('alert').textContent).toContain('permission request is being held');
    expect(screen.queryByText('Guided approval')).toBeNull();
    expect(screen.getByText('Requests blocked')).toBeTruthy();
  });
});
