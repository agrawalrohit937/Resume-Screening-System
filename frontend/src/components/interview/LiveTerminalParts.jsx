import React from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { LogOut, ShieldCheck, CheckCircle2, Mic } from 'lucide-react'
import DetectionPanel from '../detection/DetectionPanel'

export const MAX_WARNINGS = 3
export const fmt = (s) => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`

export function EndSessionModal({
  open,
  onCancel,
  onConfirm,
  title = 'End this practice session?',
  description = "You'll leave the interview room and return to the setup screen. Progress on the current question won't be saved.",
  stayLabel = 'Stay',
  confirmLabel = 'End Practice',
}) {
  return (
    <AnimatePresence>
      {open && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 z-[3000000000] flex items-center justify-center bg-blue-950/50 backdrop-blur-sm p-4"
          onClick={onCancel}
        >
          <motion.div
            initial={{ opacity: 0, scale: 0.94, y: 12 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.94, y: 12 }}
            transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-sm bg-white rounded-3xl p-6 shadow-2xl border border-blue-100"
          >
            <div className="h-12 w-12 rounded-2xl bg-rose-50 text-rose-600 flex items-center justify-center mb-4">
              <LogOut className="h-5 w-5" />
            </div>
            <h3 className="text-[18px] font-extrabold text-blue-950">{title}</h3>
            <p className="text-[13px] text-blue-900/55 font-medium mt-1.5 leading-relaxed">{description}</p>
            <div className="flex items-center gap-3 mt-6">
              <button
                type="button"
                onClick={onCancel}
                className="flex-1 h-11 rounded-xl border border-blue-200 text-blue-900/70 font-bold text-[13px] hover:bg-blue-50 transition-all cursor-pointer"
              >
                {stayLabel}
              </button>
              <button
                type="button"
                onClick={onConfirm}
                className="flex-1 h-11 rounded-xl bg-rose-600 text-white font-bold text-[13px] hover:bg-rose-700 transition-all shadow-md shadow-rose-600/20 cursor-pointer"
              >
                {confirmLabel}
              </button>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}

export const ProctoringRightSidebar = React.memo(function ProctoringRightSidebar({
  cheatingData,
  maxWarnings = MAX_WARNINGS,
  detectionStatus,
  videoRef,
  canvasRef,
  blindAssessment = false,
}) {
  const warningCount = cheatingData?.warning_count || 0

  return (
    <div className="w-[270px] shrink-0 h-full bg-white border-l border-blue-100 p-3.5 flex flex-col gap-3 overflow-y-auto">
      <div className="p-3 rounded-2xl bg-slate-50/90 border border-blue-100/70 shrink-0">
        <div className="flex items-center justify-between mb-2">
          <span className="text-[10.5px] font-extrabold uppercase tracking-wider text-blue-900/55">Session Warnings</span>
          <span
            className={`text-[12px] font-mono font-black ${
              warningCount === 0 ? 'text-emerald-600' : warningCount === 1 ? 'text-amber-600' : 'text-rose-600'
            }`}
          >
            {warningCount}/{maxWarnings}
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          {Array.from({ length: maxWarnings }).map((_, i) => (
            <span
              key={i}
              className={`h-2 flex-1 rounded-full transition-all duration-300 ${
                i < warningCount ? 'bg-rose-500 shadow-sm shadow-rose-500/40' : 'bg-slate-200'
              }`}
            />
          ))}
        </div>
        <p className="text-[10px] text-blue-900/45 font-semibold mt-1.5 text-center">
          {maxWarnings - warningCount > 0 ? `${maxWarnings - warningCount} warnings remaining before auto-end` : 'Maximum warnings reached'}
        </p>
      </div>

      {blindAssessment ? (
        <div className="p-2.5 rounded-xl bg-slate-50 border border-slate-100 text-[10.5px] text-slate-500 leading-snug shrink-0">
          🔒 <strong>Blind Assessment:</strong> Answers are submitted directly to the employer.
        </div>
      ) : (
        <div className="p-2.5 rounded-xl bg-blue-50/40 border border-blue-100/50 text-[10.5px] text-blue-900/60 flex flex-col gap-1 font-medium">
          <div className="flex items-center gap-1.5 text-blue-900/80 font-bold mb-0.5">
            <ShieldCheck className="h-3.5 w-3.5 text-[#2E9BDA]" /> Exam Security HUD
          </div>
          <div className="flex items-center justify-between">
            <span>Fullscreen:</span>
            <span className="text-emerald-600 font-semibold">Locked</span>
          </div>
          <div className="flex items-center justify-between">
            <span>Camera Feed:</span>
            <span className="text-emerald-600 font-semibold">Monitored</span>
          </div>
          <div className="flex items-center justify-between">
            <span>Speech AI:</span>
            <span className="text-emerald-600 font-semibold">Active</span>
          </div>
        </div>
      )}

      <DetectionPanel
        detectionStatus={detectionStatus}
        videoRef={videoRef}
        canvasRef={canvasRef}
        warningCount={warningCount}
        maxWarnings={maxWarnings}
        cheatingScore={cheatingData?.score || 0}
        hideIntegrity={true}
        hudOnly={true}
      />
    </div>
  )
})

export const HorizontalQuestionBar = React.memo(function HorizontalQuestionBar({
  currentQIdx,
  totalQ,
  isActive = true,
  answeredIds = null,
}) {
  const count = typeof totalQ === 'number' && totalQ > 0 ? totalQ : 1
  const doneCount = answeredIds ? answeredIds.size : currentQIdx
  const fillPct = count > 1 ? Math.min(100, Math.round((currentQIdx / (count - 1)) * 100)) : 100

  return (
    <div className="bg-white rounded-2xl border border-blue-100 px-6 py-3 flex items-center gap-5 shrink-0 shadow-[0_1px_4px_rgba(15,23,42,0.03)]">
      <div className="relative flex-1 flex items-center justify-between">
        <div className="absolute left-4 right-4 top-1/2 -translate-y-1/2 h-[3px] rounded-full bg-slate-200 z-0" />
        <motion.div
          animate={{ width: `calc(${fillPct}% - ${fillPct > 0 ? 16 : 0}px)` }}
          transition={{ duration: 0.55, ease: [0.16, 1, 0.3, 1] }}
          className="absolute left-4 top-1/2 -translate-y-1/2 h-[3px] rounded-full bg-gradient-to-r from-emerald-500 via-emerald-400 to-blue-600 z-0"
        />

        {Array.from({ length: count }).map((_, i) => {
          const isCurrent = isActive && i === currentQIdx
          const isDone = answeredIds ? answeredIds.has(i + 1) : i < currentQIdx
          return (
            <div key={i} className="relative z-10 flex items-center justify-center">
              {isCurrent && (
                <motion.span
                  animate={{ scale: [1, 1.55, 1], opacity: [0.55, 0, 0.55] }}
                  transition={{ duration: 1.8, repeat: Infinity, ease: 'easeInOut' }}
                  className="absolute w-8 h-8 rounded-full bg-blue-500/40"
                />
              )}
              <motion.div
                initial={false}
                animate={{ scale: isCurrent ? 1.12 : isDone ? 1.02 : 1 }}
                transition={{ type: 'spring', stiffness: 360, damping: 24 }}
                className={`w-8 h-8 rounded-full border-2 flex items-center justify-center text-[11.5px] font-mono font-extrabold transition-colors duration-300 ${
                  isDone
                    ? 'bg-emerald-500 border-emerald-500 text-white shadow-sm shadow-emerald-500/30'
                    : isCurrent
                    ? 'bg-blue-600 border-white text-white shadow-md shadow-blue-600/30 ring-2 ring-blue-500/40'
                    : 'bg-white border-slate-200 text-slate-400'
                }`}
              >
                {isDone ? <CheckCircle2 className="h-4 w-4" strokeWidth={2.5} /> : i + 1}
              </motion.div>
            </div>
          )
        })}
      </div>

      <span className="text-[12px] font-mono font-extrabold text-blue-950/75 bg-blue-50 border border-blue-100 px-3 py-1 rounded-full tabular-nums shrink-0">
        {Math.min(count, doneCount)} / {count}
      </span>
    </div>
  )
})

export const CandidateVoiceStrip = React.memo(function CandidateVoiceStrip({
  isRecording,
  statusLabel,
  remaining,
  value,
  interim,
}) {
  const hasSpoken = Boolean((value && value.trim()) || (interim && interim.trim()))
  return (
    <div className="rounded-2xl bg-black/60 backdrop-blur-md border border-white/15 px-3.5 py-3 flex items-center gap-3.5 text-white shadow-lg">
      <div className="relative shrink-0 flex items-center justify-center">
        {isRecording && (
          <motion.span
            animate={{ scale: [1, 1.45, 1], opacity: [0.55, 0, 0.55] }}
            transition={{ duration: 1.6, repeat: Infinity, ease: 'easeInOut' }}
            className="absolute inset-0 rounded-2xl bg-emerald-400/50"
          />
        )}
        <div
          className={`relative w-10 h-10 rounded-2xl flex items-center justify-center transition-all ${
            isRecording ? 'bg-emerald-500 text-white shadow-md shadow-emerald-500/40' : 'bg-white/15 text-white/75'
          }`}
        >
          <Mic className="h-4.5 w-4.5" />
        </div>
      </div>

      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 mb-1">
          {isRecording && (
            <div className="flex items-end gap-[2.5px] h-3.5">
              {[7, 14, 10, 16, 8, 15, 11, 13, 7].map((h, i) => (
                <motion.span
                  key={i}
                  animate={{ height: [`${h * 0.3}px`, `${h}px`, `${h * 0.3}px`] }}
                  transition={{ repeat: Infinity, duration: 0.5 + (i % 4) * 0.12, ease: 'easeInOut' }}
                  className="w-[2.5px] rounded-full bg-emerald-400"
                />
              ))}
            </div>
          )}
          <span className={`text-[11px] font-bold ${isRecording ? 'text-emerald-300' : 'text-slate-300'}`}>
            {statusLabel}
          </span>
          <span className="ml-auto font-mono text-[11px] font-bold text-white/80 bg-white/10 px-2 py-0.5 rounded-full tabular-nums">
            {fmt(remaining)}
          </span>
        </div>

        <p className="text-[12.5px] text-white/95 font-medium leading-snug line-clamp-2 italic">
          {hasSpoken ? (
            <>
              &ldquo;{value ? <span>{value} </span> : null}
              {interim ? <span className="text-sky-300 underline decoration-sky-400/60">{interim}</span> : null}&rdquo;
            </>
          ) : isRecording ? (
            'Speak your answer naturally...'
          ) : (
            'Mic will activate when it is your turn'
          )}
        </p>
      </div>
    </div>
  )
})
