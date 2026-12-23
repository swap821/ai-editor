import {
  LOCAL_MODEL_INVENTORY_UNAVAILABLE, LOCAL_SECURITY_WARMUP_MESSAGE, OPERATOR_SESSION_REQUIRED, localConversationRateNotice,
} from '../../superbrain/lib/aiosAdapter';

export function isEstablishedTurn(result) {
  return Boolean(result && (result.ok === true || result.paused === true));
}

export function isCompleteWorkResult(result, hasCode) {
  return Boolean(hasCode && result?.ok === true && result?.paused !== true);
}

/** What a refused request needs from the operator himself: his sign-in, or his key again. */
export function signInMessage(code) {
  if (code === OPERATOR_SESSION_REQUIRED) return 'You are signed out. Sign in, then press Retry.';
  if (code === 'reauthentication_required') return 'In Sovereign Bond, enter your credential and choose Rotate session. Then press Retry.';
  return undefined;
}

export function localWorkFailureMessage(code, retryAfterSeconds = undefined) {
  if (code === 'security_encoder_busy') return LOCAL_SECURITY_WARMUP_MESSAGE;
  if (code === 'conversation_rate_limited') return localConversationRateNotice(retryAfterSeconds);
  if (code === 'reauthentication_required') return 'In Sovereign Bond, enter your credential and choose Rotate session. Then send your request again.';
  if (code === OPERATOR_SESSION_REQUIRED) return 'Sign in to continue Local-only Work.';
  if (code === 'model_no_output') return 'The local model did not provide a final reply.';
  if (code === 'model_timeout') return 'The local model took too long to reply.';
  if (code === 'model_out_of_memory') return 'Ollama ran out of memory while running the local model.';
  if (code === LOCAL_MODEL_INVENTORY_UNAVAILABLE) return 'Ollama could not provide its installed model list.';
  if (code === 'agent_loop') return 'The local run stopped after repeating a step without progress.';
  if (code === 'approved_write_blocked') return 'An approved change could not be applied. Edit the request to start again.';
  if (code === 'approval_deferred') return 'Clarification is needed before the approved action can run.';
  return undefined;
}
