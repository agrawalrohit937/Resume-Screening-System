const VIEW_CONTEXT_KEY = 'careershala_view_context'
const LEGACY_VIEW_CONTEXT_KEY = 'careerpilot_view_context'

export function getNormalizedRoles(user) {
  const userRolesArray = Array.isArray(user?.roles)
    ? user.roles.map((r) => String(r).toLowerCase().trim()).filter(Boolean)
    : []
  const userRoles = [
    ...userRolesArray,
    user?.role ? String(user.role).toLowerCase().trim() : null,
  ].filter(Boolean)

  const isAdmin = userRoles.includes('platform_admin') || userRoles.includes('admin')
  const isExecutive = userRoles.includes('executive') || userRoles.includes('exec')
  const isRecruiter = userRoles.includes('recruiter')
  const isInterviewer = userRoles.includes('interviewer')
  const hasEmployerRole = isAdmin || isExecutive || isRecruiter || isInterviewer
  const hasCandidateRole =
    userRolesArray.includes('candidate') ||
    (!user?.roles && String(user?.role || '').toLowerCase().trim() === 'candidate')

  return {
    userRolesArray,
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
