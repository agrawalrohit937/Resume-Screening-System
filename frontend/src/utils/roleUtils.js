const VIEW_CONTEXT_KEY = 'careershala_view_context'
const LEGACY_VIEW_CONTEXT_KEY = 'careerpilot_view_context'

export function getNormalizedRoles(user) {
  const rawRole = String(user?.role || '').toLowerCase().trim()
  const isAdmin = rawRole === 'platform_admin' || rawRole === 'admin'
  const isExecutive = rawRole === 'executive' || rawRole === 'exec'
  const isRecruiter = rawRole === 'recruiter'
  const isInterviewer = rawRole === 'interviewer'
  const hasEmployerRole = isAdmin || isExecutive || isRecruiter || isInterviewer
  // Recruiters and Interviewers always have switchable Candidate access by default
  const hasCandidateRole = rawRole === 'candidate' || isRecruiter || isInterviewer

  const userRoles = hasCandidateRole && !rawRole.includes('candidate')
    ? [rawRole, 'candidate']
    : [rawRole || 'candidate']

  return {
    userRolesArray: userRoles,
    userRoles,
    isAdmin,
    isExecutive,
    isRecruiter,
    isInterviewer,
    hasEmployerRole,
    hasCandidateRole,
  }
}

export function getSavedViewContext() {
  if (typeof window === 'undefined') return null
  try {
    return localStorage.getItem(VIEW_CONTEXT_KEY) || localStorage.getItem(LEGACY_VIEW_CONTEXT_KEY)
  } catch {
    return null
  }
}

export function setSavedViewContext(ctx) {
  if (typeof window === 'undefined') return
  try {
    localStorage.setItem(VIEW_CONTEXT_KEY, ctx)
  } catch {}
}

export function isEmployerViewActive(user) {
  const { isAdmin, hasEmployerRole, hasCandidateRole } = getNormalizedRoles(user)
  if (isAdmin) return true
  const saved = getSavedViewContext()
  if (saved === 'candidate' && hasCandidateRole) return false
  return saved === 'employer' || (!saved && hasEmployerRole) || (hasEmployerRole && !hasCandidateRole)
}
