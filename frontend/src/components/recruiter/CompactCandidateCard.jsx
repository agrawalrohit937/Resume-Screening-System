import { Briefcase, AlertCircle, Sparkles, ChevronRight, Trash2 } from 'lucide-react'
import CandidateHoverCard from './CandidateHoverCard'
import { getInitials } from '../../utils/avatarUtils'
import { getApplicantAvatar, getScoreBadge } from './applicantPipelineConfig'

export default function CompactCandidateCard({
  app,
  isTerminal = false,
  isDragging = false,
  isUpdating = false,
  onDragStart,
  onDragEnd,
  onOpenDrawer,
  onAdvanceStage,
  onReject,
  canAdvance = false,
}) {
  const displayScore = app.recruiter_score != null ? app.recruiter_score : (app.match_score || 0)
  const scoreTheme = getScoreBadge(displayScore)
  const expYears = app.candidate?.experience_years
  const skills = (app.candidate?.skills || []).slice(0, 3)
  const remainingSkills = (app.candidate?.skills || []).length - 3
  const avatarUrl = getApplicantAvatar(app)

  return (
    <div
      draggable
      onDragStart={(e) => onDragStart && onDragStart(e, app.id)}
      onDragEnd={onDragEnd}
      className={`bg-white rounded-xl border border-slate-200/90 p-3 shadow-2xs hover:shadow-sm hover:border-indigo-200 transition-all cursor-grab active:cursor-grabbing relative group select-none ${
        isDragging ? 'opacity-40 border-dashed border-indigo-400 scale-95' : ''
      } ${isUpdating ? 'opacity-50 pointer-events-none' : ''}`}
    >
      <div className="flex items-start gap-3">
        <CandidateHoverCard candidate={app.candidate} app={app} className="shrink-0">
          <div
            className="w-12 h-12 min-w-[48px] min-h-[48px] max-w-[48px] max-h-[48px] rounded-full overflow-hidden shrink-0 border border-slate-200/90 shadow-2xs bg-gradient-to-tr from-indigo-600 via-indigo-500 to-violet-600 text-white flex items-center justify-center font-bold text-sm cursor-pointer"
            style={{ width: '48px', height: '48px', minWidth: '48px', minHeight: '48px', maxWidth: '48px', maxHeight: '48px' }}
          >
            {avatarUrl ? (
              <img
                src={avatarUrl}
                alt={app.candidate_name || 'Candidate'}
                className="w-12 h-12 min-w-[48px] min-h-[48px] max-w-[48px] max-h-[48px] rounded-full object-cover shrink-0 block"
                style={{ width: '48px', height: '48px', minWidth: '48px', minHeight: '48px', maxWidth: '48px', maxHeight: '48px', objectFit: 'cover' }}
                onError={(e) => {
                  e.currentTarget.style.display = 'none'
                }}
              />
            ) : null}
            <span className={avatarUrl ? 'hidden' : 'block'}>
              {getInitials(app.candidate_name || 'Candidate')}
            </span>
          </div>
        </CandidateHoverCard>

        <div className="flex-1 min-w-0">
          <div className="flex items-center justify-between gap-1.5">
            <CandidateHoverCard candidate={app.candidate} app={app} className="min-w-0 flex-1">
              <h4 className="text-xs sm:text-[13px] font-bold text-slate-900 truncate hover:text-indigo-600 transition-colors leading-tight cursor-pointer">
                {app.candidate_name || 'Candidate'}
              </h4>
            </CandidateHoverCard>

            <div className={`px-1.5 py-0.5 rounded-md border text-[11px] font-black shadow-2xs shrink-0 ${scoreTheme.bg}`}>
              {scoreTheme.text}
            </div>
          </div>

          <div className="flex items-center gap-1.5 mt-1 text-[11px] text-slate-500 font-medium">
            {expYears != null && (
              <span className="inline-flex items-center gap-1 shrink-0">
                <Briefcase size={11} className="text-slate-400 shrink-0" />
                <span>{expYears === 0 ? 'Fresher' : `${expYears}y exp`}</span>
              </span>
            )}

            {app.knockout_status && app.knockout_status.passed === false && (
              <span
                className="inline-flex items-center gap-0.5 text-[9px] font-bold text-rose-700 bg-rose-50 border border-rose-200/70 px-1 py-0.2 rounded shrink-0 ml-auto"
                title={(app.knockout_status.reasons || []).join(' • ')}
              >
                <AlertCircle size={10} className="text-rose-500 shrink-0" />
                Knockout
              </span>
            )}
          </div>

          <div className="flex items-center gap-1 flex-wrap mt-1.5">
            {skills.map((sk, idx) => (
              <span
                key={idx}
                className="px-1.5 py-0.5 rounded bg-slate-100/90 text-slate-600 text-[10px] font-medium border border-slate-200/50 truncate max-w-[80px]"
              >
                {sk}
              </span>
            ))}
            {remainingSkills > 0 && (
              <span className="text-[9.5px] font-medium text-slate-400 self-center">
                +{remainingSkills}
              </span>
            )}
          </div>

          {app.live_interview_completed && (
            <div className="mt-2 flex items-center justify-between text-[10.5px] px-2 py-1 rounded-lg bg-indigo-50/80 border border-indigo-100">
              <span className="font-bold text-indigo-950 flex items-center gap-1">
                <Sparkles size={11} className="text-indigo-600" />
                Live AI: {app.live_interview_score ?? app.live_interview_scorecard?.overall_score ?? '-'}/10
              </span>
              {app.live_interview_scorecard?.warning_count > 0 ? (
                <span className="font-bold text-rose-700 bg-rose-50 px-1.5 py-0.2 rounded border border-rose-200 text-[10px]">
                  ⚠️ {app.live_interview_scorecard.warning_count} Flags
                </span>
              ) : (
                <span className="font-bold text-emerald-700 bg-emerald-50 px-1.5 py-0.2 rounded border border-emerald-200 text-[10px]">
                  ✓ 0 Flags
                </span>
              )}
            </div>
          )}
        </div>
      </div>

      <div className="mt-2.5 pt-2 border-t border-slate-100 flex items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => onOpenDrawer(app)}
          className="text-[11px] font-medium text-slate-500 hover:text-indigo-600 transition-colors inline-flex items-center gap-1 cursor-pointer shrink-0"
        >
          <span>View Profile</span>
          <ChevronRight size={11} className="text-slate-400 group-hover:text-indigo-500 transition-colors" />
        </button>

        {!isTerminal ? (
          <div className="flex items-center gap-1 shrink-0">
            {canAdvance && (
              <button
                type="button"
                title="Advance to next stage"
                onClick={(e) => {
                  e.stopPropagation()
                  onAdvanceStage && onAdvanceStage(app)
                }}
                className="p-1.5 sm:p-1 rounded-lg text-emerald-600 hover:bg-emerald-50 active:bg-emerald-100 border border-slate-200 sm:border-transparent sm:hover:border-emerald-200 transition-all opacity-100 sm:opacity-0 sm:group-hover:opacity-100 cursor-pointer"
              >
                <ChevronRight size={13} />
              </button>
            )}
            <button
              type="button"
              title="Reject candidate"
              onClick={(e) => {
                e.stopPropagation()
                onReject && onReject(app.id)
              }}
              className="p-1.5 sm:p-1 rounded-lg text-rose-500 hover:bg-rose-50 active:bg-rose-100 border border-slate-200 sm:border-transparent sm:hover:border-rose-200 transition-all opacity-100 sm:opacity-0 sm:group-hover:opacity-100 cursor-pointer"
            >
              <Trash2 size={13} />
            </button>
          </div>
        ) : (
          <span
            className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-md border shrink-0 ${
              (app.stage || '').toLowerCase() === 'hired'
                ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                : 'bg-rose-50 text-rose-700 border-rose-200'
            }`}
          >
            {app.stage || (app.status === 'hired' ? 'Hired' : 'Rejected')}
          </span>
        )}
      </div>
    </div>
  )
}
