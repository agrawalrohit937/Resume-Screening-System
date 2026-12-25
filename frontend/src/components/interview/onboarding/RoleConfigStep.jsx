import { useState, useEffect, useRef } from 'react'
import { motion } from 'framer-motion'
import {
  Briefcase, Sliders, Sparkles, ArrowRight, Target,
  Crosshair, Rocket, Search, Bot, Clock, List, Check, Loader2,
  FileText, Upload, X, AlertCircle, Lock
} from 'lucide-react'
import toast from 'react-hot-toast'
import api from '../../../services/api'
import { useAuth } from '../../../context/AuthContext'
import FlowStepper from './FlowStepper'

const DIFFICULTIES = [
  { id: 'easy', label: 'Warm-up', sub: 'Great for building confidence · 4 Qs.', numQuestions: 4, time: 2, icon: Target, color: 'text-emerald-500', bg: 'bg-emerald-50', border: 'border-emerald-200', premiumOnly: false },
  { id: 'medium', label: 'Real Interview', sub: 'Realistic experience for preparation · 8 Qs.', numQuestions: 8, time: 3, icon: Crosshair, color: 'text-[#2E9BDA]', bg: 'bg-[#2E9BDA]/10', border: 'border-[#2E9BDA]', recommended: true, premiumOnly: true },
  { id: 'hard', label: 'Challenge', sub: 'High pressure, advanced questions · 8 Qs.', numQuestions: 8, time: 4, icon: Rocket, color: 'text-rose-500', bg: 'bg-rose-50', border: 'border-rose-200', premiumOnly: true },
]

const POPULAR_ROLES = ['Python Backend', 'AI Engineer', 'ML Engineer', 'Data Scientist', 'Frontend', 'Full Stack']

const CHECKLIST = [
  'Resume, JD, Scenario & DSA rounds',
  'Dynamic AI follow-up probing',
  'Full scorecard at interview end',
]

const fadeUp = {
  hidden: { opacity: 0, y: 10 },
  show: (i = 0) => ({ opacity: 1, y: 0, transition: { delay: i * 0.04, duration: 0.3, ease: [0.16, 1, 0.3, 1] } }),
}

export default function RoleConfigStep({ onContinue, loading, navState }) {
  const { user } = useAuth()
  const userPlan = String(user?.plan || 'free').trim().toLowerCase()
  const isPremium = Boolean(
    user?.role === 'admin' ||
    user?.role === 'platform_admin' ||
    (userPlan === 'premium' && user?.subscription_active)
  )

  const [form, setForm] = useState({
    job_title: navState?.job_title || '',
    difficulty: isPremium ? 'medium' : 'easy',
    interview_type: 'mixed',
    num_questions: isPremium ? 8 : 4,
    job_description: navState?.job_description || '',
  })
  const [focused, setFocused] = useState(false)
  const [jdUploading, setJdUploading] = useState(false)
  const [jdFileName, setJdFileName] = useState('')
  const [jdError, setJdError] = useState('')
  const [isDragging, setIsDragging] = useState(false)
  const [jdTab, setJdTab] = useState('pdf') // 'pdf' | 'paste'
  const jdFileRef = useRef(null)

  const processJdFile = async (file) => {
    if (!file) return
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      const msg = 'Only PDF files are supported. Please upload a 1-page JD PDF or paste required skills below.'
      setJdError(msg)
      toast.error(msg)
      return
    }
    setJdError('')
    setJdUploading(true)
    try {
      const formData = new FormData()
      formData.append('file', file)
      const { data } = await api.post('/live-interview/extract-jd', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      setForm((f) => ({ ...f, job_description: data.jd_text || '' }))
      setJdFileName(file.name)
      toast.success('1-page JD PDF extracted!')
    } catch (err) {
      const msg = err.response?.data?.detail || 'Could not read PDF. Please paste the JD or required skills below.'
      setJdError(msg)
      setJdFileName('')
      toast.error(msg)
    } finally {
      setJdUploading(false)
      if (jdFileRef.current) jdFileRef.current.value = ''
    }
  }

  const handleJdPdfUpload = (e) => {
    processJdFile(e.target.files?.[0])
  }

  const handleJdDrop = (e) => {
    e.preventDefault()
    e.stopPropagation()
    setIsDragging(false)
    const file = e.dataTransfer?.files?.[0]
    if (file) processJdFile(file)
  }

  useEffect(() => {
    if (navState?.job_title) setForm((f) => ({ ...f, job_title: navState.job_title }))
  }, [navState])

  const selectedDiff = DIFFICULTIES.find((d) => d.id === form.difficulty)
  const etaMin = Math.round(form.num_questions * (selectedDiff?.time || 3))
  const isFormValid = form.job_title.trim().length > 1

  return (
    <div className="w-full relative overflow-hidden text-blue-950 antialiased flex flex-col py-2">
      {/* Soft, centered ambient lighting behind cards — no harsh color boundary against sidebar or navbar */}
      <div className="pointer-events-none absolute top-1/4 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[850px] h-[550px] bg-gradient-to-br from-sky-100/40 via-blue-50/25 to-transparent rounded-full blur-3xl" />

      {/* Cards expanded horizontally (full width) to fill side spaces */}
      <div className="relative w-full h-full flex flex-col flex-1 px-1 sm:px-2">
        
        <div className="flex justify-end mb-3">
          <div className="w-full sm:w-[60%] lg:w-[45%]">
            <FlowStepper current={1} />
          </div>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-stretch flex-1 min-h-0">
          
          {/* ── LEFT PANEL ── */}
          <motion.div initial="hidden" animate="show" custom={1} variants={fadeUp} className="lg:col-span-4 flex flex-col h-full">
            <div className="bg-white border border-blue-100 rounded-[28px] p-6 shadow-[0_2px_10px_rgba(15,23,42,0.03)] flex flex-col h-full justify-between">
              
              <div className="text-center pb-4 border-b border-blue-50">
                <div className="inline-flex items-center gap-1.5 rounded-full bg-[#2E9BDA]/10 px-3 py-1 text-[11px] font-extrabold uppercase tracking-wide text-[#1d6fa5] mb-4">
                  <Sparkles className="h-3.5 w-3.5" /> Step 1 of 3
                </div>
                <h1 className="text-[30px] font-black tracking-tight text-blue-950 leading-tight mb-2">
                  AI Interview <br /><span className="text-[#2E9BDA]">Studio</span>
                </h1>
                <p className="text-[14px] text-blue-900/50 font-medium">Real interviews. Real feedback. Real results.</p>

                <div className="mt-8 relative flex justify-center items-center h-28">
                  <motion.div 
                    animate={{ scale: [1, 1.2, 1], opacity: [0.4, 0.7, 0.4] }} 
                    transition={{ duration: 3, repeat: Infinity, ease: "easeInOut" }} 
                    className="absolute w-24 h-24 bg-gradient-to-tr from-[#2E9BDA]/30 to-blue-300/30 rounded-full blur-xl" 
                  />
                  <motion.div 
                    animate={{ y: [0, -8, 0] }} 
                    transition={{ duration: 4, repeat: Infinity, ease: "easeInOut" }}
                    className="relative z-10 w-16 h-16 bg-gradient-to-b from-white to-blue-50 rounded-2xl border-4 border-white shadow-[0_10px_25px_rgba(46,155,218,0.2)] flex items-center justify-center"
                  >
                    <Bot className="h-8 w-8 text-[#1d6fa5]" />
                  </motion.div>
                  <div className="absolute bottom-2 w-28 h-6 border-[2px] border-[#2E9BDA]/15 rounded-[100%] shadow-[0_5px_15px_rgba(46,155,218,0.08)]" />
                  <div className="absolute bottom-3 w-16 h-3 border-[1px] border-[#2E9BDA]/25 rounded-[100%]" />
                </div>
              </div>

              <div className="py-4">
                <h3 className="text-[13px] font-extrabold text-blue-950 mb-3">Your Interview Summary</h3>
                <div className="space-y-3">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2.5 text-[13.5px] font-semibold text-blue-900/60">
                      <div className="w-5 h-5 rounded-md bg-blue-50 flex items-center justify-center"><List className="h-3 w-3 text-[#2E9BDA]" /></div>
                      Questions
                    </div>
                    <span className="font-black text-blue-950 text-[15px]">{form.num_questions}</span>
                  </div>
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2.5 text-[13.5px] font-semibold text-blue-900/60">
                      <div className="w-5 h-5 rounded-md bg-blue-50 flex items-center justify-center"><Clock className="h-3 w-3 text-[#2E9BDA]" /></div>
                      Estimated Time
                    </div>
                    <span className="font-black text-[#2E9BDA] text-[15px]">~{etaMin} min</span>
                  </div>
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2.5 text-[13.5px] font-semibold text-blue-900/60">
                      <div className="w-5 h-5 rounded-md bg-blue-50 flex items-center justify-center"><Target className="h-3 w-3 text-[#2E9BDA]" /></div>
                      Interview Mode
                    </div>
                    <span className="font-bold text-blue-950 text-[14px]">Structured (4 Rounds)</span>
                  </div>
                </div>
              </div>

              <div className="bg-[#F0F7FF] rounded-xl p-3.5 space-y-2 mt-auto">
                {CHECKLIST.map((item) => (
                  <div key={item} className="flex items-start gap-2 text-[12px] font-semibold text-[#1d6fa5]">
                    <div className="bg-white rounded-full p-[1.5px] mt-0.5 shadow-sm">
                      <Check className="h-3 w-3 text-[#2E9BDA]" strokeWidth={3} />
                    </div>
                    {item}
                  </div>
                ))}
              </div>
            </div>
          </motion.div>

          {/* ── RIGHT PANEL ── */}
          <motion.div initial="hidden" animate="show" custom={2} variants={fadeUp} className="lg:col-span-8 flex flex-col gap-4 h-full">

            {/* 1. ROLE INPUT */}
            <div>
              <label className="flex items-center gap-1.5 text-[#1d6fa5] font-extrabold text-[13px] mb-2">
                <Briefcase className="h-4 w-4" /> What role are you interviewing for?
              </label>
              <div className={`relative flex items-center bg-white border rounded-xl p-1.5 transition-all ${focused ? 'border-[#2E9BDA] shadow-[0_0_0_3px_rgba(46,155,218,0.1)]' : 'border-blue-200/70'}`}>
                <Search className="h-4 w-4 text-blue-900/30 ml-2 mr-1.5" />
                <input
                  type="text"
                  value={form.job_title}
                  onFocus={() => setFocused(true)}
                  onBlur={() => setFocused(false)}
                  onChange={(e) => setForm((f) => ({ ...f, job_title: e.target.value }))}
                  placeholder="e.g. Senior Software Engineer"
                  className="w-full bg-transparent text-[17px] font-bold text-blue-950 outline-none placeholder:text-blue-900/30 py-2"
                />
              </div>
              <div className="flex flex-wrap items-center gap-1.5 mt-2">
                <span className="text-[12px] font-semibold text-slate-400 mr-1">Popular:</span>
                {POPULAR_ROLES.map((role) => (
                  <button
                    key={role}
                    type="button"
                    onClick={() => setForm((f) => ({ ...f, job_title: role }))}
                    className={`flex items-center gap-1 text-[12px] font-bold px-3 py-1.5 rounded-full border transition-all cursor-pointer ${
                      form.job_title === role ? 'bg-[#2E9BDA]/10 border-[#2E9BDA] text-[#1d6fa5]' : 'bg-white border-blue-100 text-blue-900/50 hover:border-blue-300'
                    }`}
                  >
                    {role === 'Python Backend' && '🐍'}
                    {role === 'AI Engineer' && '✨'}
                    {role === 'ML Engineer' && '🧠'}
                    {role === 'Data Scientist' && '📊'}
                    {role === 'Frontend' && '⚛️'}
                    {role === 'Full Stack' && '📚'}
                    {role}
                  </button>
                ))}
              </div>
            </div>

            {/* 1.5. OPTIONAL JD (OR TOGGLE: UPLOAD 1-PAGE PDF vs PASTE JD / SKILLS) */}
            <div className="bg-white border border-blue-100 rounded-2xl p-4 shadow-[0_1px_4px_rgba(15,23,42,0.03)] flex-1 flex flex-col gap-3 min-h-0">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label className="flex items-center gap-1.5 text-[#1d6fa5] font-extrabold text-[13px]">
                  <FileText className="h-4 w-4" /> Job Description / Required Skills
                  <span className="text-[11px] font-semibold text-blue-900/40">(Optional)</span>
                </label>

                <div className="flex items-center gap-2">
                  {/* Clear button */}
                  {form.job_description && (
                    <button
                      type="button"
                      onClick={() => { setForm((f) => ({ ...f, job_description: '' })); setJdFileName(''); setJdError('') }}
                      className="inline-flex items-center gap-1 text-[11px] font-bold text-blue-900/45 hover:text-rose-500 transition cursor-pointer mr-1"
                    >
                      <X className="h-3.5 w-3.5" /> Clear
                    </button>
                  )}

                  {/* Unambiguous OR Segmented Switch */}
                  <div className="inline-flex items-center bg-slate-100 rounded-xl p-1 border border-blue-100/70">
                    <button
                      type="button"
                      onClick={() => setJdTab('pdf')}
                      className={`px-3 py-1 rounded-lg text-[11.5px] font-bold transition-all cursor-pointer ${
                        jdTab === 'pdf'
                          ? 'bg-white text-[#1d6fa5] shadow-xs'
                          : 'text-blue-900/50 hover:text-blue-950'
                      }`}
                    >
                      Upload 1-Page PDF
                    </button>
                    <button
                      type="button"
                      onClick={() => setJdTab('paste')}
                      className={`px-3 py-1 rounded-lg text-[11.5px] font-bold transition-all cursor-pointer ${
                        jdTab === 'paste'
                          ? 'bg-white text-[#1d6fa5] shadow-xs'
                          : 'text-blue-900/50 hover:text-blue-950'
                      }`}
                    >
                      Paste JD / Skills
                    </button>
                  </div>
                </div>
              </div>

              <input
                ref={jdFileRef}
                type="file"
                accept=".pdf"
                onChange={handleJdPdfUpload}
                className="hidden"
              />

              {jdTab === 'pdf' ? (
                <div
                  role="button"
                  tabIndex={0}
                  onClick={() => !jdUploading && jdFileRef.current?.click()}
                  onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') jdFileRef.current?.click() }}
                  onDragOver={(e) => { e.preventDefault(); e.stopPropagation(); setIsDragging(true) }}
                  onDragLeave={(e) => { e.preventDefault(); e.stopPropagation(); setIsDragging(false) }}
                  onDrop={handleJdDrop}
                  className={`flex-1 min-h-[150px] rounded-xl border-2 border-dashed p-5 flex flex-col items-center justify-center text-center transition-all cursor-pointer select-none ${
                    isDragging
                      ? 'border-[#2E9BDA] bg-[#2E9BDA]/10 scale-[1.005]'
                      : jdFileName && !jdError
                      ? 'border-emerald-300 bg-emerald-50/40'
                      : 'border-blue-200/80 bg-slate-50/70 hover:border-[#2E9BDA] hover:bg-blue-50/40'
                  }`}
                >
                  <div className={`w-11 h-11 rounded-2xl flex items-center justify-center mb-2.5 ${
                    jdFileName && !jdError ? 'bg-emerald-100 text-emerald-600' : 'bg-blue-100/70 text-[#1d6fa5]'
                  }`}>
                    {jdUploading ? (
                      <Loader2 className="h-5 w-5 animate-spin" />
                    ) : jdFileName && !jdError ? (
                      <Check className="h-5 w-5" />
                    ) : (
                      <Upload className="h-5 w-5" />
                    )}
                  </div>

                  {jdUploading ? (
                    <p className="text-[13px] font-bold text-[#1d6fa5]">Extracting your 1-page JD PDF...</p>
                  ) : jdFileName && !jdError ? (
                    <>
                      <p className="text-[13px] font-extrabold text-emerald-700 truncate max-w-full px-3">
                        {jdFileName}
                      </p>
                      <p className="text-[11px] font-semibold text-emerald-600/80 mt-1">
                        JD extracted! Drop another PDF to replace, or switch to &ldquo;Paste JD / Skills&rdquo; to edit.
                      </p>
                    </>
                  ) : (
                    <>
                      <p className="text-[13.5px] font-bold text-blue-950 leading-snug">
                        Drag &amp; drop your <span className="text-[#1d6fa5]">1-page JD PDF</span> here
                      </p>
                      <p className="text-[11.5px] font-semibold text-blue-900/45 mt-1">
                        or click to browse · Single-page PDF only (or switch to Paste JD / Skills)
                      </p>
                    </>
                  )}
                </div>
              ) : (
                <textarea
                  value={form.job_description}
                  onChange={(e) => { setForm((f) => ({ ...f, job_description: e.target.value })); if (jdError) setJdError('') }}
                  placeholder="Paste full Job Description or required skills (e.g. Python, FastAPI, PostgreSQL, Redis, System Design, DSA)..."
                  className="flex-1 min-h-[150px] w-full bg-slate-50/50 border border-blue-200/70 focus:bg-white focus:border-[#2E9BDA] focus:shadow-[0_0_0_3px_rgba(46,155,218,0.1)] rounded-xl px-4 py-3 text-[13px] font-medium text-blue-950 outline-none placeholder:text-blue-900/35 resize-none transition-all"
                />
              )}

              {jdError && (
                <div className="flex items-start gap-2 rounded-xl bg-rose-50 border border-rose-200 px-3 py-2 text-[11.5px] font-semibold text-rose-700">
                  <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                  <span>{jdError}</span>
                </div>
              )}
            </div>

            {/* 2. SET DIFFICULTY */}
            <div>
              <label className="flex items-center gap-1.5 text-[#1d6fa5] font-extrabold text-[13px] mb-2">
                <Sliders className="h-4 w-4" /> Set Difficulty
              </label>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                {DIFFICULTIES.map((d) => {
                  const locked = Boolean(d.premiumOnly && !isPremium)
                  const active = !locked && form.difficulty === d.id
                  const Icon = d.icon
                  return (
                    <button
                      key={d.id}
                      type="button"
                      onClick={() => {
                        if (locked) {
                          toast.error('Real Interview & Challenge (8 Qs) are exclusive to the Premium plan.')
                          return
                        }
                        setForm((f) => ({ ...f, difficulty: d.id, num_questions: d.numQuestions }))
                      }}
                      className={`relative text-left p-3.5 rounded-xl border-2 transition-all ${
                        locked
                          ? 'bg-slate-50/80 border-slate-200/80 opacity-75 cursor-not-allowed hover:border-amber-300'
                          : active
                          ? `${d.bg} ${d.border} shadow-sm cursor-pointer`
                          : 'bg-white border-blue-50 hover:border-blue-200 cursor-pointer'
                      }`}
                    >
                      {locked ? (
                        <div className="absolute top-2.5 right-2.5 inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-100 border border-amber-200 text-amber-800 text-[9.5px] font-extrabold tracking-wide">
                          <Lock className="h-2.5 w-2.5" /> PREMIUM
                        </div>
                      ) : active && (
                        <div className="absolute top-2.5 right-2.5">
                          <div className={`h-3.5 w-3.5 rounded-full border-[3px] ${d.border} ${d.bg} flex items-center justify-center`}>
                            <div className={`h-1.5 w-1.5 rounded-full ${d.color.replace('text-', 'bg-')}`} />
                          </div>
                        </div>
                      )}
                      <div className="flex items-center gap-1.5 mb-1">
                        <Icon className={`h-4.5 w-4.5 ${active ? d.color : 'text-blue-900/30'}`} />
                        <span className={`text-[14px] font-extrabold ${active ? 'text-blue-950' : 'text-blue-900/60'}`}>{d.label}</span>
                      </div>
                      <span className="text-[11px] font-medium text-blue-900/50 leading-tight block mt-1">{d.sub}</span>
                    </button>
                  )
                })}
              </div>
            </div>

            {/* 3. CONTINUE BUTTON */}
            <div className="mt-auto pt-2">
              <motion.button
                type="button"
                whileHover={{ scale: isFormValid && !loading ? 1.01 : 1 }}
                whileTap={{ scale: isFormValid && !loading ? 0.99 : 1 }}
                disabled={loading || !isFormValid}
                onClick={() => onContinue(form)}
                className="w-full inline-flex h-12 items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-[#2E9BDA] to-[#2587bf] hover:from-[#2587bf] hover:to-[#1e74a8] px-8 text-[15px] font-bold text-white shadow-md shadow-sky-500/25 hover:shadow-lg transition-all duration-300 disabled:opacity-50 cursor-pointer"
              >
                {loading ? (
                  <span className="inline-flex items-center gap-2">
                    <Loader2 className="h-4 w-4 animate-spin text-white" />
                    Preparing your personalized interview...
                  </span>
                ) : (
                  <>
                    <Sparkles className="h-4.5 w-4.5" /> Continue to Guidelines <ArrowRight className="h-4 w-4" />
                  </>
                )}
              </motion.button>
              {loading && (
                <p className="text-center text-[12px] font-semibold text-[#1d6fa5] mt-2 animate-pulse">
                  Curating role-specific questions for "{form.job_title}"...
                </p>
              )}
            </div>

          </motion.div>
        </div>
      </div>
    </div>
  )
}
