import { motion } from 'framer-motion'

const scoreColor = (pct) => (pct >= 80 ? '#10B981' : pct >= 60 ? '#2E9BDA' : pct >= 40 ? '#F59E0B' : '#F43F5E')

// ── Skill Breakdown — horizontal bars ────────────────────────────────────
// Built from summary.skill_radar (same field, same 5 sub-scores) but shown
// as labeled bars: instantly scannable "which skill is weak" instead of a
// blob shape you have to interpret.
export function SkillBreakdownBars({ skillRadar }) {
  if (!skillRadar) return null
  const rows = [
    ['Technical Knowledge', skillRadar.technical_knowledge],
    ['Communication', skillRadar.communication],
    ['Problem Solving', skillRadar.problem_solving],
    ['Confidence', skillRadar.confidence],
    ['Interview Readiness', skillRadar.interview_readiness],
  ].filter(([, v]) => v !== undefined && v !== null)

  if (rows.length === 0) return null

  return (
    <div className="space-y-4">
      {rows.map(([label, val], i) => {
        const v = Math.round(val || 0)
        const c = scoreColor(v)
        return (
          <div key={label}>
            <div className="flex items-center justify-between mb-1.5">
              <span className="text-[13px] font-bold text-blue-950">{label}</span>
              <span className="text-[13px] font-mono font-extrabold tabular-nums" style={{ color: c }}>{v}</span>
            </div>
            <div className="h-2.5 rounded-full bg-blue-50 overflow-hidden">
              <motion.div
                initial={{ width: 0 }} animate={{ width: `${v}%` }}
                transition={{ duration: 0.8, delay: i * 0.08, ease: [0.16, 1, 0.3, 1] }}
                className="h-full rounded-full" style={{ background: c }}
              />
            </div>
          </div>
        )
      })}
    </div>
  )
}

// ── NEW: Per-question score strip — replaces the disconnected bar chart ───
// Reads left-to-right like a timeline of "how the interview went" instead
// of an abstract chart with no narrative.
export function QuestionScoreStrip({ answers = [] }) {
  if (answers.length === 0) return null
  return (
    <div className="flex items-end gap-2 h-28">
      {answers.map((a, i) => {
        const v = Math.round(a.evaluation?.overall_score || 0)
        const c = scoreColor(v)
        return (
          <div key={i} className="flex-1 flex flex-col items-center gap-1.5 group">
            <span className="text-[11px] font-mono font-bold tabular-nums" style={{ color: c }}>{v}</span>
            <div className="w-full rounded-t-lg bg-blue-50 relative overflow-hidden" style={{ height: 64 }}>
              <motion.div
                initial={{ height: 0 }} animate={{ height: `${Math.max(4, v)}%` }}
                transition={{ duration: 0.6, delay: i * 0.05, ease: [0.16, 1, 0.3, 1] }}
                className="absolute bottom-0 left-0 right-0 rounded-t-lg" style={{ background: c }}
              />
            </div>
            <span className="text-[10px] font-bold text-blue-900/35">Q{i + 1}</span>
          </div>
        )
      })}
    </div>
  )
}