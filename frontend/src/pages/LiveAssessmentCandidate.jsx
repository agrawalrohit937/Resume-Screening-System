import React, { useState, useEffect, useRef, useCallback } from 'react'
import { useParams } from 'react-router-dom'
import { motion, AnimatePresence } from 'framer-motion'
import {
  Bot,
  LogOut,
  AlertTriangle,
  Building2,
  Sparkles,
  ArrowRight,
  CheckCircle2,
  XCircle,
  Loader2,
} from 'lucide-react'
import toast from 'react-hot-toast'
import api from '../services/api'

import { useSpeechToText, useTextToSpeech, useChunkedText } from '../hooks/useSpeech'
import { useInterviewWebSocket } from '../hooks/useInterviewWebSocket'
import { useAdvancedDetection } from '../hooks/useAdvancedDetection'
import { useFullscreenImmersive } from '../hooks/useFullscreenImmersive'
import DetectionPanel from '../components/detection/DetectionPanel'
import ImmersiveShell from '../components/interview/onboarding/ImmersiveShell'
import CheatingWarningModal from '../components/detection/CheatingWarningModal'
import SystemCheckStep from '../components/interview/onboarding/SystemCheckStep'
import EmployerAssessmentComplete from '../components/interview/EmployerAssessmentComplete'
import {
  EndSessionModal,
  ProctoringRightSidebar,
  HorizontalQuestionBar,
  CandidateVoiceStrip,
  MAX_WARNINGS,
  fmt,
} from '../components/interview/LiveTerminalParts'

const CANDIDATE_PHASE = {
  LOADING: 'loading',
  WELCOME: 'welcome',
  SYSTEM_CHECK: 'system_check',
  ACTIVE: 'active',
  SUBMITTING_QUESTION: 'submitting_question',
  ABORTED: 'aborted',
  COMPLETED: 'completed',
  ERROR: 'error',
}

export default function LiveAssessmentCandidate() {
  const { token } = useParams()

  const [phase, setPhase] = useState(CANDIDATE_PHASE.LOADING)
  const [sessionData, setSessionData] = useState(null)
  const [errorMessage, setErrorMessage] = useState('')

  const [currentQIdx, setCurrentQIdx] = useState(0)
  const [answerText, setAnswerText] = useState('')
  const [activeFollowUp, setActiveFollowUp] = useState(null)
  const [timeElapsed, setTimeElapsed] = useState(0)
  const [questionTimer, setQuestionTimer] = useState(0)
  const [questionStartAt, setQuestionStartAt] = useState(null)

  const [cheatingData, setCheatingData] = useState({ score: 0, warning_count: 0, events: [] })
  const [currentWarning, setCurrentWarning] = useState(null)
  const warningTimerRef = useRef(null)

  const [showEndConfirm, setShowEndConfirm] = useState(false)
  const spokenForQRef = useRef(-1)
  const spokenFollowUpRef = useRef('')
  const wasSpeakingRef = useRef(false)
  const avatarVideoRef = useRef(null)

  // Camera & Detection Refs
  const videoRef = useRef(null)
  const canvasRef = useRef(null)
  const streamRef = useRef(null)
  const [cameraReady, setCameraReady] = useState(false)
  const [cameraError, setCameraError] = useState(null)

  const timerRef = useRef(null)
  const qTimerRef = useRef(null)

  const magicWs = useInterviewWebSocket({
    path: token ? `/live-interview/magic/ws/${token}` : null,
    enabled: Boolean(
      token &&
      [CANDIDATE_PHASE.ACTIVE, CANDIDATE_PHASE.SUBMITTING_QUESTION].includes(phase)
    ),
  })

  // Fetch session context on mount
  useEffect(() => {
    if (!token) {
      setErrorMessage('Missing assessment magic token')
      setPhase(CANDIDATE_PHASE.ERROR)
      return
    }

    const fetchSession = async () => {
      try {
        const res = await api.get(`/live-interview/magic/${token}`)
        const session = res.data?.session
        if (!session) {
          throw new Error('Session not found')
        }

        if (session.is_expired) {
          setErrorMessage('This interview assessment invitation has expired. Please contact the hiring team.')
          setPhase(CANDIDATE_PHASE.ERROR)
          return
        }

        if (session.status === 'completed') {
          setSessionData(session)
          setPhase(CANDIDATE_PHASE.COMPLETED)
          return
        }

        if (session.status === 'aborted') {
          setErrorMessage('This assessment was previously terminated due to integrity policy violations.')
          setPhase(CANDIDATE_PHASE.ERROR)
          return
        }

        setSessionData(session)
        setPhase(CANDIDATE_PHASE.WELCOME)
      } catch (err) {
        console.error('Failed to load magic session:', err)
        const msg = err.response?.data?.detail || 'Assessment session link is invalid or expired.'
        setErrorMessage(msg)
        setPhase(CANDIDATE_PHASE.ERROR)
      }
    }

    fetchSession()
  }, [token])

  // Speech tools
  const ttsSpeakingRef = useRef(false)
  const ttsEndedAtRef = useRef(0)
  const tts = useTextToSpeech({ rate: 0.95, pitch: 1 })
  useEffect(() => {
    if (ttsSpeakingRef.current && !tts.speaking) {
      ttsEndedAtRef.current = Date.now()
    }
    ttsSpeakingRef.current = tts.speaking
  }, [tts.speaking])
  const stt = useSpeechToText({
    onFinalTranscript: (text) => {
      if (ttsSpeakingRef.current || Date.now() - ttsEndedAtRef.current < 450) return
      setAnswerText((prev) => prev + (prev ? ' ' : '') + text)
    },
  })

  // Cheating event handler
  const handleCheatingEvent = useCallback(async (event) => {
    if (phase !== CANDIDATE_PHASE.ACTIVE) return

    setCheatingData((prev) => {
      const newEvents = [...prev.events, event]
      const highCount = newEvents.filter(
        (e) => e.severity === 'high' || e.severity === 'critical' || e.event_type === 'looking_down'
      ).length
      const medCount = newEvents.filter(
        (e) => e.severity === 'medium' && e.event_type !== 'looking_down'
      ).length
      const calculatedWarnings = highCount + Math.floor(medCount / 3)

      if (calculatedWarnings >= MAX_WARNINGS) {
        setPhase(CANDIDATE_PHASE.ABORTED)
      }

      return {
        ...prev,
        warning_count: calculatedWarnings,
        events: newEvents,
      }
    })

    setCurrentWarning(event)
    clearTimeout(warningTimerRef.current)
    warningTimerRef.current = setTimeout(() => setCurrentWarning(null), 6000)

    try {
      await api.post(`/live-interview/magic/${token}/cheat`, {
        event_type: event.event_type,
        severity: event.severity || 'medium',
        details: event.details || '',
      })
    } catch (e) {
      console.warn('Cheat event sync error:', e)
    }
  }, [phase, token])

  const fsGate = useFullscreenImmersive({
    onUnexpectedExit: () => {
      if (showEndConfirm) return
      handleCheatingEvent({
        event_type: 'fullscreen_exit',
        severity: 'high',
        details: 'Exited full-screen mode',
      })
    },
  })

  const confirmEndAssessment = async () => {
    setShowEndConfirm(false)
    stt.stopListening?.()
    tts.stop()
    try {
      await fsGate.exitImmersive()
    } catch (_) {}
    try {
      const timeTaken = questionStartAt ? Math.round((Date.now() - questionStartAt) / 1000) : questionTimer
      await magicWs.sendRequest('complete_session', {
        total_time_secs: timeElapsed + timeTaken,
      })
    } catch (_) {}
    setPhase(CANDIDATE_PHASE.COMPLETED)
  }

  // Play avatar video while Vedant is speaking; pause at calm listening pose (00:00) when done
  useEffect(() => {
    const vid = avatarVideoRef.current
    if (!vid) return
    if (tts.speaking) {
      vid.play().catch(() => {})
    } else {
      vid.pause()
      vid.currentTime = 0
    }
  }, [tts.speaking])

  // Proctoring ML hook — pre-warmed during system check so AI models are 100% active before test starts
  const [loadModels, setLoadModels] = useState(false)
  const [isLaunchingRoom, setIsLaunchingRoom] = useState(false)

  const detectionStatus = useAdvancedDetection({
    videoRef,
    canvasRef,
    onEvent: handleCheatingEvent,
    active: Boolean(phase === CANDIDATE_PHASE.SYSTEM_CHECK || phase === CANDIDATE_PHASE.ACTIVE || loadModels || isLaunchingRoom),
    isLive: phase === CANDIDATE_PHASE.ACTIVE,
    faceInterval: 650,
    objectInterval: 8000,
  })

  const handleStartFromSystemCheck = useCallback(async () => {
    const isReady = Boolean(detectionStatus?.allModelsReady || (detectionStatus?.mpReady && detectionStatus?.tfReady))
    if (!isReady) {
      setIsLaunchingRoom(true)
      return
    }

    try {
      await fsGate.enterImmersive()
    } catch (_) {}
    try {
      await handleStartSession()
    } catch (_) {}
  }, [fsGate, detectionStatus])

  useEffect(() => {
    if (!isLaunchingRoom) return
    let cancelled = false
    const checkAndLaunch = async () => {
      const isReady = Boolean(detectionStatus?.allModelsReady || (detectionStatus?.mpReady && detectionStatus?.tfReady))
      if (isReady && !cancelled) {
        setIsLaunchingRoom(false)
        try {
          await fsGate.enterImmersive()
        } catch (_) {}
        try {
          await handleStartSession()
        } catch (_) {}
      }
    }
    checkAndLaunch()

    // Fallback: after 20s if secondary network CDN was slow but primary face model is ready
    const timer = setTimeout(async () => {
      if (!cancelled && isLaunchingRoom && detectionStatus?.mpReady) {
        setIsLaunchingRoom(false)
        try {
          await fsGate.enterImmersive()
        } catch (_) {}
        try {
          await handleStartSession()
        } catch (_) {}
      }
    }, 20000)

    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [isLaunchingRoom, detectionStatus?.mpReady, detectionStatus?.tfReady, detectionStatus?.allModelsReady, fsGate])

  // Camera setup
  const startCamera = useCallback(async () => {
    if (streamRef.current && streamRef.current.active) {
      if (videoRef.current && videoRef.current.srcObject !== streamRef.current) {
        videoRef.current.srcObject = streamRef.current
        videoRef.current.play().catch(() => {})
      }
      setCameraReady(true)
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: 'user' },
        audio: false,
      })
      streamRef.current = stream
      if (videoRef.current) {
        videoRef.current.srcObject = stream
        videoRef.current.onloadedmetadata = () => {
          videoRef.current.play().catch(() => {})
          setCameraReady(true)
          if (canvasRef.current) {
            canvasRef.current.width = videoRef.current.videoWidth || 640
            canvasRef.current.height = videoRef.current.videoHeight || 480
          }
        }
      }
    } catch (e) {
      setCameraError(e.message?.includes('Permission') ? 'Camera permission denied' : 'Camera unavailable')
    }
  }, [])

  const stopCamera = useCallback(() => {
    streamRef.current?.getTracks().forEach((t) => t.stop())
    streamRef.current = null
    setCameraReady(false)
  }, [])

  useEffect(() => {
    const activePhases = [
      CANDIDATE_PHASE.SYSTEM_CHECK,
      CANDIDATE_PHASE.ACTIVE,
      CANDIDATE_PHASE.SUBMITTING_QUESTION,
    ]
    if (activePhases.includes(phase)) {
      startCamera()
    } else if (phase === CANDIDATE_PHASE.COMPLETED || phase === CANDIDATE_PHASE.ABORTED) {
      stopCamera()
    }
    return () => {
      if (phase === CANDIDATE_PHASE.COMPLETED || phase === CANDIDATE_PHASE.ABORTED) {
        stopCamera()
      }
    }
  }, [phase, startCamera, stopCamera])

  // Active Phase Timer
  useEffect(() => {
    if (phase === CANDIDATE_PHASE.ACTIVE) {
      timerRef.current = setInterval(() => setTimeElapsed((t) => t + 1), 1000)
    } else {
      clearInterval(timerRef.current)
    }
    return () => clearInterval(timerRef.current)
  }, [phase])

  // Per-Question Timer
  useEffect(() => {
    if (phase === CANDIDATE_PHASE.ACTIVE) {
      setQuestionTimer(0)
      setQuestionStartAt(Date.now())

      const limit = sessionData?.questions?.[currentQIdx]?.time_limit || 120
      qTimerRef.current = setInterval(() => {
        setQuestionTimer((t) => {
          const next = t + 1
          if (next >= limit) {
            clearInterval(qTimerRef.current)
            toast('Time limit reached. Submitting current answer...', { icon: '⏱' })
            handleAutoSubmit()
            return t
          }
          return next
        })
      }, 1000)
    } else {
      clearInterval(qTimerRef.current)
    }
    return () => clearInterval(qTimerRef.current)
  }, [phase, currentQIdx, sessionData])

  // Integrity listeners in ACTIVE phase
  useEffect(() => {
    if (phase !== CANDIDATE_PHASE.ACTIVE) return

    const onHide = () => {
      if (document.hidden) {
        handleCheatingEvent({ event_type: 'tab_switch', severity: 'critical', details: 'Tab switched during active assessment' })
        setPhase(CANDIDATE_PHASE.ABORTED)
      }
    }
    const onBlur = () => {
      handleCheatingEvent({ event_type: 'window_blur', severity: 'critical', details: 'Window focus lost / switched to another application' })
    }
    const onPaste = (e) => {
      const txt = e.clipboardData?.getData('text') || ''
      if (txt.length > 15) {
        handleCheatingEvent({ event_type: 'copy_paste', severity: 'high', details: `${txt.length} chars pasted` })
      }
    }
    const onDevTools = (e) => {
      if (e.key === 'F12' || (e.ctrlKey && e.shiftKey && ['I', 'J', 'C', 'i', 'j', 'c'].includes(e.key))) {
        e.preventDefault()
        handleCheatingEvent({ event_type: 'devtools_opened', severity: 'high', details: 'Developer tools shortcut pressed' })
      }
    }

    document.addEventListener('visibilitychange', onHide)
    window.addEventListener('blur', onBlur)
    document.addEventListener('paste', onPaste)
    window.addEventListener('keydown', onDevTools)

    return () => {
      document.removeEventListener('visibilitychange', onHide)
      window.removeEventListener('blur', onBlur)
      document.removeEventListener('paste', onPaste)
      window.removeEventListener('keydown', onDevTools)
    }
  }, [phase, handleCheatingEvent])

  const questions = sessionData?.questions || []
  const currentQ = questions[currentQIdx]
  const totalQ = questions.length
  const isLastQ = currentQIdx >= totalQ - 1

  // Start Session (Candidate launches from system check)
  const handleStartSession = async () => {
    try {
      await api.post(`/live-interview/magic/${token}/start`)
      spokenForQRef.current = -1
      setPhase(CANDIDATE_PHASE.ACTIVE)
    } catch (err) {
      toast.error('Failed to start interview session.')
    }
  }

  // Answer Submit Logic (Blind progression)
  const handleSubmitAnswer = async ({ answerText: text, answerSource = 'text' }) => {
    if (!currentQ || !token) return

    tts.stop()
    stt.stopListening?.()
    setPhase(CANDIDATE_PHASE.SUBMITTING_QUESTION)

    const timeTaken = questionStartAt ? Math.round((Date.now() - questionStartAt) / 1000) : questionTimer

    const isFollowup = Boolean(activeFollowUp)
    const payload = {
      question_id: currentQ.id,
      question_text: isFollowup ? activeFollowUp : currentQ.text,
      category: currentQ.category || 'technical',
      answer: text || 'No response provided.',
      answer_source: answerSource,
      time_taken_secs: timeTaken,
      reattempted: false,
      is_followup: isFollowup,
    }

    try {
      const data = await magicWs.sendRequest('submit_answer', payload)
      setAnswerText('')
      stt.resetTranscript?.()

      if (data?.follow_up_question && !isFollowup) {
        setActiveFollowUp(data.follow_up_question)
        setPhase(CANDIDATE_PHASE.ACTIVE)
      } else {
        setActiveFollowUp(null)
        if (isLastQ) {
          await magicWs.sendRequest('complete_session', { total_time_secs: timeElapsed + timeTaken })
          await fsGate.exitImmersive()
          stopCamera()
          setPhase(CANDIDATE_PHASE.COMPLETED)
        } else {
          setCurrentQIdx((i) => i + 1)
          setPhase(CANDIDATE_PHASE.ACTIVE)
        }
      }
    } catch (err) {
      console.error('Answer submission failed:', err)
      toast.error('Failed to submit answer. Continuing...')
      if (isLastQ) {
        setPhase(CANDIDATE_PHASE.COMPLETED)
      } else {
        setCurrentQIdx((i) => i + 1)
        setPhase(CANDIDATE_PHASE.ACTIVE)
      }
    }
  }

  const handleAutoSubmit = () => {
    handleSubmitAnswer({ answerText: answerText || 'Time expired.', answerSource: 'text' })
  }

  // Question speech hook
  const handleQuestionRevealed = useCallback(() => {
    if (phase !== CANDIDATE_PHASE.ACTIVE || !currentQ || activeFollowUp) return
    if (spokenForQRef.current === currentQIdx) return
    spokenForQRef.current = currentQIdx
    if (tts.supported) {
      tts.speak(currentQ.text)
    } else if (stt.supported && !stt.listening) {
      setTimeout(() => stt.startListening?.(), 250)
    }
  }, [phase, currentQ, currentQIdx, activeFollowUp, tts, stt])

  // Speak follow-up question immediately when AI asks one
  useEffect(() => {
    if (phase !== CANDIDATE_PHASE.ACTIVE || !activeFollowUp) {
      spokenFollowUpRef.current = ''
      return
    }
    if (spokenFollowUpRef.current === activeFollowUp) return
    spokenFollowUpRef.current = activeFollowUp
    if (tts.supported) {
      tts.speak(activeFollowUp)
    } else if (stt.supported && !stt.listening) {
      setTimeout(() => stt.startListening?.(), 250)
    }
  }, [phase, activeFollowUp, tts, stt])

  // Always keep microphone active during YOUR TURN (never while AI is speaking or about to speak)
  useEffect(() => {
    if (phase !== CANDIDATE_PHASE.ACTIVE) {
      wasSpeakingRef.current = false
      return
    }
    if (tts.speaking) {
      wasSpeakingRef.current = true
      if (stt.listening) stt.stopListening?.()
      return
    }
    if (tts.supported && !activeFollowUp && spokenForQRef.current !== currentQIdx) {
      return
    }
    if (stt.supported && !stt.listening) {
      const delay = wasSpeakingRef.current ? 500 : 800
      wasSpeakingRef.current = false
      const t = setTimeout(() => stt.startListening?.(), delay)
      return () => clearTimeout(t)
    }
  }, [tts.speaking, tts.supported, phase, activeFollowUp, currentQIdx, stt.supported, stt.listening])

  const repeatQuestion = useCallback(() => {
    const textToSpeak = activeFollowUp || currentQ?.text
    if (textToSpeak) tts.speak(textToSpeak)
  }, [activeFollowUp, currentQ, tts])

  // Silence-detection auto-submit
  const silenceTimerRef = useRef(null)
  const autoSubmittingRef = useRef(false)
  const fullSpokenCandidate = (answerText ? answerText + (stt?.interimTranscript ? ' ' + stt.interimTranscript : '') : (stt?.interimTranscript || stt?.transcript || '')).trim()

  useEffect(() => {
    clearTimeout(silenceTimerRef.current)
    if (phase !== CANDIDATE_PHASE.ACTIVE || aiSpeaking) return
    if (!fullSpokenCandidate || fullSpokenCandidate.length < 5) return

    silenceTimerRef.current = setTimeout(() => {
      if (autoSubmittingRef.current) return
      autoSubmittingRef.current = true
      handleSubmitAnswer({ answerText: fullSpokenCandidate, answerSource: 'voice' })
    }, 2400)
    return () => clearTimeout(silenceTimerRef.current)
  }, [fullSpokenCandidate, phase, aiSpeaking])

  useEffect(() => {
    if (phase !== CANDIDATE_PHASE.SUBMITTING_QUESTION) {
      autoSubmittingRef.current = false
    }
  }, [phase])

  const q = currentQ
  const aiSpeaking = tts.speaking
  const activeQuestionText = activeFollowUp || q?.text || ''
  const { visibleText: streamedQuestionText, streaming: isStreamingQ } = useChunkedText(
    phase === CANDIDATE_PHASE.ACTIVE ? activeQuestionText : '',
    1,
    85
  )

  // ── 1. Loading Phase ───────────────────────────────────────────────────────
  if (phase === CANDIDATE_PHASE.LOADING) {
    return (
      <div className="min-h-screen bg-[#F8FAFC] flex flex-col items-center justify-center p-4">
        <div className="w-12 h-12 rounded-2xl bg-blue-50 border border-blue-200 flex items-center justify-center text-blue-600 mb-4 animate-pulse">
          <Sparkles className="h-6 w-6" />
        </div>
        <h2 className="text-base font-extrabold text-slate-900">
          Loading AI Assessment Environment...
        </h2>
        <p className="text-xs text-slate-500 mt-1">Verifying secure token & company parameters</p>
      </div>
    )
  }

  // ── 2. Error / Expired Phase ──────────────────────────────────────────────
  if (phase === CANDIDATE_PHASE.ERROR) {
    return (
      <div className="min-h-screen bg-[#F8FAFC] flex items-center justify-center p-6 font-sans">
        <motion.div
          initial={{ opacity: 0, scale: 0.95 }}
          animate={{ opacity: 1, scale: 1 }}
          className="max-w-md w-full bg-white rounded-3xl border border-slate-200 p-8 text-center shadow-xl"
        >
          <div className="h-14 w-14 rounded-2xl bg-rose-50 text-rose-600 flex items-center justify-center mx-auto mb-4 border border-rose-100">
            <AlertTriangle className="h-7 w-7" />
          </div>
          <h2 className="text-xl font-extrabold text-slate-900">
            Assessment Link Unavailable
          </h2>
          <p className="text-xs sm:text-sm text-slate-600 mt-2 leading-relaxed">
            {errorMessage || 'This invitation link is invalid or has expired.'}
          </p>
          <div className="mt-6 p-3.5 bg-slate-50 rounded-2xl border border-slate-100 text-xs text-slate-500 text-left">
            <span className="font-bold text-slate-700 block mb-0.5">Need assistance?</span>
            Please contact the recruiting team that issued your invitation for a refreshed access link.
          </div>
        </motion.div>
      </div>
    )
  }

  // ── 3. Completed Blind Phase ──────────────────────────────────────────────
  if (phase === CANDIDATE_PHASE.COMPLETED) {
    return <EmployerAssessmentComplete sessionData={sessionData} />
  }

  // ── 4. Aborted Integrity Phase ───────────────────────────────────────────
  if (phase === CANDIDATE_PHASE.ABORTED) {
    return (
      <div className="min-h-screen bg-[#F8FAFC] flex items-center justify-center p-6">
        <motion.div
          initial={{ opacity: 0, scale: 0.95 }}
          animate={{ opacity: 1, scale: 1 }}
          className="max-w-md w-full bg-white rounded-3xl border border-rose-200 p-8 text-center shadow-2xl"
        >
          <div className="h-14 w-14 mx-auto rounded-2xl bg-rose-50 text-rose-600 flex items-center justify-center mb-4 border border-rose-100">
            <XCircle className="h-7 w-7" />
          </div>
          <h2 className="text-xl font-extrabold text-slate-900">
            Assessment Terminated
          </h2>
          <p className="text-xs sm:text-sm text-slate-600 mt-2 leading-relaxed">
            Repeated security integrity flags or application switches were recorded. To ensure fair evaluation standards, this assessment has ended.
          </p>
          <p className="text-xs text-slate-400 mt-4">
            A report of recorded activity has been securely logged for the employer's review.
          </p>
        </motion.div>
      </div>
    )
  }

  // ── 5. Branded Welcome Landing (Bypass Setup) ─────────────────────────────
  if (phase === CANDIDATE_PHASE.WELCOME) {
    const company = sessionData?.company_name || 'Hiring Organization'
    const role = sessionData?.job_title || 'Position'
    const count = sessionData?.total_questions || 6

    return (
      <div className="min-h-screen bg-gradient-to-b from-[#F8FAFC] via-[#EFF6FF] to-[#F1F5F9] flex items-center justify-center p-4 sm:p-6 font-sans">
        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          className="max-w-xl w-full bg-white rounded-3xl border border-slate-200 shadow-[0_25px_70px_-15px_rgba(15,23,42,0.1)] p-8 sm:p-10 relative overflow-hidden"
        >
          <div className="absolute top-0 left-0 right-0 h-2 bg-blue-600" />

          {/* Invitation Banner */}
          <div className="flex items-center gap-3 mb-6">
            <div className="w-12 h-12 rounded-2xl bg-blue-600 text-white flex items-center justify-center font-black text-lg shadow-xs shrink-0">
              <Building2 size={22} />
            </div>
            <div>
              <span className="text-[11px] font-bold text-blue-700 bg-blue-50 border border-blue-200/60 rounded-full px-2.5 py-0.5 uppercase tracking-wider">
                Official Interview Invitation
              </span>
              <p className="text-xs text-slate-400 mt-0.5">Enterprise AI Screening Portal</p>
            </div>
          </div>

          <h1 className="text-2xl sm:text-3xl font-extrabold text-slate-900 tracking-tight leading-snug">
            You have been invited by <span className="text-blue-600">{company}</span> for the{' '}
            <span className="text-slate-900">{role}</span> interview.
          </h1>

          <p className="text-xs sm:text-sm text-slate-600 mt-3 leading-relaxed">
            The hiring team has configured a targeted AI assessment tailored to the role's responsibilities and technical stack.
          </p>

          {/* Key Parameters Cards */}
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 my-6">
            <div className="p-3.5 bg-slate-50 rounded-2xl border border-slate-100 text-center">
              <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block">Questions</span>
              <span className="text-lg font-black text-slate-900 mt-0.5 block">{count} Questions</span>
            </div>

            <div className="p-3.5 bg-slate-50 rounded-2xl border border-slate-100 text-center">
              <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block">Format</span>
              <span className="text-xs font-bold text-blue-700 mt-1 block capitalize">{sessionData?.interview_type || 'Mixed'}</span>
            </div>

            <div className="p-3.5 bg-slate-50 rounded-2xl border border-slate-100 text-center col-span-2 sm:col-span-1">
              <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block">Est. Duration</span>
              <span className="text-lg font-black text-emerald-700 mt-0.5 block">~15–20 min</span>
            </div>
          </div>

          {/* Security & Proctoring Checklist */}
          <div className="p-4 rounded-2xl bg-blue-50/70 border border-blue-100 mb-8 space-y-2 text-left">
            <div className="flex items-center gap-2 text-xs font-bold text-blue-950 uppercase tracking-wider">
              <ShieldCheck size={16} className="text-blue-600 shrink-0" />
              <span>Assessment & Proctoring Guidelines:</span>
            </div>
            <ul className="text-xs text-blue-900/75 space-y-1.5 pl-5 list-disc font-medium leading-relaxed">
              <li>Camera & microphone check required before entering terminal.</li>
              <li>Continuous AI proctoring tracks window focus and visual integrity.</li>
              <li>Responses are submitted blindly and securely evaluated for the hiring team.</li>
            </ul>
          </div>

          {/* Action CTA */}
          <button
            type="button"
            onClick={() => setPhase(CANDIDATE_PHASE.SYSTEM_CHECK)}
            className="w-full h-12 rounded-2xl bg-blue-600 hover:bg-blue-700 text-white font-bold text-sm flex items-center justify-center gap-2 shadow-xs transition cursor-pointer"
          >
            <span>Proceed to System & Camera Check</span>
            <ArrowRight size={16} />
          </button>
        </motion.div>
      </div>
    )
  }

  // ── 6. System Check Phase ─────────────────────────────────────────────────
  if (isLaunchingRoom) {
    return (
      <ImmersiveShell active={fsGate.immersive}>
        <div className="fixed inset-0 z-[999999] w-screen h-screen bg-[#F5F7FB] flex flex-col items-center justify-center p-6 text-center select-none">
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            className="max-w-[460px] w-full bg-white rounded-3xl p-8 shadow-2xl border border-blue-100 flex flex-col items-center space-y-6"
          >
            <div className="relative w-16 h-16 rounded-2xl bg-gradient-to-tr from-[#2E9BDA] to-[#1d6fa5] flex items-center justify-center text-white shadow-lg shadow-[#2E9BDA]/25">
              <Bot className="w-8 h-8" />
              <div className="absolute inset-0 rounded-2xl border-2 border-[#2E9BDA] animate-ping opacity-30" />
            </div>

            <div className="space-y-2">
              <h3 className="text-[20px] font-black text-blue-950">
                Initializing AI Proctoring Engine
              </h3>
              <p className="text-[13px] text-blue-900/55 font-medium leading-relaxed">
                Loading facial tracking &amp; gaze detection models in the background. Entering assessment room...
              </p>
            </div>

            <div className="w-full space-y-2.5 text-left bg-slate-50 border border-blue-100/80 rounded-2xl p-4 text-[12.5px] font-semibold text-blue-950">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600" /> Camera &amp; Microphone
                </span>
                <span className="text-emerald-700 font-bold text-[11px] bg-emerald-50 px-2 py-0.5 rounded-full border border-emerald-200">VERIFIED</span>
              </div>
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2">
                  {(detectionStatus?.allModelsReady || (detectionStatus?.mpReady && detectionStatus?.tfReady)) ? (
                    <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                  ) : (
                    <Loader2 className="w-4 h-4 text-[#2E9BDA] animate-spin" />
                  )}
                  AI FaceMesh &amp; Proctoring Engines
                </span>
                <span className={`font-bold text-[11px] px-2 py-0.5 rounded-full border ${
                  (detectionStatus?.allModelsReady || (detectionStatus?.mpReady && detectionStatus?.tfReady))
                    ? 'text-emerald-700 bg-emerald-50 border-emerald-200'
                    : 'text-[#1d6fa5] bg-blue-50 border-blue-200 animate-pulse'
                }`}>
                  {(detectionStatus?.allModelsReady || (detectionStatus?.mpReady && detectionStatus?.tfReady)) ? 'READY' : 'ACTIVATING...'}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2">
                  <Loader2 className="w-4 h-4 text-[#2E9BDA] animate-spin" />
                  AI Assessment Session
                </span>
                <span className="text-[#1d6fa5] font-bold text-[11px] bg-blue-50 px-2 py-0.5 rounded-full border border-blue-200 animate-pulse">
                  PREPARING
                </span>
              </div>
            </div>
          </motion.div>
        </div>
      </ImmersiveShell>
    )
  }

  if (phase === CANDIDATE_PHASE.SYSTEM_CHECK) {
    return (
      <div className="min-h-screen bg-gradient-to-b from-[#F8FAFC] via-[#EFF6FF] to-[#F1F5F9] py-8 sm:py-12 px-4 sm:px-6 lg:px-8 flex items-center justify-center font-sans">
        <div className="max-w-6xl w-full mx-auto">
          <SystemCheckStep
            videoRef={videoRef}
            canvasRef={canvasRef}
            cameraReady={cameraReady}
            cameraError={cameraError}
            startCamera={startCamera}
            detectionStatus={detectionStatus}
            onPrepareAi={() => setLoadModels(true)}
            onBack={() => setPhase(CANDIDATE_PHASE.WELCOME)}
            onComplete={handleStartFromSystemCheck}
          />
        </div>
      </div>
    )
  }

  // ── 7. Active Live Terminal Phase ─────────────────────────────────────────
  const timeLimit = q?.time_limit || 120
  const remaining = Math.max(0, timeLimit - questionTimer)

  return (
    <ImmersiveShell active={fsGate.immersive}>
      <div className="fixed inset-0 z-[999999] w-screen h-screen bg-[#F5F7FB] flex flex-col overflow-hidden font-sans">
        
        {/* Warnings Modal */}
        <CheatingWarningModal
          event={currentWarning}
          warningCount={cheatingData.warning_count}
          maxWarnings={MAX_WARNINGS}
          onDismiss={() => setCurrentWarning(null)}
        />

        <EndSessionModal
          open={showEndConfirm}
          onCancel={() => setShowEndConfirm(false)}
          onConfirm={confirmEndAssessment}
          title="End this interview session?"
          description="Leaving now will conclude your assessment and submit your responses captured so far to the hiring team. Are you sure you want to exit?"
          stayLabel="Stay & Continue"
          confirmLabel="End Assessment"
        />

        {/* Top Header */}
        <div className="h-16 bg-white border-b border-blue-100 flex items-center justify-between px-6 shrink-0">
          <div className="flex items-center gap-3.5">
            <div className="h-9 w-9 rounded-xl bg-blue-600 text-white font-black text-sm flex items-center justify-center shadow-xs">
              {sessionData?.company_name?.[0] || 'C'}
            </div>
            <div>
              <p className="text-sm font-extrabold text-blue-950 leading-tight">
                {sessionData?.company_name || 'CareerShala'} Assessment
              </p>
              <p className="text-[11.5px] text-blue-900/45 font-semibold">
                {sessionData?.job_title || 'Position'}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2 bg-slate-50 border border-blue-100 rounded-full px-3.5 py-1.5">
              <span className={`h-2 w-2 rounded-full ${aiSpeaking ? 'bg-blue-500' : 'bg-emerald-500'}`} />
              <span className="font-mono text-xs font-bold text-blue-900/70 tabular-nums">
                {fmt(timeElapsed)}
              </span>
            </div>

            <span className="text-[11px] font-bold text-emerald-700 bg-emerald-50 border border-emerald-200 px-2.5 py-1 rounded-full">
              Live Proctoring Active
            </span>

            {/* End Assessment Button */}
            <button
              type="button"
              onClick={() => setShowEndConfirm(true)}
              className="inline-flex items-center gap-1.5 h-9 px-3.5 rounded-xl border border-rose-200 bg-rose-50/70 text-rose-700 text-xs font-bold hover:bg-rose-100 hover:border-rose-300 transition-all cursor-pointer shadow-xs ml-1"
            >
              <LogOut className="h-3.5 w-3.5" /> End Assessment
            </button>
          </div>
        </div>

        {/* Body Layout: Large Dual-Video Stage + Right Proctoring Sidebar */}
        <div className="flex-1 flex overflow-hidden min-h-0">
          <div className="flex-1 flex flex-col gap-3 p-4 overflow-hidden min-h-0">
            {/* Large 50/50 Dual-Video Stage: Alex (AI with Question Captions) + Candidate Camera (with Voice & Mic) */}
            <div className="flex-1 min-h-0 grid grid-cols-1 md:grid-cols-2 gap-4">
              {/* Left Video Tile: Alex — AI Interviewer + Animated Eye-Level Question Overlay */}
              <div
                className="relative rounded-2xl overflow-hidden w-full h-full min-h-[300px] border-2 transition-all duration-500 bg-slate-950 shadow-sm"
                style={{
                  borderColor: aiSpeaking ? 'rgba(139,92,246,0.75)' : 'rgba(46,155,218,0.3)',
                  boxShadow: aiSpeaking
                    ? '0 0 0 4px rgba(139,92,246,0.16), 0 18px 36px -14px rgba(139,92,246,0.45)'
                    : '0 8px 24px -16px rgba(15,23,42,0.2)',
                }}
              >
                <video
                  ref={avatarVideoRef}
                  preload="auto"
                  loop
                  muted={true}
                  playsInline
                  crossOrigin="anonymous"
                  onCanPlay={() => {
                    if (tts.speaking && avatarVideoRef.current?.paused) {
                      avatarVideoRef.current.play().catch(() => {})
                    }
                  }}
                  onError={(e) => console.warn('[LiveAssessmentCandidate] Avatar video load error:', e)}
                  className="absolute inset-0 w-full h-full object-cover object-[50%_65%] z-0"
                >
                  <source src="/interviewer-avatar.mp4" type="video/mp4" />
                </video>

                <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-black/55 via-transparent to-black/50 z-10" />

                <div className="absolute top-3 left-3 z-20 flex items-center gap-1.5 bg-black/55 backdrop-blur-sm rounded-full px-2.5 py-1 border border-white/10">
                  <span className="h-1.5 w-1.5 rounded-full bg-rose-500 animate-pulse" />
                  <span className="text-white text-[10px] font-extrabold tracking-wide">AI · LIVE</span>
                </div>

                <div className="absolute top-3 right-3 z-20 flex items-center gap-2">
                  {q && (
                    <span className="rounded-full px-2.5 py-1 text-[10px] font-mono font-bold text-white bg-black/55 backdrop-blur-sm border border-white/10">
                      Q{currentQIdx + 1} / {totalQ}
                    </span>
                  )}
                  <motion.div
                    animate={aiSpeaking ? { scale: [1, 1.04, 1] } : { scale: 1 }}
                    transition={{ duration: 1.4, repeat: aiSpeaking ? Infinity : 0 }}
                    className={`rounded-full px-2.5 py-1 text-[10px] font-bold text-white shadow-sm ${aiSpeaking ? 'bg-violet-600' : 'bg-[#2E9BDA]'}`}
                  >
                    {aiSpeaking ? "AI'S TURN" : 'YOUR TURN'}
                  </motion.div>
                </div>

                {/* Top Eye-Level Question Captions with Smooth Next-Question Transition */}
                <AnimatePresence mode="wait">
                  <motion.div
                    key={phase === CANDIDATE_PHASE.SUBMITTING_QUESTION ? 'eval-cap' : `cap-${currentQIdx}-${activeFollowUp ? 'fu' : 'main'}`}
                    initial={{ opacity: 0, y: -10, scale: 0.985 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    exit={{ opacity: 0, y: 8, scale: 0.985 }}
                    transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }}
                    onAnimationComplete={() => {
                      if (phase === CANDIDATE_PHASE.ACTIVE) handleQuestionRevealed()
                    }}
                    className="absolute top-12 left-3 right-3 z-20 bg-black/60 backdrop-blur-md rounded-2xl p-3.5 border border-white/15 space-y-1.5 shadow-xl"
                  >
                    <div className="flex items-center gap-2">
                      <span className="text-[10px] font-extrabold uppercase tracking-wider text-sky-300">
                        {(q?.category || 'TECHNICAL').toUpperCase()}
                      </span>
                      {activeFollowUp && (
                        <span className="text-[9.5px] font-extrabold px-2 py-0.5 rounded-full bg-violet-500/85 text-white">
                          FOLLOW-UP
                        </span>
                      )}
                    </div>

                    {phase === CANDIDATE_PHASE.SUBMITTING_QUESTION ? (
                      <div className="flex items-center gap-2 text-[13px] font-semibold text-sky-300 py-1">
                        <Loader2 className="w-4 h-4 animate-spin" />
                        Evaluating &amp; preparing next question...
                      </div>
                    ) : (
                      <p className="text-[13.5px] sm:text-[14.5px] font-semibold text-white leading-snug">
                        {streamedQuestionText}
                        {isStreamingQ && <span className="inline-block w-1.5 h-4 ml-1 bg-sky-400 align-middle animate-pulse" />}
                      </p>
                    )}
                  </motion.div>
                </AnimatePresence>

                {/* Minimal Vedant Footer */}
                <div className="absolute bottom-3 left-3 right-3 z-20 bg-black/45 backdrop-blur-sm rounded-xl px-3 py-2 border border-white/10 flex items-center justify-between">
                  <div className="min-w-0">
                    <p className="text-[12px] font-bold text-white leading-tight truncate">Vedant</p>
                    <p className="text-[10px] text-slate-300 font-medium">AI Technical Interviewer</p>
                  </div>
                  {aiSpeaking && (
                    <div className="flex items-center gap-0.5 shrink-0">
                      <span className="w-1 h-3 rounded-full bg-violet-400 animate-pulse" />
                      <span className="w-1 h-4 rounded-full bg-violet-300 animate-pulse delay-75" />
                      <span className="w-1 h-2 rounded-full bg-violet-400 animate-pulse delay-150" />
                    </div>
                  )}
                </div>
              </div>

              {/* Right Video Tile: Candidate Camera + Active Speaker Glow */}
              <div
                className="w-full h-full min-h-[300px] overflow-hidden rounded-2xl transition-all duration-500"
                style={{
                  boxShadow: !aiSpeaking && stt.listening
                    ? '0 0 0 3px rgba(16,185,129,0.22), 0 18px 36px -14px rgba(16,185,129,0.35)'
                    : '0 8px 24px -16px rgba(15,23,42,0.2)',
                }}
              >
                <DetectionPanel
                  detectionStatus={detectionStatus}
                  videoRef={videoRef}
                  canvasRef={canvasRef}
                  warningCount={cheatingData.warning_count}
                  maxWarnings={MAX_WARNINGS}
                  cheatingScore={cheatingData.score}
                  hideIntegrity={true}
                  videoOnly={true}
                  overlayContent={
                    phase === CANDIDATE_PHASE.ACTIVE && q ? (
                      <CandidateVoiceStrip
                        isRecording={Boolean(stt?.listening)}
                        statusLabel={aiSpeaking ? 'Vedant is speaking...' : stt?.listening ? 'Listening' : 'Connecting mic...'}
                        remaining={remaining}
                        value={answerText}
                        interim={stt?.listening ? stt?.transcript : ''}
                      />
                    ) : null
                  }
                />
              </div>
            </div>

            <HorizontalQuestionBar currentQIdx={currentQIdx} totalQ={totalQ} isActive={phase === CANDIDATE_PHASE.ACTIVE} />
          </div>

          <ProctoringRightSidebar
            cheatingData={cheatingData}
            maxWarnings={MAX_WARNINGS}
            detectionStatus={detectionStatus}
            videoRef={videoRef}
            canvasRef={canvasRef}
            blindAssessment={true}
          />
        </div>
      </div>
    </ImmersiveShell>
  )
}
