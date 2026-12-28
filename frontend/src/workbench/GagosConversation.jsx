import { StarterPaths } from '../livingMirror/StarterPaths';
import { BootstrapReadiness } from '../livingMirror/BootstrapReadiness';
import { ASK_CLAUDE, EXAMPLE_DIRECTIVE, LOOK_IT_UP, deriveCoachCards, renderWithRedactionChips, revealAccessoryFocus } from './gagosChromeHelpers';
import { withoutSources } from './webAnswer';
import { Proofs, WebSources } from './WebSources';
import { HumanStateHint, LocalWorkRouteStatus, LocalWorkSetupCheck, MicIcon, SendIcon, SpeakerIcon, StopIcon } from './GagosChromeParts';
import { ReceiptCard } from '../livingMirror/experience/ReceiptCard';
import { flushSync } from 'react-dom';
import { useContext, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useBrainstemIntake } from './brainstemIntake';
import {
  keepTranscriptChoice, latestFinishedReply, latestQuestions, readTranscriptChoice, transcriptIsShown,
} from './transcriptOnDemand';
import { useBeingRestViewport } from '../livingMirror/beingRest';
import { WorkBesideContext } from '../livingMirror/besideWork';
import { RestSlot } from '../livingMirror/RestSlot';
import { useInRestMenu } from '../livingMirror/restSlots';
import { beginRetractingMaterializedTab, getTabStoreSnapshot, openWorkspacePanel } from '../superbrain/lib/tabStore';
import { GagosJobs } from './GagosJobs';
import { GagosQuestions } from './GagosQuestions';
import { interruptSpeech, setVoiceSpeakMuted } from './voiceSpeak';
import { Spoken } from './Spoken';
import { useLineAtTheWords } from './hooks/useLineAtTheWords';
import { useNerveSignals } from './hooks/useNerveSignals';
import { useReadingPosition } from './hooks/useReadingPosition';
import { useWarmModel } from './hooks/useWarmModel';
import { setSwarmMode } from '../superbrain/lib/aiosAdapter';
import { useReducedMotion } from '../superbrain/lib/reducedMotion';
import { setWordsBeside } from '../superbrain/lib/replyVoiceBus';

const A_JOB = 'GAGOS does it instead of answering. A change to itself ends in a pull request that waits for your merge. For anything else it asks before it changes a file.';
const THE_WEB = 'GAGOS searches the internet for this one question, reads the pages and names them. It takes about half a minute. The rest of this chat stays here.';

export function GagosConversation({
  backendVoice,
  bindReceiptRoot,
  bondRecoveryTrigger,
  busy,
  canSend,
  chatModel,
  correctMessageHumanState,
  cycleChatModel,
  cycleVoiceLang,
  dismissHint,
  dock,
  draft,
  draftRoute,
  draftRouteId,
  dropJobQuestion,
  editLocalRequest,
  emergencyStopped,
  experienceMode,
  finishOnboarding,
  guided,
  inputRef,
  integrated,
  intentHint,
  listening,
  jobDraft,
  localDraft,
  messages,
  micLevel,
  milestones,
  nextChatModel,
  onExperienceModeChange,
  onboarded,
  openHumanStateMsgId,
  pushMessage,
  receipt,
  receiptHost,
  recentWorkAvailable,
  reflexActive,
  reviewReceiptTarget,
  sendButtonRef,
  setBondOpen,
  setDraft,
  setDraftLocalOnly,
  setFocused,
  setLocalWork,
  setOpenHumanStateMsgId,
  setSwarmOn,
  setTranscriptPending,
  showDraftRoute,
  showHint,
  showReplyingEcho,
  showThinkingEcho,
  showWelcomeBeforeVoiceStatus,
  startMic,
  stopMic,
  stopStatus,
  stopTurn,
  submit,
  swarmOn,
  transcriptPending,
  voice,
  voiceDetailsNode,
  voiceLang,
  voiceStatusNode,
  voiceSupported,
  waitingForWork,
  workTabIdsRef,
  workspaceFocusId,
}) {
  const warmModel = useWarmModel({ enabled: !emergencyStopped, modelId: chatModel.id });
  const intakeRef = useRef(null);
  useBrainstemIntake(intakeRef);
  // The button that interrupts GAGOS is on the line while it speaks and in the
  // menu otherwise: another element each time, so the focus is handed over.
  const speakerRef = useRef(null);
  const speakerFocused = useRef(false);
  useLayoutEffect(() => {
    if (!speakerFocused.current) return;
    speakerFocused.current = false;
    const speaker = speakerRef.current;
    (speaker?.closest('[hidden]') ? inputRef.current : speaker)?.focus({ preventScroll: true });
  }, [voice.speaking, inputRef]);
  // Phase B, poster phase 3: the conversation is the being speaking (BodySpeech
  // near the cortex). At rest on a wide screen the transcript opens beside it with
  // the first words, and its toggle at the intake is remembered. Elsewhere it is
  // always shown (livingMirror.being.css).
  const [transcriptChoice, setTranscriptChoice] = useState(readTranscriptChoice);
  const [closedOver, setClosedOver] = useState([]);
  const wants = [receipt, latestQuestions(messages)];
  const transcriptShown = transcriptIsShown({ choice: transcriptChoice, said: messages.length > 0, wants, closedOver });
  // The reply voice holds words only where the transcript can close (at rest
  // on a wide screen) and is closed; elsewhere the log alone speaks.
  const beingRest = useBeingRestViewport();
  // GAGOS's morning message alone leaves the line under the being: a conversation begins with you.
  const workBeside = useContext(WorkBesideContext);
  const atTheWords = beingRest && transcriptShown && (workBeside || messages.some(({ role }) => role === 'user'));
  const wordsBeside = beingRest && transcriptShown && (workBeside || !workspaceFocusId);
  useEffect(() => { setWordsBeside(wordsBeside); return () => setWordsBeside(false); }, [wordsBeside]);
  const still = useReducedMotion();
  const nerveRef = useRef(null);
  useLineAtTheWords(intakeRef, atTheWords, still);
  useNerveSignals({ nerveRef, inputRef, draft, messages, atTheWords, still, stopped: emergencyStopped });
  const inRestMenu = useInRestMenu();
  const lastReply = beingRest && !transcriptShown ? latestFinishedReply(messages) : null;
  // It is hidden while the transcript is closed, and in the workspace in compact mode.
  const { scrollerRef, onScroll } = useReadingPosition(messages, `${transcriptShown} ${workspaceFocusId}`);
  return (
    <section className="gagos-chat" aria-label="Conversation" data-transcript={transcriptShown ? 'open' : 'closed'}>
      {/* While the transcript is closed this, not the log, is in the
          accessibility tree, so a screen reader still hears each reply. */}
      <div className="gagos-reply-voice" aria-live="polite" aria-atomic="true">
        {lastReply ? <>GAGOS: {renderWithRedactionChips(lastReply.text)}</> : null}
      </div>
      <div id="gagos-chat-context" className="gagos-chat__context" ref={scrollerRef} onScroll={onScroll}>
        {emergencyStopped ? (
          <p id="gagos-stop-request-hold" className="gagos-voice-note">
            Emergency stop is engaged. New requests cannot be sent; your draft is kept. Use the emergency stop control to clear it, then send explicitly.
          </p>
        ) : null}
        {!showWelcomeBeforeVoiceStatus ? voiceStatusNode : null}
        {!showWelcomeBeforeVoiceStatus ? voiceDetailsNode : null}
        {listening && <button type="button" onClick={stopMic}>Stop microphone</button>}
        {messages.length === 0 && !busy ? (
          <div className="gagos-welcome" role="group" aria-label="Getting started with GAGOS">
            <p className="gagos-welcome__eyebrow">{listening ? 'Microphone capturing' : 'Begin a conversation'}</p>
            <p className="gagos-welcome__greeting">
              I'm <span className="gagos-welcome__name">GAGOS</span>. What would you like to get done?
            </p>
            {experienceMode === 'beginner' ? (
              <p className="gagos-welcome__guidance">
                Say it, type it, or choose an example. I explain first and ask before I act.
              </p>
            ) : null}
            {experienceMode === 'beginner' ? (
              <StarterPaths onChoose={(text) => { setDraft(text); inputRef.current?.focus(); }} />
            ) : (
              <div className="gagos-starters" role="list" aria-label="Suggested prompts">
                {[
                  'What can you help me with?',
                  'Summarise this project',
                  'Find bugs in my code',
                  'Explain how this works',
                ].map((text) => (
                  <button
                    key={text}
                    className="gagos-starter"
                    role="listitem"
                    onClick={() => { setDraft(text); inputRef.current?.focus(); }}
                  >
                    {text}
                  </button>
                ))}
              </div>
            )}
            {integrated && experienceMode === 'beginner' ? <BootstrapReadiness /> : null}
          </div>
        ) : null}
        {showWelcomeBeforeVoiceStatus ? voiceStatusNode : null}
        {showWelcomeBeforeVoiceStatus ? voiceDetailsNode : null}
    
        <div className="gagos-thread" role="log" aria-label="Conversation with GAGOS" aria-busy={messages.some(message => message.streaming)} tabIndex={0}>
          {messages.map((m, i) => {
            const depth = messages.length - 1 - i;
            const streaming = m.role === 'gagos' && Boolean(m.streaming);
            const localRequestToEdit = m.localRequestToEdit || (m.retryLocalOnly ? m.retry : undefined);
            return (
              <div
                key={m.id}
                className={`gagos-msg gagos-msg--${m.role}${depth === 0 ? ' is-latest' : ''}`}
                style={{ '--depth': depth }}
              >
                <span className="gagos-sr-only">{m.role === 'gagos' ? 'GAGOS: ' : 'You: '}</span>
                <span className="gagos-msg__node" aria-hidden="true" />
                {m.role === 'gagos' && !m.text
                  ? <span className="gagos-typing"><i /><i /><i /></span>
                  : <span className="gagos-msg__text">
                      {m.interruptedReply ? (
                        <span className="gagos-msg__interrupted">
                          <strong>Partial reply</strong>
                          <span>{renderWithRedactionChips(m.interruptedReply)}</span>
                        </span>
                      ) : null}
                      <Spoken text={m.modelId === LOOK_IT_UP ? withoutSources(m.text) : m.text} />
                      {m.modelId === LOOK_IT_UP ? <WebSources text={m.text} /> : null}
                      {streaming ? <span className="gagos-caret" aria-hidden="true" /> : null}
                      {m.localModel ? <span className="gagos-msg__model">Local model used · {m.localModel}</span> : null}
                      {m.retry || localRequestToEdit || m.checkLocalWorkSetup || m.reauthenticationRequired || m.operatorSessionRequired ? (
                        <span className="gagos-retry-actions">
                          {m.checkLocalWorkSetup ? <LocalWorkSetupCheck /> : null}
                          {m.reauthenticationRequired || m.operatorSessionRequired ? (
                            <button type="button" className="gagos-retry" aria-haspopup="dialog" onClick={(event) => {
                              bondRecoveryTrigger.current = event.currentTarget;
                              if (guided && !m.operatorSessionRequired) onExperienceModeChange('expert');
                              setBondOpen(m.operatorSessionRequired ? 'sign-in' : 'account');
                            }}>{m.operatorSessionRequired ? 'Sign in again' : 'Open Sovereign Bond'}</button>
                          ) : null}
                          {m.retry ? (
                            <button type="button" className="gagos-retry" onClick={() => submit(m.retry, { localOnly: m.retryLocalOnly, modelId: m.retryModelId, work: m.retryWork, jobQuestion: m.retryJobQuestion ?? null })} disabled={emergencyStopped || busy} aria-label={`Retry: ${m.retry.slice(0, 40)}`}>
                              Retry
                            </button>
                          ) : null}
                          {localRequestToEdit ? (
                            <button type="button" className="gagos-retry" disabled={busy || Boolean(draft)}
                              title={draft ? 'Clear the composer before restoring this request.' : undefined}
                              aria-label={`Edit ${m.retry ? 'failed' : 'original'} request: ${localRequestToEdit.slice(0, 40)}`}
                              onClick={() => editLocalRequest(localRequestToEdit)}>Edit request</button>
                          ) : null}
                        </span>
                      ) : null}
                      {m.proofs?.length > 0 ? (<>
                        <br />{/* or it would slip in front of a short last line */}
                        <details className="gagos-questions__detail">
                          <summary>How I know</summary>
                          <Proofs lines={m.proofs} />
                        </details>
                      </>) : null}
                      {m.questions?.length > 0 ? <GagosQuestions questions={m.questions} /> : null}
                      {m.asksAboutJob && depth === 0 ? (
                        <span className="gagos-next">
                          <span className="gagos-msg__model">Your next message answers this.</span>
                          <button type="button" className="gagos-retry" onClick={dropJobQuestion}>Never mind</button>
                        </span>
                      ) : null}
                      {m.question && (m.modelId === ASK_CLAUDE || m.modelId === LOOK_IT_UP) ? (
                        <span className="gagos-msg__model">{m.modelId === LOOK_IT_UP ? 'Looked up on the internet' : 'Answered by Claude'}</span>
                      ) : null}
                      {m.question && depth === 0 ? (
                        <span className="gagos-next">
                          {m.modelId === ASK_CLAUDE ? null : (
                            <button type="button" className="gagos-retry" disabled={emergencyStopped || busy}
                              title="Sends this one question to Claude on your own plan, with secrets filtered out. The rest of this chat stays here."
                              onClick={() => submit(m.question, { modelId: ASK_CLAUDE })}>Ask Claude</button>
                          )}
                          {m.modelId === LOOK_IT_UP ? null : (
                            <button type="button" className="gagos-retry" disabled={emergencyStopped || busy} title={THE_WEB}
                              aria-label={`Look it up: ${m.question.slice(0, 40)}`}
                              onClick={() => submit(m.question, { modelId: LOOK_IT_UP })}>Look it up</button>
                          )}
                          <button type="button" className="gagos-retry" disabled={emergencyStopped || busy} title={A_JOB}
                            aria-label={`Make it a job: ${m.question.slice(0, 40)}`}
                            onClick={() => submit(`Do this: ${m.question}`, { work: true })}>Make it a job</button>
                        </span>
                      ) : null}
                    </span>}
                {m.role === 'user' && m.humanState ? (
                  <HumanStateHint
                    humanState={m.humanState}
                    open={openHumanStateMsgId === m.id}
                    onToggle={() => setOpenHumanStateMsgId((prev) => (prev === m.id ? null : m.id))}
                    onCorrect={(state) => {
                      setOpenHumanStateMsgId(null);
                      void correctMessageHumanState(m.id, state);
                    }}
                  />
                ) : null}
              </div>
            );
          })}
        </div>
    
        {showThinkingEcho || showReplyingEcho ? (
          <div className={`gagos-thinking-echo${showReplyingEcho ? ' gagos-thinking-echo--replying' : ''}`} aria-hidden="true">
            <span className="gagos-thinking-echo__label">{showReplyingEcho ? 'replying…' : 'thinking…'}</span>
            <span className="gagos-typing"><i /><i /><i /></span>
          </div>
        ) : null}
        {reflexActive && busy ? (
          <div className="gagos-reflex-echo" role="status">
            {guided ? 'Using a verified routine.' : 'Used a verified routine. No model call.'}
          </div>
        ) : null}
    
        {receipt ? (
          <ReceiptCard
            receipt={receipt}
            host={receiptHost}
            onRootChange={bindReceiptRoot}
            onReview={reviewReceiptTarget}
            onCheck={() => {
              // Commit the restored reader and its normal heading-focus
              // effect before this explicit composer action. No delayed
              // focus race, new submission or competing workspace owner.
              flushSync(() => {
                reviewReceiptTarget();
                setDraft(`Run a check for ${receipt.target}.`);
              });
              inputRef.current?.focus();
            }}
            onDiscard={() => {
              const id = receipt.targetTabId;
              const current = getTabStoreSnapshot();
              if (id && current.recoverableTabs?.some((tab) => tab.id === id)) {
                pushMessage('gagos', 'This result is already closed. Reopen it from Recent activity. No project files were deleted.');
                return;
              }
              if (!id || !current.tabs.some((tab) => tab.id === id && tab.kind === 'content')) {
                pushMessage('gagos', 'No result is available to close. The receipt remains available; no project files were deleted.');
                return;
              }
              if (!beginRetractingMaterializedTab(id)) {
                pushMessage('gagos', 'Kept this result open because session-only recovery is full or this result is too large. Use Recent activity to forget a closed result, or keep this result open. No project files were deleted.');
                return;
              }
              workTabIdsRef.current = workTabIdsRef.current.filter((tabId) => tabId !== id);
              pushMessage('gagos', getTabStoreSnapshot().recoverableTabs?.some((tab) => tab.id === id)
                ? 'Closed this result. Reopen it from Recent activity. The receipt remains available; no project files were deleted.'
                : 'Closed the work surface. No generated result was available to retain. The receipt remains available; no project files were deleted.');
            }}
            primaryDisabled={Boolean(receipt.localRequestToEdit) && (busy || Boolean(draft))}
            onPrimary={() => {
              if (receipt.localRequestToEdit) editLocalRequest(receipt.localRequestToEdit);
              else inputRef.current?.focus();
            }}
          />
        ) : null}
      </div>
    
      <div className="gagos-intake" ref={intakeRef}>
      {integrated ? <GagosJobs asked={messages.length} /> : null}
      <div className="gagos-draft-route" hidden={!showDraftRoute && !waitingForWork}>
        {waitingForWork
          ? <p id={draftRouteId}>{waitingForWork}</p>
          : localDraft
          ? <LocalWorkRouteStatus id={draftRouteId} job={jobDraft} />
          : <p id={draftRouteId} role="status">{draftRoute}</p>}
        {canSend && !jobDraft ? (
          <>
            <button type="button" className="gagos-local-work" title={THE_WEB}
              onClick={() => { setDraft(''); setTranscriptPending(false); void submit(draft, { modelId: LOOK_IT_UP }); }}>Look it up</button>
            <button type="button" className="gagos-local-work" title={A_JOB}
              onClick={() => { setDraft(''); setTranscriptPending(false); void submit(draft, { work: true }); }}>Make it a job</button>
          </>
        ) : null}
        {canSend ? (
          <button type="button" className="gagos-local-work" aria-label="Local-only Work" aria-pressed={localDraft}
            title="While this is on, what you write stays on this laptop: questions and jobs."
            onClick={() => {
              const next = !localDraft;
              if (!next) setDraftLocalOnly(false);
              setLocalWork(next);
              try { localStorage.setItem('gagos-work-local-only', String(next)); } catch { /* storage blocked */ }
            }}>Local only</button>
        ) : null}
      </div>
      <div
        className={`gagos-bar intent-${intentHint}${dock.active ? ' is-active' : ''}${dock.minimized ? ' is-minimized' : ''}`}
        style={{ '--dock-intensity': dock.intensity }}
      >
        <span className="gagos-intent" aria-hidden="true">
          {intentHint === 'code' && '</>'}
          {intentHint === 'browse' && '🌐'}
          {intentHint === 'swarm' && '◫'}
          {intentHint === 'command' && '$'}
        </span>
        <textarea
          ref={inputRef}
          className={`gagos-input${transcriptPending ? ' has-transcript' : ''}`}
          rows={1}
          enterKeyHint="send"
          value={draft}
          placeholder={listening ? 'listening…' : showHint ? EXAMPLE_DIRECTIVE : 'Talk to GAGOS'}
          onFocus={() => setFocused(true)}
          onPointerDown={warmModel}
          onBlur={() => setFocused(false)}
          onChange={(e) => { warmModel(); setDraft(e.target.value); setTranscriptPending(false); }}
          onAnimationEnd={() => setTranscriptPending(false)}
          onKeyDown={(e) => {
            // Enter and Escape belong to the active input method until it finishes.
            if (e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229) return;
            if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); setTranscriptPending(false); void submit(draft); }
            else if (e.key === 'Escape') {
              if (listening) { stopMic(); }
              else if (busy && !stopStatus) { e.preventDefault(); stopTurn(); }
              else { inputRef.current?.blur(); }
            }
          }}
          aria-label="Talk to GAGOS"
          aria-describedby={emergencyStopped ? 'gagos-stop-request-hold' : showDraftRoute ? draftRouteId : undefined}
        />
        <div className="gagos-bar__accessories" onFocusCapture={revealAccessoryFocus}>
        {emergencyStopped ? (
          <span className="gagos-voice-note" aria-hidden="true">Stopped · draft kept</span>
        ) : null}
        <RestSlot name="talk" label="Conversation beside the being"><button
          type="button"
          aria-label="Transcript"
          className="gagos-btn gagos-transcript-toggle"
          aria-expanded={transcriptShown}
          aria-controls="gagos-chat-context"
          title={transcriptShown ? 'Hide the conversation transcript' : 'Show the conversation transcript'}
          onClick={() => {
            const choice = transcriptShown ? 'closed' : 'open';
            setClosedOver(wants);
            setTranscriptChoice(choice);
            keepTranscriptChoice(choice);
          }}
        >{inRestMenu ? (transcriptShown ? 'Shown' : 'Hidden') : 'Transcript'}</button></RestSlot>
        {integrated && guided && recentWorkAvailable && <RestSlot name="talk" label="Recent activity"><button
          type="button"
          className="gagos-btn gagos-recent"
          aria-label="Recent activity"
          title="Review open work or reopen closed work in Recent activity"
          onClick={() => openWorkspacePanel('history', 'Recent activity')}
        >{inRestMenu ? 'Open' : 'Recent'}</button></RestSlot>}
        {voiceSupported || backendVoice.stt ? (
          <button
            type="button"
            className={`gagos-btn gagos-mic ${listening ? 'is-listening' : ''}`}
            style={{ '--mic-level': micLevel }}
            disabled={busy}
            aria-disabled={busy}
            aria-pressed={listening}
            onPointerDown={(e) => { e.preventDefault(); warmModel(); startMic(); }}
            onPointerUp={(e) => { e.preventDefault(); stopMic(); }}
            onPointerLeave={(e) => { e.preventDefault(); stopMic(); }}
            onPointerCancel={stopMic}
            onKeyDown={(e) => {
              if (e.repeat || busy) return;
              if (e.key === ' ' || e.key === 'Enter') {
                e.preventDefault();
                startMic();
              }
            }}
            onKeyUp={(e) => {
              if (e.key === ' ' || e.key === 'Enter') {
                e.preventDefault();
                stopMic();
              }
            }}
            aria-label="Hold to speak to GAGOS"
            title="Hold to speak"
          >
            <MicIcon />
          </button>
        ) : null}
        {voice.supported ? (
          // While GAGOS speaks, the button that interrupts it stays at hand.
          <RestSlot name="talk" label="GAGOS speaks aloud" when={!voice.speaking}><button
            ref={speakerRef}
            type="button"
            onFocus={() => { speakerFocused.current = true; }}
            onBlur={() => { speakerFocused.current = false; }}
            className={`gagos-btn gagos-speaker ${voice.muted ? 'is-muted' : ''} ${voice.speaking ? 'is-speaking' : ''}`}
            onClick={() => {
              if (voice.speaking) interruptSpeech();
              else setVoiceSpeakMuted(!voice.muted);
            }}
            aria-pressed={voice.muted}
            aria-label={voice.speaking ? 'Interrupt speech' : voice.muted ? 'Unmute GAGOS voice' : 'Mute GAGOS voice'}
            title={voice.speaking ? 'Tap to interrupt' : voice.muted ? 'Unmute voice' : 'Mute voice'}
          >
            {inRestMenu && !voice.speaking ? (voice.muted ? 'Off' : 'On') : <SpeakerIcon muted={voice.muted} />}
          </button></RestSlot>
        ) : null}
        {voiceSupported ? (
          <RestSlot name="talk" label="Language you speak"><button
            type="button"
            className="gagos-btn gagos-lang"
            onClick={cycleVoiceLang}
            aria-label={`Voice language: ${voiceLang === 'en-IN' ? 'English' : 'Hindi'}. Click to switch.`}
            title={voiceLang === 'en-IN' ? 'Switch to Hindi' : 'Switch to English'}
          >
            {voiceLang === 'en-IN' ? (inRestMenu ? 'English' : 'EN') : inRestMenu ? 'Hindi' : 'HI'}
          </button></RestSlot>
        ) : null}
        {!guided ? (
          <>
            <RestSlot name="talk" label="Chat model"><button
              type="button"
              className="gagos-btn gagos-model gagos-expert-only"
              onClick={cycleChatModel}
              aria-label={`Chat model: ${chatModel.name}. Click to switch to ${nextChatModel.name}.`}
              title={`Switch chat to ${nextChatModel.name}.`}
            >
              {inRestMenu ? chatModel.label : `Chat: ${chatModel.label}`}
            </button></RestSlot>
            <RestSlot name="talk" label="Work as a swarm"><button
              type="button"
              className={`gagos-btn gagos-swarm gagos-expert-only ${swarmOn ? 'is-on' : ''}`}
              onClick={() => {
                setSwarmOn((prev) => {
                  const next = !prev;
                  setSwarmMode(next);
                  return next;
                });
              }}
              aria-pressed={swarmOn}
              aria-label={
                swarmOn
                  ? 'Swarm mode on: directives decompose across an ephemeral worker colony. Click to disable.'
                  : 'Swarm mode off. Click to run directives as an ephemeral worker swarm.'
              }
              title={swarmOn ? 'Swarm mode ON' : 'Run as swarm'}
            >
              {inRestMenu ? (swarmOn ? 'On' : 'Off') : 'SWARM'}
            </button></RestSlot>
          </>
        ) : null}
        </div>
        <button
          type="button"
          ref={sendButtonRef}
          className={`gagos-btn gagos-send ${busy ? 'is-busy' : ''}`}
          onClick={() => { if (busy) stopTurn(); else void submit(draft); }}
          disabled={Boolean(stopStatus) || (!canSend && !busy)}
          aria-disabled={Boolean(stopStatus) || (!canSend && !busy)}
          aria-busy={busy}
          aria-label={stopStatus === 'stopping' ? 'Stopping' : (busy ? 'Stop' : 'Send')}
          aria-describedby={showDraftRoute || waitingForWork ? draftRouteId : undefined}
        >
          {busy ? <StopIcon /> : <SendIcon />}
        </button>
      </div>
      <span className="gagos-nerve" ref={nerveRef} aria-hidden="true" />
      </div>
    
      {messages.length === 0 && !busy ? (
        <>
          {!onboarded ? (
            <div className="gagos-coach" role="dialog" aria-label="Getting started">
              {deriveCoachCards(milestones, guided).map((text, i) => (
                <div key={i} className="gagos-coach__card">
                  <p>{text}</p>
                </div>
              ))}
              <div className="gagos-coach__actions">
                <span />
                <button type="button" className="gagos-coach__primary" onClick={finishOnboarding}>
                  Got it
                </button>
              </div>
            </div>
          ) : null}
          {showHint && !guided ? (
            <div className="gagos-hint" role="note" aria-label="Onboarding hint">
              <span className="gagos-hint__text">▣ ORGANS · forge (Ctrl+`)</span>
              <button
                type="button"
                className="gagos-hint__dismiss"
                onClick={dismissHint}
                aria-label="Dismiss onboarding hint"
                title="Dismiss onboarding hint"
              >
                ×
              </button>
            </div>
          ) : null}
        </>
      ) : null}
    </section>
  );
}
