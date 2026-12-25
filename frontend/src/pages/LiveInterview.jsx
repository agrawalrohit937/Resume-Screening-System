/**
 * LiveInterviewV2 — AI Live Interview Terminal (v3)
 *
 * Fixes vs previous version:
 *  1. Sidebar white-gap: the interview screen renders as a fixed,
 *     full-viewport layer (inset-0, very high z-index) while active, so it
 *     physically covers the page no matter what the outer Layout reserves
 *     for the sidebar.
 *  2. "Exit Practice" now reliably works: it uses a CUSTOM in-page confirm
 *     modal instead of window.confirm(). Native confirm()/alert() dialogs
 *     silently force the browser out of fullscreen the instant they open —
 *     before the user even answers — which was tripping the "unexpected
 *     exit" → cheating-warning path and could even auto-abort the session.
 *     Confirming now calls session.resetSession() directly, so the user is
 *     always dropped back on the true first screen (role setup).
 *  3. The AI avatar now only starts "speaking" (real speech synthesis)
 *     AFTER the question card's entrance animation finishes — wired via
 *     framer-motion's onAnimationComplete — instead of speaking instantly
 *     while the card is still sliding in.
 *  4. Visual language: violet/indigo = "AI's turn" (avatar speaking),
 *     brand blue = "your turn" (you can answer). Full redesign to match
 *     the rest of the onboarding flow (RoleConfigStep / GuidelinesStep /
 *     SystemCheckStep) instead of being a visually disconnected screen.
 */
import React, { useState, useEffect, useRef, useCallback } from 'react'
import { useLocation } from 'react-router-dom'
import { motion, AnimatePresence } from 'framer-motion'
import { Bot, LogOut, AlertTriangle, CheckCircle2, Loader2 } from 'lucide-react'

import { useInterviewSession, SESSION_PHASE } from '../hooks/useInterviewSession'
import { useSpeechToText, useTextToSpeech, useChunkedText } from '../hooks/useSpeech'
import { useAdvancedDetection } from '../hooks/useAdvancedDetection'
import { useFullscreenImmersive } from '../hooks/useFullscreenImmersive'
import DetectionPanel from '../components/detection/DetectionPanel'

import InterviewReport from '../components/interview/InterviewReport'
import ImmersiveShell from '../components/interview/onboarding/ImmersiveShell'
import CheatingWarningModal from '../components/detection/CheatingWarningModal'
import RoleConfigStep from '../components/interview/onboarding/RoleConfigStep'
import GuidelinesStep from '../components/interview/onboarding/GuidelinesStep'
import SystemCheckStep from '../components/interview/onboarding/SystemCheckStep'
import {
  EndSessionModal,
  ProctoringRightSidebar,
  HorizontalQuestionBar,
  CandidateVoiceStrip,
  MAX_WARNINGS,
  fmt,
} from '../components/interview/LiveTerminalParts'

const DIFF_CONFIG = {
  warmup: { color: 'text-emerald-600', bg: 'bg-emerald-50', border: 'border-emerald-200', label: 'Warm-up', time: 120 },
  real_interview: { color: 'text-[#1d6fa5]', bg: 'bg-[#2E9BDA]/10', border: 'border-[#2E9BDA]/25', label: 'Real Interview', time: 180 },
  challenge: { color: 'text-rose-600', bg: 'bg-rose-50', border: 'border-rose-200', label: 'Challenge', time: 240 },
}

// ── In-Tile Candidate Voice Overlay (rendered inside Candidate Camera tile) ─
const CandidateVoiceOverlay = React.memo(function CandidateVoiceOverlay({
  value,
  onSubmit,
  loading,
  questionTimer,
  diffCfg,
  sttHook,
  isSpeaking,
}) {
  const timeLimit = diffCfg?.time || 180
  const remaining = Math.max(0, timeLimit - questionTimer)
  const isRecording = Boolean(sttHook?.listening)
  const interim = sttHook?.interimTranscript || ''
  const fullSpoken = (value ? value + (interim ? ' ' + interim : '') : interim).trim()

  const silenceTimerRef = useRef(null)
  const autoSubmittingRef = useRef(false)
  const onSubmitRef = useRef(onSubmit)
  onSubmitRef.current = onSubmit

  useEffect(() => {
    clearTimeout(silenceTimerRef.current)
    if (isSpeaking || loading) return
    if (!fullSpoken || fullSpoken.length < 5) return

    silenceTimerRef.current = setTimeout(async () => {
      if (autoSubmittingRef.current) return
      autoSubmittingRef.current = true
      const ok = await onSubmitRef.current({ answerText: fullSpoken, answerSource: 'spoken' })
      if (!ok) autoSubmittingRef.current = false
    }, 2400)
    return () => clearTimeout(silenceTimerRef.current)
  }, [fullSpoken, isSpeaking, loading])

  useEffect(() => {
    if (!loading) autoSubmittingRef.current = false
  }, [loading])

  const statusLabel = loading
    ? 'Evaluating response...'
    : isSpeaking
    ? 'Vedant is speaking...'
    : isRecording
    ? 'Listening'
    : 'Connecting mic...'

  return (
    <CandidateVoiceStrip
      isRecording={isRecording}
      statusLabel={statusLabel}
      remaining={remaining}
      value={value}
      interim={interim}
    />
  )
})

// ══════════════════════════════════════════════════════════════════════════
export default function LiveInterviewV2() {
  const location = useLocation()
  const navState = location.state || {}

  const session = useInterviewSession()
  const [briefStep, setBriefStep] = useState('guidelines')

  const videoRef = useRef(null)
  const canvasRef = useRef(null)
  const streamRef = useRef(null)
  const avatarVideoRef = useRef(null)
  const [cameraReady, setCameraReady] = useState(false)
  const [cameraError, setCameraError] = useState(null)
  const [answerText, setAnswerText] = useState('')
  const [currentWarning, setCurrentWarning] = useState(null)
  const warningTimerRef = useRef(null)
  const [showEndConfirm, setShowEndConfirm] = useState(false)
  const spokenForQRef = useRef(-1)

  const handleCheatingEvent = useCallback((event) => {
    if (session.phase !== SESSION_PHASE.ACTIVE) return
    session.recordCheatingEvent(event)
    setCurrentWarning(event)
    clearTimeout(warningTimerRef.current)
    warningTimerRef.current = setTimeout(() => setCurrentWarning(null), 6000)
  }, [session])

  const fsGate = useFullscreenImmersive({
    onUnexpectedExit: () => handleCheatingEvent({ event_type: 'fullscreen_exit', severity: 'high', details: 'Exited full-screen mode' }),
  })

  const ttsSpeakingRef = useRef(false)
  const ttsEndedAtRef = useRef(0)

  const stt = useSpeechToText({
    onFinalTranscript: (text) => {
      if (ttsSpeakingRef.current || Date.now() - ttsEndedAtRef.current < 450) return
      setAnswerText((prev) => prev + (prev ? ' ' : '') + text)
    },
  })

  // Real speech synthesis for the AI interviewer's questions.
  const tts = useTextToSpeech({ rate: 0.95, pitch: 1 })
  useEffect(() => {
    if (ttsSpeakingRef.current && !tts.speaking) {
      ttsEndedAtRef.current = Date.now()
    }
    ttsSpeakingRef.current = tts.speaking
  }, [tts.speaking])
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
  }, [tts.speaking]);

  // Load models ONLY on demand when user clicks "Enter Full-Screen & Start" (zero AI overhead during setup)
  const [loadModels, setLoadModels] = useState(false)
  const [isLaunchingRoom, setIsLaunchingRoom] = useState(false)

  const detectionStatus = useAdvancedDetection({
    videoRef, canvasRef, onEvent: handleCheatingEvent,
    active: Boolean(loadModels || session.phase === SESSION_PHASE.ACTIVE),
    isLive: session.phase === SESSION_PHASE.ACTIVE,
    faceInterval: 650,
    objectInterval: 2500,
  })

  const handleDismissWarning = useCallback(() => {
    setCurrentWarning(null)
    clearTimeout(warningTimerRef.current)
    detectionStatus?.setGraceCooldown?.(4500)
  }, [detectionStatus])

  // Pre-load AI proctoring models as soon as candidate arrives on BRIEFING
  useEffect(() => {
    if (session.phase === SESSION_PHASE.BRIEFING) {
      setLoadModels(true)
    }
  }, [session.phase])

  const handleStartFromSystemCheck = useCallback(async () => {
    setLoadModels(true)
    const isReady = Boolean(detectionStatus?.allModelsReady || (detectionStatus?.mpReady && detectionStatus?.tfReady))

    if (!isReady) {
      // Hold entering full-screen until all models finish activating!
      setIsLaunchingRoom(true)
      return
    }

    // All models are 100% active and verified! Now safely enter full-screen and start test room
    try {
      await fsGate.enterImmersive()
    } catch (_) {}
    try {
      await session.startSession()
    } catch (_) {}
  }, [fsGate, session, detectionStatus])

  // Automatically enter full-screen and start test room once ALL models are 100% active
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
          await session.startSession()
        } catch (_) {}
      }
    }

    checkAndLaunch()

    // Fallback: after 20s if network CDN was slow, allow manual skip or fallback
    const timer = setTimeout(async () => {
      if (!cancelled && isLaunchingRoom && detectionStatus?.mpReady) {
        setIsLaunchingRoom(false)
        try {
          await fsGate.enterImmersive()
        } catch (_) {}
        try {
          await session.startSession()
        } catch (_) {}
      }
    }, 20000)

    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [isLaunchingRoom, detectionStatus?.mpReady, detectionStatus?.tfReady, detectionStatus?.allModelsReady, session, fsGate])

  const startCamera = useCallback(async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: 'user' }, audio: false })
      streamRef.current = stream
      if (videoRef.current) {
        videoRef.current.srcObject = stream
        videoRef.current.onloadedmetadata = () => {
          videoRef.current.play()
          setCameraReady(true)
          if (canvasRef.current) {
            canvasRef.current.width = videoRef.current.videoWidth || 640
            canvasRef.current.height = videoRef.current.videoHeight || 480
          }
        }
      }
    } catch (e) {
      setCameraError(e.message.includes('Permission') ? 'Camera permission denied' : 'Camera unavailable')
    }
  }, [])

  const stopCamera = useCallback(() => {
    streamRef.current?.getTracks().forEach((t) => t.stop())
    streamRef.current = null
    setCameraReady(false)
  }, [])

  useEffect(() => {
    if (session.phase !== SESSION_PHASE.SETUP) startCamera()
    return () => { if (session.phase === SESSION_PHASE.SETUP) stopCamera() }
  }, [session.phase])

  // Ensure video element has active camera stream attached when entering ACTIVE phase
  useEffect(() => {
    if (session.phase === SESSION_PHASE.ACTIVE) {
      if (videoRef.current && streamRef.current && videoRef.current.srcObject !== streamRef.current) {
        videoRef.current.srcObject = streamRef.current
        videoRef.current.play().catch((e) => console.warn('[LiveInterview] Camera stream play catch:', e))
      } else if (!streamRef.current) {
        startCamera()
      }
    }
  }, [session.phase, startCamera])

  useEffect(() => () => stopCamera(), [])

  useEffect(() => {
    if (session.phase === SESSION_PHASE.BRIEFING) {
      setBriefStep('guidelines')
      spokenForQRef.current = -1 // fresh session — allow the first question to be spoken again
    }
  }, [session.phase])

  // Always land back on a clean, non-fullscreen screen whenever the phase
  // becomes REPORT or ABORTED — from finishing normally, an integrity
  // abort, or any other path (defense in depth alongside the End Practice
  // handler below, which resets more directly).
  useEffect(() => {
    if (session.phase === SESSION_PHASE.REPORT || session.phase === SESSION_PHASE.ABORTED) {
      fsGate.exitImmersive()
      stopCamera()
      tts.stop()
    }
  }, [session.phase])

  useEffect(() => {
    if (session.phase !== SESSION_PHASE.ACTIVE) return
    const onHide = () => {
      if (document.hidden) {
        handleCheatingEvent({ event_type: 'tab_switch', severity: 'critical', details: 'Tab switched during active interview' })
        session.abortSession('Tab switched during active interview')
      }
    }
    const onBlur = () => {
      handleCheatingEvent({ event_type: 'window_blur', severity: 'critical', details: 'Window focus lost / switched to another application' })
      session.abortSession('Window focus lost / switched to another application')
    }
    const onPaste = (e) => {
      const txt = e.clipboardData?.getData('text') || ''
      if (txt.length > 15) handleCheatingEvent({ event_type: 'copy_paste', severity: 'high', details: `${txt.length} chars pasted` })
    }
    const onDevToolsKey = (e) => {
      if (e.key === 'F12' || (e.ctrlKey && e.shiftKey && ['I', 'J', 'C', 'i', 'j', 'c'].includes(e.key))) {
        e.preventDefault()
        handleCheatingEvent({ event_type: 'devtools_opened', severity: 'high', details: 'Developer tools / Console shortcut key pressed' })
      }
    }
    document.addEventListener('visibilitychange', onHide)
    window.addEventListener('blur', onBlur)
    document.addEventListener('paste', onPaste)
    window.addEventListener('keydown', onDevToolsKey)
    return () => {
      document.removeEventListener('visibilitychange', onHide)
      window.removeEventListener('blur', onBlur)
      document.removeEventListener('paste', onPaste)
      window.removeEventListener('keydown', onDevToolsKey)
    }
  }, [session.phase, handleCheatingEvent, session.abortSession])


  const handleSubmitAnswer = useCallback(async ({ answerText: text, answerSource = 'spoken' }) => {
    tts.stop()
    stt.stopListening?.()
    const ok = await session.submitAnswer({ answerText: text, answerSource: 'spoken' })
    if (ok) {
      setAnswerText('')
      stt.resetTranscript?.()
    }
    return ok
  }, [session, stt])

  useEffect(() => {
    const handler = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && session.phase === SESSION_PHASE.ACTIVE) {
        e.preventDefault()
        handleSubmitAnswer({ answerText, answerSource: 'spoken' })
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [answerText, session.phase, handleSubmitAnswer])

  // The AI only starts speaking once the question card has visibly finished
  // sliding/animating in — never simultaneously with the transition.
  const spokenFollowUpRef = useRef('')
  const wasSpeakingRef = useRef(false)

  const handleQuestionRevealed = useCallback(() => {
    if (session.phase !== SESSION_PHASE.ACTIVE || !session.currentQ) return
    if (session.activeFollowUp) return
    if (spokenForQRef.current === session.currentQIdx) return
    spokenForQRef.current = session.currentQIdx
    if (tts.supported) {
      tts.speak(session.currentQ.text)
    } else if (stt.supported && !stt.listening) {
      setTimeout(() => stt.startListening?.(), 250)
    }
  }, [session.phase, session.currentQ, session.currentQIdx, session.activeFollowUp, tts, stt])

  // Speak follow-up question immediately when AI asks one
  useEffect(() => {
    if (session.phase !== SESSION_PHASE.ACTIVE || !session.activeFollowUp) {
      spokenFollowUpRef.current = ''
      return
    }
    if (spokenFollowUpRef.current === session.activeFollowUp) return
    spokenFollowUpRef.current = session.activeFollowUp
    if (tts.supported) {
      tts.speak(session.activeFollowUp)
    } else if (stt.supported && !stt.listening) {
      setTimeout(() => stt.startListening?.(), 250)
    }
  }, [session.phase, session.activeFollowUp, tts, stt])

  // Always keep microphone active during YOUR TURN (never while AI is speaking or about to speak)
  useEffect(() => {
    if (session.phase !== SESSION_PHASE.ACTIVE) {
      wasSpeakingRef.current = false
      return
    }
    if (tts.speaking) {
      wasSpeakingRef.current = true
      if (stt.listening) stt.stopListening?.()
      return
    }
    // Wait until the question animation has triggered TTS before starting the mic
    if (tts.supported && !session.activeFollowUp && spokenForQRef.current !== session.currentQIdx) {
      return
    }
    // AI is not speaking -> ensure mic is listening automatically after echo settles
    if (stt.supported && !stt.listening) {
      const delay = wasSpeakingRef.current ? 500 : 800
      wasSpeakingRef.current = false
      const t = setTimeout(() => stt.startListening?.(), delay)
      return () => clearTimeout(t)
    }
  }, [tts.speaking, tts.supported, session.phase, session.activeFollowUp, session.currentQIdx, stt.supported, stt.listening])

  const repeatQuestion = () => {
    const textToSpeak = session.activeFollowUp || session.currentQ?.text
    if (textToSpeak) tts.speak(textToSpeak)
  }

  // Intercept Browser Back button / touchpad back swipe / beforeunload during active interview
  useEffect(() => {
    if (session.phase !== SESSION_PHASE.ACTIVE && session.phase !== SESSION_PHASE.BRIEFING) return

    // Push dummy history entry so back navigation pops back to the current page
    window.history.pushState({ interviewActive: true }, '', window.location.href)

    const handlePopState = () => {
      // Re-push history state to block immediate page pop
      window.history.pushState({ interviewActive: true }, '', window.location.href)
      // Open Exit Practice confirmation popup
      setShowEndConfirm(true)
    }

    const handleBeforeUnload = (e) => {
      e.preventDefault()
      e.returnValue = 'Interview in progress. Are you sure you want to leave?'
      return e.returnValue
    }

    window.addEventListener('popstate', handlePopState)
    window.addEventListener('beforeunload', handleBeforeUnload)

    return () => {
      window.removeEventListener('popstate', handlePopState)
      window.removeEventListener('beforeunload', handleBeforeUnload)
    }
  }, [session.phase])

  // ── End Practice: custom modal → clean, guaranteed return to Setup ──────
  const requestEndPractice = () => setShowEndConfirm(true)
  const confirmEndPractice = async () => {
    setShowEndConfirm(false)
    tts.stop()
    stt.stopListening?.()
    stopCamera()
    await fsGate.exitImmersive()
    session.resetSession()
  }

  const diffCfg = DIFF_CONFIG[session.config?.difficulty] || DIFF_CONFIG.real_interview
  const q = session.currentQ
  const aiSpeaking = tts.speaking
  const activeQuestionText = session.activeFollowUp || q?.text || ''
  const { visibleText: streamedQuestionText, streaming: isStreamingQ } = useChunkedText(
    session.phase === SESSION_PHASE.ACTIVE ? activeQuestionText : '',
    1,
    85
  )

  if (session.phase === SESSION_PHASE.SETUP) {
    return <RoleConfigStep onContinue={session.createSession} loading={session.loading} navState={navState} />
  }

  if (session.phase === SESSION_PHASE.BRIEFING) {
    if (briefStep === 'guidelines') {
      return <GuidelinesStep onBack={session.resetSession} onContinue={() => setBriefStep('systemcheck')} />
    }
    return (
      <SystemCheckStep
        videoRef={videoRef} canvasRef={canvasRef} cameraReady={cameraReady} cameraError={cameraError}
        startCamera={startCamera} detectionStatus={detectionStatus}
        onPrepareAi={() => setLoadModels(true)}
        onBack={() => setBriefStep('guidelines')} onComplete={handleStartFromSystemCheck}
      />
    )
  }

  if (isLaunchingRoom) {
    return (
      <ImmersiveShell active={fsGate.immersive}>
        <div className="fixed inset-0 z-[999999] w-screen h-screen bg-[#F5F7FB] flex flex-col items-center justify-center p-6 text-center select-none">
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            className="max-w-[460px] w-full bg-white rounded-3xl p-8 shadow-2xl border border-blue-100 flex flex-col items-center space-y-6"
          >
            <div className="relative w-16 h-16 rounded-2xl bg-blue-600 flex items-center justify-center text-white shadow-xs">
              <Bot className="w-8 h-8" />
              <div className="absolute inset-0 rounded-2xl border-2 border-blue-400 animate-ping opacity-30" />
            </div>

            <div className="space-y-2">
              <h3 className="text-[20px] font-black text-blue-950">
                Initializing AI Proctoring Engine
              </h3>
              <p className="text-[13px] text-blue-900/55 font-medium leading-relaxed">
                Loading facial tracking &amp; gaze detection models in the background. Entering interview room...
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
                  {detectionStatus?.isWorkerReady ? (
                    <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                  ) : (
                    <Loader2 className="w-4 h-4 text-[#2E9BDA] animate-spin" />
                  )}
                  AI FaceMesh &amp; Gaze Models
                </span>
                <span className={`font-bold text-[11px] px-2 py-0.5 rounded-full border ${
                  detectionStatus?.isWorkerReady
                    ? 'text-emerald-700 bg-emerald-50 border-emerald-200'
                    : 'text-[#1d6fa5] bg-blue-50 border-blue-200 animate-pulse'
                }`}>
                  {detectionStatus?.isWorkerReady ? 'READY' : 'LOADING...'}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2">
                  {detectionStatus?.tfReady ? (
                    <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                  ) : (
                    <Loader2 className="w-4 h-4 text-[#2E9BDA] animate-spin" />
                  )}
                  Device Detection (COCO-SSD)
                </span>
                <span className={`font-bold text-[11px] px-2 py-0.5 rounded-full border ${
                  detectionStatus?.tfReady
                    ? 'text-emerald-700 bg-emerald-50 border-emerald-200'
                    : 'text-[#1d6fa5] bg-blue-50 border-blue-200 animate-pulse'
                }`}>
                  {detectionStatus?.tfReady ? 'READY' : 'INITIALIZING...'}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                  AI Interviewer Vedant
                </span>
                <span className="text-emerald-700 font-bold text-[11px] bg-emerald-50 px-2 py-0.5 rounded-full border border-emerald-200">
                  READY
                </span>
              </div>
            </div>

            <button
              type="button"
              onClick={async () => {
                setIsLaunchingRoom(false)
                try { await fsGate.enterImmersive() } catch (_) {}
                try { await session.startSession() } catch (_) {}
              }}
              className="text-[11.5px] font-semibold text-blue-400 hover:text-blue-600 transition-colors underline underline-offset-2"
            >
              Skip wait and launch immediately →
            </button>
          </motion.div>
        </div>
      </ImmersiveShell>
    )
  }

  if (session.phase === SESSION_PHASE.REPORT) {
    return (
      <div className="min-h-screen bg-[#FAFBFC] px-4 py-6">
        <InterviewReport reportData={session.sessionReport} cheatingData={session.cheatingData} answers={session.answers} onRestart={() => session.resetSession()} />
      </div>
    )
  }

  if (session.phase === SESSION_PHASE.ABORTED) {
    return (
      <div className="min-h-screen bg-[#FAFBFC] flex items-center justify-center p-6">
        <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="max-w-[440px] w-full bg-white rounded-3xl p-8 border border-blue-100 text-center shadow-[0_20px_40px_-20px_rgba(15,23,42,0.15)]">
          <div className="h-14 w-14 mx-auto rounded-2xl bg-rose-50 text-rose-600 flex items-center justify-center mb-4">
            <AlertTriangle className="h-6 w-6" />
          </div>
          <h2 className="text-[20px] font-extrabold text-blue-950">Session Ended Early</h2>
          <p className="text-[13px] text-blue-900/55 font-medium mt-2 leading-relaxed">
            An integrity violation or tab/window switch was detected. The interview session has been ended immediately to preserve exam security.
          </p>
          <button onClick={() => session.resetSession()} className="w-full h-11 rounded-xl bg-blue-950 text-white font-bold text-[13px] mt-6 hover:bg-blue-900 transition-all">
            Back to Setup
          </button>
        </motion.div>
      </div>
    )
  }

  return (
    <ImmersiveShell active={fsGate.immersive}>
      <div className="fixed inset-0 z-[999999] w-screen h-screen bg-[#F5F7FB] flex flex-col overflow-hidden">
        <EndSessionModal open={showEndConfirm} onCancel={() => setShowEndConfirm(false)} onConfirm={confirmEndPractice} />
        <CheatingWarningModal
          event={currentWarning}
          warningCount={session.cheatingData?.warning_count || 0}
          maxWarnings={MAX_WARNINGS}
          onDismiss={handleDismissWarning}
        />

        {/* Top bar */}
        <div className="h-16 bg-white border-b border-blue-100 flex items-center justify-between px-6 shrink-0">
          <div className="flex items-center gap-3">
            <img
              src="/logo_t.webp"
              alt="CareerShala Logo"
              className="h-9 w-auto object-contain cursor-pointer transition-transform hover:scale-105"
              onError={(e) => { e.currentTarget.style.display = 'none'; }}
            />
            <div className="h-5 w-[1px] bg-blue-100 mx-0.5" />
            <div>
              <div className="flex items-center gap-2">
                <p className="text-[14px] font-extrabold text-blue-950 leading-tight">
                  Career<span className="text-[#1d6fa5]">Shala</span> Live Interview
                </p>
              </div>
              <p className="text-[11.5px] text-blue-900/45 font-semibold">{session.config?.job_title || 'Technical Assessment'}</p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2 bg-slate-50 border border-blue-100 rounded-full px-3.5 py-1.5">
              <span className={`h-2 w-2 rounded-full ${aiSpeaking ? 'bg-violet-500' : 'bg-emerald-500'}`} />
              <span className="font-mono text-[12.5px] font-bold text-blue-900/70 tabular-nums">{fmt(session.timeElapsed)}</span>
            </div>

            <button
              onClick={requestEndPractice}
              className="h-9 px-4 rounded-xl bg-white border border-rose-200 text-rose-600 text-[12.5px] font-bold hover:bg-rose-50 transition-all inline-flex items-center gap-1.5"
            >
              <LogOut className="h-3.5 w-3.5" /> Exit Practice
            </button>
          </div>
        </div>

        {/* Body: Large Dual-Video Stage + Right Proctoring Sidebar */}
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
                  onError={(e) => console.warn('[LiveInterview] Avatar video load error:', e)}
                  className="absolute inset-0 w-full h-full object-cover object-[50%_65%] z-0"
                >
                  <source src="/interviewer-avatar.mp4" type="video/mp4" />
                </video>

                {/* Subtle top/bottom vignette for crisp caption legibility */}
                <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-black/55 via-transparent to-black/50 z-10" />

                <div className="absolute top-3 left-3 z-20 flex items-center gap-1.5 bg-black/55 backdrop-blur-sm rounded-full px-2.5 py-1 border border-white/10">
                  <span className="h-1.5 w-1.5 rounded-full bg-rose-500 animate-pulse" />
                  <span className="text-white text-[10px] font-extrabold tracking-wide">AI · LIVE</span>
                </div>

                <div className="absolute top-3 right-3 z-20 flex items-center gap-2">
                  {q && (
                    <span className="rounded-full px-2.5 py-1 text-[10px] font-mono font-bold text-white bg-black/55 backdrop-blur-sm border border-white/10">
                      Q{session.currentQIdx + 1} / {session.totalQ}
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
                    key={session.phase === SESSION_PHASE.EVALUATING ? 'eval-cap' : `cap-${session.currentQIdx}-${session.activeFollowUp ? 'fu' : 'main'}`}
                    initial={{ opacity: 0, y: -10, scale: 0.985 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    exit={{ opacity: 0, y: 8, scale: 0.985 }}
                    transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }}
                    onAnimationComplete={() => {
                      if (session.phase === SESSION_PHASE.ACTIVE) handleQuestionRevealed()
                    }}
                    className="absolute top-12 left-3 right-3 z-20 bg-black/60 backdrop-blur-md rounded-2xl p-3.5 border border-white/15 space-y-1.5 shadow-xl"
                  >
                    <div className="flex items-center gap-2">
                      <span className="text-[10px] font-extrabold uppercase tracking-wider text-sky-300">
                        {(q?.category || 'TECHNICAL').toUpperCase()}
                      </span>
                      {session.activeFollowUp && (
                        <span className="text-[9.5px] font-extrabold px-2 py-0.5 rounded-full bg-violet-500/85 text-white">
                          FOLLOW-UP
                        </span>
                      )}
                    </div>

                    {session.phase === SESSION_PHASE.EVALUATING ? (
                      <div className="flex items-center gap-2 text-[13px] font-semibold text-sky-300 py-1">
                        <Loader2 className="w-4 h-4 animate-spin" />
                        Analyzing your response &amp; preparing next question...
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
                    <p className="text-[10px] text-slate-300 font-medium">AI Interviewer</p>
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
                  warningCount={session.cheatingData.warning_count}
                  maxWarnings={MAX_WARNINGS}
                  cheatingScore={session.cheatingData.score}
                  hideIntegrity={true}
                  videoOnly={true}
                  overlayContent={
                    session.phase === SESSION_PHASE.ACTIVE && q ? (
                      <CandidateVoiceOverlay
                        value={answerText}
                        onSubmit={handleSubmitAnswer}
                        loading={session.phase === SESSION_PHASE.EVALUATING}
                        questionTimer={session.questionTimer}
                        diffCfg={diffCfg}
                        sttHook={stt}
                        isSpeaking={aiSpeaking}
                      />
                    ) : null
                  }
                />
              </div>
            </div>

            {/* Horizontal Question Progress & Record Bar */}
            <HorizontalQuestionBar
              currentQIdx={session.currentQIdx}
              totalQ={session.totalQ}
              isActive={session.phase === SESSION_PHASE.ACTIVE}
              answeredIds={new Set(session.answers.map((a) => a?.question_id))}
            />
          </div>

          <ProctoringRightSidebar
            cheatingData={session.cheatingData}
            maxWarnings={MAX_WARNINGS}
            detectionStatus={detectionStatus}
            videoRef={videoRef}
            canvasRef={canvasRef}
          />
        </div>
      </div>
    
    </ImmersiveShell>
  )
}