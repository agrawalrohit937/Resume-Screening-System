import { useState, useEffect, useRef, useCallback } from 'react'
import toast from 'react-hot-toast'
import api from '../services/api'
import { useInterviewWebSocket } from './useInterviewWebSocket'

const BASE = '/live-interview'

export const SESSION_PHASE = {
  SETUP:      'setup',
  BRIEFING:   'briefing',
  ACTIVE:     'active',
  EVALUATING: 'evaluating',
  FEEDBACK:   'feedback',
  ABORTED:    'aborted',
  REPORT:     'report',
}

export function useInterviewSession() {
  const [phase,         setPhase]       = useState(SESSION_PHASE.SETUP)
  const [session,       setSession]     = useState(null)
  const [config,        setConfig]      = useState({ job_title: '', difficulty:'medium', interview_type:'mixed', num_questions: 8 })
  const [currentQIdx,   setCurrentQIdx] = useState(0)
  const [answers,       setAnswers]     = useState([])
  const [currentEval,   setCurrentEval] = useState(null)
  const [activeFollowUp, setActiveFollowUp] = useState(null)
  const [cheatingData, setCheatingData] = useState({ score:0, warning_count:0, events:[] })
  const [sessionReport, setSessionReport] = useState(null)
  const [loading,       setLoading]     = useState(false)
  const [timeElapsed,   setTimeElapsed] = useState(0)
  const [questionTimer, setQuestionTimer] = useState(0)
  const [questionStartAt, setQuestionStartAt] = useState(null)

  const timerRef     = useRef(null)
  const qTimerRef    = useRef(null)
  const cheatingQueue= useRef([])
  const flushTimer   = useRef(null)

  const jwtToken = typeof window !== 'undefined' ? localStorage.getItem('access_token') : null
  const wsEnabled = Boolean(
    session?.session_id &&
    [SESSION_PHASE.ACTIVE, SESSION_PHASE.EVALUATING].includes(phase)
  )
  const ws = useInterviewWebSocket({
    path: session?.session_id ? `/live-interview/ws/${session.session_id}` : null,
    enabled: wsEnabled,
    queryToken: jwtToken,
  })

  const questions    = session?.questions || []
  const currentQ     = questions[currentQIdx]
  const totalQ       = questions.length
  const isLastQ      = currentQIdx >= totalQ - 1

  // ── 1. FAILSAFE: Warning Limit Check ─────────────────────────────────────
  // Abort session universally on 5 warnings across all interviews
  useEffect(() => {
    if (cheatingData.warning_count >= 3 && phase !== SESSION_PHASE.ABORTED) {
      console.warn("CRITICAL: Integrity limit reached. Aborting...");
      setPhase(SESSION_PHASE.ABORTED);
    }
  }, [cheatingData.warning_count, phase]);

  // ── 2. Global session timer ───────────────────────────────────────────────
  useEffect(() => {
    if ([SESSION_PHASE.ACTIVE, SESSION_PHASE.EVALUATING, SESSION_PHASE.FEEDBACK].includes(phase)) {
      timerRef.current = setInterval(() => setTimeElapsed(t => t + 1), 1000)
    }
    return () => clearInterval(timerRef.current)
  }, [phase])

  // ── 3. Per-question timer (Auto-Submit) ───────────────────────────────────
  useEffect(() => {
    if (phase === SESSION_PHASE.ACTIVE) {
      setQuestionTimer(0)
      setQuestionStartAt(Date.now())
      
      qTimerRef.current = setInterval(() => {
        setQuestionTimer(t => {
          const nextTime = t + 1;
          const defaultLimit = config?.difficulty === 'easy' ? 120 : config?.difficulty === 'hard' ? 240 : 180;
          const limit = questions[currentQIdx]?.time_limit || defaultLimit; 

          if (nextTime >= limit) {
            clearInterval(qTimerRef.current);
            handleAutoSubmit(); 
            return t; 
          }
          return nextTime;
        });
      }, 1000)
    } else {
      clearInterval(qTimerRef.current)
    }
    return () => clearInterval(qTimerRef.current)
  }, [phase, currentQIdx, questions])

  const handleAutoSubmit = useCallback(() => {
    window.dispatchEvent(new CustomEvent('INTERVIEW_TIME_UP'));
  }, []);

  // ── 4. Submit answer (Updated validation) ─────────────────────────────────
  const submitAnswer = useCallback(async ({
    answerText, answerSource = 'text', voicePauses = 0,
    speechRate = 0, reattempted = false, isAuto = false // Added isAuto flag
  }) => {
    if (!currentQ || !session?.session_id) return
    
    // Agar automatic submission nahi hai toh 5 char ki validation chalao
    if (!isAuto && (!answerText?.trim() || answerText.trim().length < 5)) {
      toast.error('Please provide a more complete answer')
      return
    }

    const timeTaken = questionStartAt ? Math.round((Date.now() - questionStartAt) / 1000) : questionTimer
    setPhase(SESSION_PHASE.EVALUATING)

    try {
      const isFollowup = Boolean(activeFollowUp)

      const payload = {
        question_id: currentQ?.id,
        question_text: isFollowup ? activeFollowUp : currentQ?.text,
        category: currentQ?.category || "technical",
        answer: answerText,
        answer_source: answerSource,
        time_taken_secs: timeTaken,
        reattempted,
        is_followup: isFollowup,
        voice_pauses: voicePauses,
        speech_rate_wpm: speechRate,
      };

      let data
      try {
        if (!ws.connected) throw new Error('WebSocket not connected')
        data = await ws.sendRequest('submit_answer', payload)
      } catch (wsErr) {
        console.warn('[Interview] WS submit_answer failed, falling back to HTTP:', wsErr?.message || wsErr)
        const resp = await api.post(`${BASE}/sessions/${session.session_id}/answer`, payload)
        data = resp.data
      }

      setCurrentEval(data.evaluation || {})
      setAnswers((prev) => {
        if (isFollowup) {
          return prev.map((a) =>
            a.question_id === currentQ?.id
              ? {
                  ...a,
                  answer: `${a.answer}\n\n[Follow-up: ${activeFollowUp}]\n${answerText}`,
                  evaluation: data.evaluation || a.evaluation,
                }
              : a
          )
        }
        return [...prev, { ...data, answer: answerText }]
      })

      if (data.follow_up_question && !isFollowup) {
        setActiveFollowUp(data.follow_up_question)
        setPhase(SESSION_PHASE.ACTIVE)
      } else {
        setActiveFollowUp(null)
        if (isLastQ) {
          setLoading(true)
          try {
            let reportData
            try {
              if (!ws.connected) throw new Error('WebSocket not connected')
              reportData = await ws.sendRequest('complete_session', { total_time_secs: timeElapsed })
            } catch (wsErr) {
              console.warn('[Interview] WS complete_session failed, falling back to HTTP:', wsErr?.message || wsErr)
              const resp = await api.post(`${BASE}/sessions/${session.session_id}/complete`, { total_time_secs: timeElapsed })
              reportData = resp.data
            }
            setSessionReport(reportData)
            setPhase(SESSION_PHASE.REPORT)
          } catch (err) {
            toast.error('Failed to generate report')
            setPhase(SESSION_PHASE.ACTIVE)
          } finally {
            setLoading(false)
          }
        } else {
          setCurrentQIdx(i => i + 1)
          setCurrentEval(null)
          setPhase(SESSION_PHASE.ACTIVE)
        }
      }
      return true
    } catch (err) {
      toast.error('Evaluation failed'); setPhase(SESSION_PHASE.ACTIVE);
      return false
    }
  }, [currentQ, session, questionTimer, questionStartAt, activeFollowUp, isLastQ, timeElapsed, ws, answers])

  // ── 5. Cheating Logic ─────────────────────────────────────────────────────
  const recordCheatingEvent = useCallback((event) => {
    setCheatingData(prev => {
      const newEvents = [...prev.events, event]
      const calculatedWarnings = newEvents.length
      const calculatedScore = Math.min(1.0, calculatedWarnings / 3)
      return {
        ...prev,
        score: calculatedScore,
        warning_count: calculatedWarnings,
        events: newEvents,
      };
    });
    cheatingQueue.current.push(event)
    if (!flushTimer.current) flushTimer.current = setTimeout(flushCheatingEvents, 2000)
  }, [])

  const flushCheatingEvents = useCallback(async () => {
    flushTimer.current = null
    const events = [...cheatingQueue.current]; cheatingQueue.current = []
    if (!session?.session_id || events.length === 0) return

    for (const ev of events) {
      try {
        const data = await ws.sendRequest('cheat_event', {
          event_type: ev.event_type, severity: ev.severity || 'medium', details: ev.details || ''
        })

        setCheatingData(prev => {
          const newCount = (typeof data.warning_count === 'number') ? data.warning_count : prev.warning_count;
          const backendScore = (typeof data.cheating_score === 'number') ? data.cheating_score : (prev.score || 0);
          return {
            ...prev,
            score: Math.min(1.0, Math.max(backendScore, (newCount / 3))),
            warning_count: newCount,
          };
        });

        if (data.session_aborted) setPhase(SESSION_PHASE.ABORTED)
      } catch (err) { console.error("Cheat sync failed", err) }
    }
    return () => clearInterval(flushTimer.current)
  }, [session, ws])

  // ── Standard Functions (Create, Start, Next, Complete, Reset) ─────────────
  const createSession = useCallback(async (cfg) => {
    setLoading(true)
    try {
      // 1. Added a timestamp cache-buster to the URL so the browser ALWAYS fetches fresh data
      const { data } = await api.post(`${BASE}/sessions?t=${Date.now()}`, {
        job_title: cfg.job_title,
        difficulty: cfg.difficulty,
        interview_type: cfg.interview_type || 'mixed',
        num_questions: cfg.num_questions,
        job_description: cfg.job_description?.trim() || null,
      })
      setSession(data); setConfig(cfg); setAnswers([]); setCurrentQIdx(0); setActiveFollowUp(null); setTimeElapsed(0);
      setCheatingData({ score:0, warning_count:0, events:[] }); setPhase(SESSION_PHASE.BRIEFING);
    } catch (err) { 
      toast.error('Failed to create session') 
    }
    finally { setLoading(false) }
  }, [])

  const startSession = useCallback(async () => {
    if (!session?.session_id) return
    try {
      await api.post(`${BASE}/sessions/${session.session_id}/start`)
      setCheatingData({ score:0, warning_count:0, events:[] })
      setPhase(SESSION_PHASE.ACTIVE)
    } catch (err) { toast.error('Failed to start session') }
    return () => clearInterval(flushTimer.current)
  }, [session, ws])

  const nextQuestion = useCallback(() => {
    if (isLastQ) completeSession()
    else { setCurrentQIdx(i => i + 1); setCurrentEval(null); setPhase(SESSION_PHASE.ACTIVE); }
  }, [isLastQ])

  const reattemptQuestion = useCallback(() => {
    setCurrentEval(null)
    setPhase(SESSION_PHASE.ACTIVE)
  }, [])

  const completeSession = useCallback(async () => {
    if (!session?.session_id) return
    setLoading(true)
    try {
      let data
      try {
        if (!ws.connected) throw new Error('WebSocket not connected')
        data = await ws.sendRequest('complete_session', { total_time_secs: timeElapsed })
      } catch (wsErr) {
        const resp = await api.post(`${BASE}/sessions/${session.session_id}/complete`, { total_time_secs: timeElapsed })
        data = resp.data
      }
      setSessionReport(data); setPhase(SESSION_PHASE.REPORT);
    } catch (err) { toast.error('Failed to generate report') }
    finally { setLoading(false) }
  }, [session, timeElapsed, ws])

  const resetSession = useCallback(() => {
    setPhase(SESSION_PHASE.SETUP); setSession(null); setAnswers([]); setActiveFollowUp(null);
    setCurrentQIdx(0); setTimeElapsed(0); setCheatingData({ score:0, warning_count:0, events:[] });
  }, [])

  const abortSession = useCallback((reason = 'Session aborted due to integrity violation') => {
    console.warn('Aborting session:', reason)
    setPhase(SESSION_PHASE.ABORTED)
  }, [])

  return {
    phase, session, config, currentQ, currentQIdx, totalQ, isLastQ,
    answers, currentEval, activeFollowUp, cheatingData, sessionReport,
    loading, timeElapsed, questionTimer, wsConnected: ws.connected,
    createSession, startSession, submitAnswer, nextQuestion,
    completeSession, recordCheatingEvent, resetSession, reattemptQuestion, abortSession,
  }
}
