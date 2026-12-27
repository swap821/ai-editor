import { useCallback, useRef } from 'react';
import { publishCognition } from '../../superbrain/lib/cognitionBus';
import { setConversationPhase } from '../../superbrain/lib/conversationPhaseBus';
import { askForJob, takeBack, withTheQuestion } from '../jobs';

/** The part of a turn that may be a job for GAGOS itself ("Make it a job"). */
export function useJobTurn({ mountedRef, pushMessage, setMessages }) {
  /** What GAGOS asked about a job: the next words answer it, and its message says so. */
  const questionRef = useRef(null);
  /** The scout looks: nothing is generated yet, and a job may begin any moment. */
  const scoutingRef = useRef(false);

  /** The question the next words answer, asked for once. A Retry brings its own. */
  const takeQuestion = useCallback((retry) => {
    const asked = questionRef.current;
    questionRef.current = null;
    return retry && 'jobQuestion' in retry ? retry.jobQuestion : asked;
  }, []);

  /** Whether the words were a job, or something about one, and the turn is over. */
  const beginJob = useCallback(async (text, question, stillCurrent) => {
    const words = question ? withTheQuestion(question, text) : text;
    scoutingRef.current = true;
    const job = await askForJob(words).finally(() => { scoutingRef.current = false; });
    if (!stillCurrent()) {
      // Stopped while the scout looked: what began meanwhile is taken back.
      if (job?.id && await takeBack(job.id) && mountedRef.current) {
        pushMessage('gagos', 'Your job had just begun. I took it back.');
      }
      return true;
    }
    if (!job) return false;
    const asks = job.kind === 'question';
    const failed = job.kind === 'failed';
    if (asks) questionRef.current = { words, question: job.text };
    pushMessage('gagos', job.kind === 'job' ? `I do it: ${job.text}` : job.text, {
      ...(asks ? { asksAboutJob: true } : {}),
      ...(failed ? { retry: text, retryWork: true, retryJobQuestion: question, ...job.extra } : {}),
    });
    setConversationPhase(failed ? 'error' : 'complete');
    publishCognition({ type: 'voice-speaking', source: 'gagos', intensity: 0.82, data: { phase: 'reply', reply: job.text } });
    publishCognition({ type: 'voice-speaking', source: 'gagos', intensity: 0.6, data: { phase: 'reply-complete' } });
    return true;
  }, [mountedRef, pushMessage]);

  /** "Never mind": the next words are a message like any other again. */
  const dropJobQuestion = useCallback(() => {
    questionRef.current = null;
    setMessages((prev) => prev.map((m) => (m.asksAboutJob ? { ...m, asksAboutJob: false } : m)));
  }, [setMessages]);

  return { beginJob, dropJobQuestion, scoutingRef, takeQuestion };
}
