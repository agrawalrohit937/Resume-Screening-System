import CustomDropdown from '../common/CustomDropdown'

export const CURRENCY_OPTIONS = [
  { value: '₹', label: '₹ INR' },
  { value: '$', label: '$ USD' },
  { value: '€', label: '€ EUR' },
  { value: '£', label: '£ GBP' },
  { value: 'C$', label: 'C$ CAD' },
  { value: 'A$', label: 'A$ AUD' },
]

export const PERIOD_OPTIONS = [
  { value: 'LPA', label: 'LPA (Year)' },
  { value: '/ year', label: 'Per Year' },
  { value: '/ month', label: 'Per Month' },
  { value: '/ hr', label: 'Per Hour' },
]

export function formatSalaryRange(currency = '₹', min = '', max = '', period = 'LPA') {
  const cleanMin = String(min || '').trim()
  const cleanMax = String(max || '').trim()

  if (!cleanMin && !cleanMax) return ''

  if (cleanMin && cleanMax) {
    if (period === 'LPA') {
      return `${currency}${cleanMin} - ${currency}${cleanMax} LPA`
    }
    return `${currency}${cleanMin} - ${currency}${cleanMax} ${period}`
  }

  if (cleanMin) {
    if (period === 'LPA') return `${currency}${cleanMin}+ LPA`
    return `${currency}${cleanMin}+ ${period}`
  }

  if (period === 'LPA') return `Up to ${currency}${cleanMax} LPA`
  return `Up to ${currency}${cleanMax} ${period}`
}

export function parseSalaryRange(salaryStr) {
  if (!salaryStr || typeof salaryStr !== 'string') {
    return { currency: '₹', min: '', max: '', period: 'LPA' }
  }

  const str = salaryStr.trim()
  let currency = '₹'
  if (str.includes('$')) currency = '$'
  else if (str.includes('€')) currency = '€'
  else if (str.includes('£')) currency = '£'
  else if (str.includes('C$')) currency = 'C$'
  else if (str.includes('A$')) currency = 'A$'
  else if (str.includes('₹') || str.toLowerCase().includes('inr')) currency = '₹'

  let period = currency === '₹' ? 'LPA' : '/ year'
  const lower = str.toLowerCase()
  if (lower.includes('lpa') || lower.includes('lakh')) {
    period = 'LPA'
  } else if (lower.includes('/ month') || lower.includes('/mo') || lower.includes('per month') || lower.includes('/m')) {
    period = '/ month'
  } else if (lower.includes('/ hr') || lower.includes('/hour') || lower.includes('per hr')) {
    period = '/ hr'
  } else if (lower.includes('/ year') || lower.includes('/yr') || lower.includes('per year') || lower.includes('annual')) {
    period = '/ year'
  }

  const matches = str.match(/[\d,.]+/g) || []
  const cleanNumbers = matches.filter(n => n !== '.' && n !== ',')

  const min = cleanNumbers[0] || ''
  const max = cleanNumbers[1] || ''

  return { currency, min, max, period }
}

export default function SalaryRangeControl({ salary, onChange }) {
  const updateField = (field, val) => {
    const next = { ...salary, [field]: val }
    if (field === 'currency') {
      if (val === '₹' && (next.period === '/ year' || !next.period)) next.period = 'LPA'
      if (val !== '₹' && next.period === 'LPA') next.period = '/ year'
    }
    onChange(next)
  }

  const preview = formatSalaryRange(salary.currency, salary.min, salary.max, salary.period)

  return (
    <div className="bg-slate-50 border border-slate-200/90 rounded-xl p-3.5 space-y-2.5">
      <div className="flex items-center justify-between">
        <label className="block text-xs font-bold text-slate-700">Salary Range</label>
        {preview ? (
          <span className="inline-flex items-center px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-700 border border-emerald-200/90 text-[11px] font-bold">
            {preview}
          </span>
        ) : (
          <span className="text-[11px] text-slate-400 font-medium">Negotiable / Competitive</span>
        )}
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
        <div>
          <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1">Currency</label>
          <CustomDropdown
            value={salary.currency}
            onChange={val => updateField('currency', val)}
            options={CURRENCY_OPTIONS}
            className="w-full"
          />
        </div>

        <div>
          <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1">Min</label>
          <div className="relative">
            <span className="absolute left-3 top-1/2 -translate-y-1/2 text-xs font-bold text-slate-400 select-none">
              {salary.currency}
            </span>
            <input
              type="text"
              placeholder={salary.period === 'LPA' ? 'e.g. 10' : 'e.g. 80,000'}
              value={salary.min}
              onChange={e => updateField('min', e.target.value)}
              className="w-full pl-7 pr-3 py-2 bg-white border border-slate-200 rounded-xl text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all font-medium"
            />
          </div>
        </div>

        <div>
          <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1">Max</label>
          <div className="relative">
            <span className="absolute left-3 top-1/2 -translate-y-1/2 text-xs font-bold text-slate-400 select-none">
              {salary.currency}
            </span>
            <input
              type="text"
              placeholder={salary.period === 'LPA' ? 'e.g. 18' : 'e.g. 130,000'}
              value={salary.max}
              onChange={e => updateField('max', e.target.value)}
              className="w-full pl-7 pr-3 py-2 bg-white border border-slate-200 rounded-xl text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all font-medium"
            />
          </div>
        </div>

        <div>
          <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1">Period</label>
          <CustomDropdown
            value={salary.period}
            onChange={val => updateField('period', val)}
            options={PERIOD_OPTIONS}
            className="w-full"
          />
        </div>
      </div>
    </div>
  )
}
