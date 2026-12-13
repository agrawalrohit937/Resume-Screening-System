import { Clock, AlertCircle, CheckCircle2, Sparkles, XCircle } from 'lucide-react'
import { resolveAvatarUrl } from '../../utils/avatarUtils'

export const getApplicantGithubUser = (applicant) => {
  if (!applicant) return ''
  const direct = applicant.github_username || applicant.candidate?.github_username
  if (direct && typeof direct === 'string') {
    return direct.trim().replace(/^@/, '')
  }
  const rawUrl = applicant.candidate?.github || applicant.candidate?.github_url || applicant.github_url
  if (rawUrl && typeof rawUrl === 'string') {
    const trimmed = rawUrl.trim().replace(/^@/, '')
    const match = trimmed.match(/(?:https?:\/\/)?(?:www\.)?github\.com\/([a-zA-Z0-9_\-]+)/i)
    if (match && match[1]) return match[1]
    if (!trimmed.includes('/') && !trimmed.includes(' ')) return trimmed
  }
  return ''
}

export const getApplicantAvatar = (applicant) => {
  if (!applicant) return null
  const direct =
    resolveAvatarUrl(applicant.candidate, 140) ||
    resolveAvatarUrl(applicant.user, 140) ||
    resolveAvatarUrl(applicant, 140)
  if (direct) return direct

  const ghUser = getApplicantGithubUser(applicant)
  if (ghUser) {
    return `https://github.com/${ghUser}.png?size=140`
  }

  return null
}

export const SORT_OPTIONS = [
  { value: 'match_score', label: 'Highest Match %' },
  { value: 'newest', label: 'Newest Submission' },
  { value: 'experience', label: 'Experience (Years)' },
]

export const ACTIVE_STAGES = [
  {
    id: 'Applied',
    title: 'Applied',
    dotColor: 'bg-blue-500',
    headerBg: 'bg-blue-50/70 text-blue-900 border-blue-200/80',
    badgeClass: 'bg-blue-100 text-blue-800',
    icon: Clock,
  },
  {
    id: 'Under Review',
    title: 'Under Review',
    dotColor: 'bg-amber-500',
    headerBg: 'bg-amber-50/70 text-amber-900 border-amber-200/80',
    badgeClass: 'bg-amber-100 text-amber-800',
    icon: AlertCircle,
  },
  {
    id: 'Shortlisted',
    title: 'Shortlisted',
    dotColor: 'bg-emerald-500',
    headerBg: 'bg-emerald-50/70 text-emerald-900 border-emerald-200/80',
    badgeClass: 'bg-emerald-100 text-emerald-800',
    icon: CheckCircle2,
  },
  {
    id: 'Interview',
    title: 'Interview',
    dotColor: 'bg-purple-500',
    headerBg: 'bg-purple-50/70 text-purple-900 border-purple-200/80',
    badgeClass: 'bg-purple-100 text-purple-800',
    icon: Sparkles,
  },
]

export const TERMINAL_STAGES = [
  {
    id: 'Hired',
    title: 'Hired',
    dotColor: 'bg-emerald-600',
    headerBg: 'bg-emerald-50/80 text-emerald-900 border-emerald-300/80',
    badgeClass: 'bg-emerald-100 text-emerald-800',
    icon: CheckCircle2,
  },
  {
    id: 'Rejected',
    title: 'Rejected',
    dotColor: 'bg-rose-500',
    headerBg: 'bg-rose-50/70 text-rose-900 border-rose-200/80',
    badgeClass: 'bg-rose-100 text-rose-800',
    icon: XCircle,
  },
]

export const KANBAN_STAGES = [...ACTIVE_STAGES, ...TERMINAL_STAGES]

export const getScoreBadge = (score) => {
  if (score == null) return { bg: 'bg-slate-100 text-slate-700 border-slate-200', text: 'N/A' }
  const s = Math.round(score)
  if (s >= 80) return { bg: 'bg-emerald-50 text-emerald-700 border-emerald-200', text: `${s}%` }
  if (s >= 60) return { bg: 'bg-indigo-50 text-indigo-700 border-indigo-200', text: `${s}%` }
  if (s >= 40) return { bg: 'bg-amber-50 text-amber-700 border-amber-200', text: `${s}%` }
  return { bg: 'bg-rose-50 text-rose-700 border-rose-200', text: `${s}%` }
}
