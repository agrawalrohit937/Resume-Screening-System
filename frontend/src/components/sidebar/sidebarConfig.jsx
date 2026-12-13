import {
  LayoutDashboard,
  ScanSearch,
  Video,
  MessagesSquare,
  Trophy,
  UserSearch,
  LogOut,
  Check,
  Shield,
  UserCircle,
  Briefcase,
  Crown as LucideCrown,
  Settings,
  Building2,
  CreditCard,
  HelpCircle,
} from 'lucide-react'

const ICON_PROPS = { size: 18, strokeWidth: 1.8 }

export const Icons = {
  dashboard: <LayoutDashboard {...ICON_PROPS} />,
  ats: <ScanSearch {...ICON_PROPS} />,
  liveInterview: <Video {...ICON_PROPS} />,
  interview: <MessagesSquare {...ICON_PROPS} />,
  gamification: <Trophy {...ICON_PROPS} />,
  recruiter: <UserSearch {...ICON_PROPS} />,
  admin: <Shield {...ICON_PROPS} />,
  settings: <Settings {...ICON_PROPS} />,
  briefcase: <Briefcase {...ICON_PROPS} />,
  building: <Building2 {...ICON_PROPS} />,
  profile: <UserCircle {...ICON_PROPS} />,
  billing: <CreditCard {...ICON_PROPS} />,
  support: <HelpCircle {...ICON_PROPS} />,
  check: <Check className="w-3 h-3" strokeWidth={3} />,
  logout: <LogOut className="w-4 h-4" strokeWidth={2.2} />,
}

export const CANDIDATE_NAV_SECTIONS = [
  {
    title: 'Overview',
    items: [{ to: '/dashboard', label: 'Dashboard', icon: Icons.dashboard }],
  },
  {
    title: 'Job Search',
    items: [
      { to: '/jobs', label: 'Explore Jobs', badge: 'NEW', icon: Icons.recruiter },
      { to: '/applications', label: 'My Applications', icon: Icons.ats },
      { to: '/apply-assistant', label: 'AI Apply Assistant', icon: Icons.ats },
    ],
  },
  {
    title: 'Resume & Career',
    items: [
      { to: '/results', label: 'ATS Matcher', icon: Icons.ats },
      { to: '/portfolio-builder', label: 'Portfolio Generator', icon: Icons.ats },
    ],
  },
  {
    title: 'Interview Prep',
    items: [
      { to: '/interview', label: 'Mock Interview', icon: Icons.interview },
      { to: '/live-interview', label: 'Live AI Interview', badge: 'AI', icon: Icons.liveInterview },
    ],
  },
  {
    title: 'Rewards',
    items: [{ to: '/gamification', label: 'Badges & Points', badgeIcon: '🏆', icon: Icons.gamification }],
  },
  {
    title: 'Account',
    items: [
      { to: '/profile', label: 'Profile', icon: Icons.profile },
      { to: '/settings', label: 'Settings', icon: Icons.settings },
      { to: '/billing', label: 'Billing', icon: Icons.billing },
      { to: '/support', label: 'Support', icon: Icons.support },
    ],
  },
]

export const ADMIN_NAV_SECTIONS = [
  {
    title: 'Admin Management',
    items: [
      { to: '/admin', label: 'Admin Dashboard', icon: Icons.admin },
      { to: '/recruiter', label: 'Manage Job Postings', icon: Icons.recruiter },
      { to: '/jobs', label: 'Explore Feed', icon: Icons.dashboard },
    ],
  },
  {
    title: 'Account & Settings',
    items: [
      { to: '/profile', label: 'Profile', icon: Icons.profile },
      { to: '/settings', label: 'Settings', icon: Icons.settings },
      { to: '/support', label: 'Support', icon: Icons.support },
    ],
  },
]

export const EXEC_PRIMARY_SECTIONS = [
  {
    title: 'Company Overview',
    items: [
      { to: '/recruiter/dashboard', label: 'Dashboard', icon: Icons.dashboard },
      { to: '/recruiter/jobs', label: 'Job Openings', badge: 'Active', icon: Icons.briefcase },
    ],
  },
  {
    title: 'Organization',
    items: [
      { to: '/settings/team', label: 'Team Management', badge: 'Invite', icon: Icons.recruiter },
      { to: '/recruiter/company', label: 'Company Profile', icon: Icons.building },
    ],
  },
]

export const RECRUITER_PRIMARY_SECTIONS = [
  {
    title: 'Pipeline & Jobs',
    items: [
      { to: '/recruiter/dashboard', label: 'Dashboard', icon: Icons.dashboard },
      { to: '/recruiter/jobs', label: 'Jobs & Pipelines', badge: 'Active', icon: Icons.briefcase },
    ],
  },
  {
    title: 'Organization',
    items: [{ to: '/recruiter/company', label: 'Company Profile', icon: Icons.building }],
  },
]

export const INTERVIEWER_PRIMARY_SECTIONS = [
  {
    title: 'Interviews & Evaluations',
    items: [
      { to: '/interviewer/dashboard', label: 'AI Assessments & Proctoring', icon: Icons.interview },
      { to: '/live-interview', label: 'Live Session Mock', icon: Icons.liveInterview },
    ],
  },
  {
    title: 'Organization',
    items: [{ to: '/recruiter/company', label: 'Company Profile', icon: Icons.building }],
  },
]

export const EMPLOYER_ACCOUNT_SECTION = {
  title: 'Management & Support',
  items: [
    { to: '/profile', label: 'Profile', icon: Icons.profile },
    { to: '/recruiter/settings', label: 'Hiring Settings', icon: Icons.settings },
    { to: '/billing', label: 'Billing & Plan', icon: Icons.billing },
    { to: '/support', label: 'Support Tickets', icon: Icons.support },
  ],
}

export const VIEW_MODES = [
  { key: 'admin', label: 'Admin', icon: Shield, color: '#6366F1', defaultPath: '/admin' },
  { key: 'candidate', label: 'Candidate', icon: UserCircle, color: '#2E9BDA', defaultPath: '/dashboard' },
  { key: 'exec', label: 'Executive', icon: LucideCrown, color: '#10B981', defaultPath: '/recruiter/dashboard' },
  { key: 'recruiter', label: 'HR Recruiter', icon: UserSearch, color: '#059669', defaultPath: '/recruiter/dashboard' },
  { key: 'interviewer', label: 'Tech Interviewer', icon: Check, color: '#3B82F6', defaultPath: '/interviewer/dashboard' },
]

export const ROUTE_PREFETCH = {
  '/dashboard': () => import('../../pages/Dashboard'),
  '/jobs': () => import('../../pages/JobFeed'),
  '/recruiter': () => import('../../pages/recruiter/RecruiterDashboard'),
  '/recruiter/dashboard': () => import('../../pages/recruiter/RecruiterDashboard'),
  '/recruiter/jobs': () => import('../../pages/recruiter/ManageJobs'),
  '/recruiter/company': () => import('../../pages/recruiter/ManageCompany'),
  '/recruiter/settings': () => import('../../pages/recruiter/RecruiterSettings'),
  '/applications': () => import('../../pages/ApplicationTracker'),
  '/profile': () => import('../../pages/Profile'),
  '/settings': () => import('../../pages/Settings'),
  '/portfolio-builder': () => import('../../pages/PortfolioBuilder'),
  '/results': () => import('../../pages/Results'),
  '/interview': () => import('../../pages/Interview'),
  '/live-interview': () => import('../../pages/LiveInterview'),
  '/gamification': () => import('../../pages/CareerQuest'),
  '/billing': () => import('../../pages/Billing'),
  '/premium': () => import('../../pages/Premium'),
  '/apply-assistant': () => import('../../pages/ApplyAssistant'),
  '/support': () => import('../../pages/SupportTickets'),
  '/admin': () => import('../../pages/AdminDashboard'),
}

export const prefetchRoute = (path) => {
  if (ROUTE_PREFETCH[path]) {
    ROUTE_PREFETCH[path]().catch(() => {})
  }
}
