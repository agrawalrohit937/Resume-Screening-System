import { createPortal } from 'react-dom'
import { motion, AnimatePresence } from 'framer-motion'
import { Users, X } from 'lucide-react'

export default function JobDetailsModal({ selectedJob, onClose, onOpenPipeline }) {
  if (typeof document === 'undefined') return null

  return createPortal(
    <AnimatePresence>
      {selectedJob && (
        <div className="fixed inset-0 z-[9999] flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-sm">
          <motion.div
            initial={{ opacity: 0, scale: 0.95, y: 15 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.95, y: 15 }}
            className="bg-white rounded-2xl sm:rounded-3xl border border-slate-200 shadow-2xl max-w-xl w-full p-6 relative max-h-[85vh] flex flex-col"
          >
            <div className="flex items-start justify-between pb-4 border-b border-slate-100 shrink-0">
              <div>
                <div className="flex items-center gap-2 mb-1.5">
                  <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-indigo-50 text-indigo-700 border border-indigo-200">
                    {selectedJob.work_mode}
                  </span>
                  <span className="text-xs text-slate-400 font-semibold">•</span>
                  <span className="text-xs text-slate-500 font-medium">
                    {selectedJob.min_years === 0 ? 'Fresher Friendly' : `${selectedJob.min_years}+ Years Exp`}
                  </span>
                </div>
                <h3 className="text-xl font-extrabold text-slate-900">{selectedJob.title}</h3>
                <p className="text-xs font-semibold text-slate-500 mt-0.5">
                  {selectedJob.company_name} • {selectedJob.location}
                </p>
              </div>
              <button
                type="button"
                onClick={onClose}
                className="p-1.5 text-slate-400 hover:text-slate-600 rounded-xl hover:bg-slate-100 transition cursor-pointer"
              >
                <X size={18} />
              </button>
            </div>

            <div className="overflow-y-auto py-5 space-y-5 flex-1 pr-1 custom-scrollbar">
              <div className="grid grid-cols-3 gap-2 text-center">
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-100">
                  <span className="block text-[10px] font-bold text-slate-400 uppercase">Applicants</span>
                  <span className="text-sm font-black text-indigo-600 mt-0.5 block">{selectedJob.applicant_count || 0}</span>
                </div>
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-100">
                  <span className="block text-[10px] font-bold text-slate-400 uppercase">Status</span>
                  <span className="text-sm font-black text-slate-800 mt-0.5 block capitalize">{selectedJob.status}</span>
                </div>
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-100">
                  <span className="block text-[10px] font-bold text-slate-400 uppercase">Compensation</span>
                  <span className="text-xs font-bold text-slate-800 mt-1 block">{selectedJob.salary_range || 'Competitive'}</span>
                </div>
              </div>

              {selectedJob.required_skills?.length > 0 && (
                <div>
                  <h4 className="text-xs font-bold text-slate-700 uppercase mb-2 tracking-wider">Required Skills</h4>
                  <div className="flex flex-wrap gap-1.5">
                    {selectedJob.required_skills.map((s, idx) => (
                      <span key={idx} className="px-2.5 py-0.5 rounded-lg text-xs font-semibold bg-slate-100 text-slate-700 border border-slate-200">
                        {s}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div>
                <h4 className="text-xs font-bold text-slate-700 uppercase mb-2 tracking-wider">Job Description</h4>
                <div className="text-xs text-slate-700 leading-relaxed whitespace-pre-line bg-slate-50 p-4 rounded-xl border border-slate-100">
                  {selectedJob.jd_text_raw}
                </div>
              </div>
            </div>

            <div className="pt-4 border-t border-slate-100 flex items-center justify-end gap-2 shrink-0">
              <button
                type="button"
                onClick={onClose}
                className="px-4 py-2 text-xs font-bold text-slate-600 hover:text-slate-800 transition cursor-pointer"
              >
                Close
              </button>
              <button
                type="button"
                onClick={() => onOpenPipeline(selectedJob.id)}
                className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold transition flex items-center gap-1.5 shadow-xs hover:shadow shadow-indigo-600/20 cursor-pointer"
              >
                <Users size={14} />
                <span>Open Pipeline ({selectedJob.applicant_count || 0})</span>
              </button>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>,
    document.body
  )
}
