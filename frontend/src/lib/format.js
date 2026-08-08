/** Formatting helpers shared across pages. */

/** "08:00" -> "8:00 AM" */
export function prettyTime(hhmm) {
  if (!hhmm) return ''
  const [h, m] = hhmm.split(':').map(Number)
  if (Number.isNaN(h)) return hhmm
  const suffix = h >= 12 ? 'PM' : 'AM'
  const hour = h % 12 === 0 ? 12 : h % 12
  return `${hour}:${String(m ?? 0).padStart(2, '0')} ${suffix}`
}

/**
 * Parse a value into a Date, treating bare `YYYY-MM-DD` as a LOCAL calendar
 * date. `new Date('2026-08-10')` is spec'd as UTC midnight, which renders as
 * the previous day everywhere west of Greenwich — a course "ending Aug 10"
 * would read "Aug 9". Medication dates are calendar dates, not instants.
 */
export function toLocalDate(value) {
  if (value instanceof Date) return value
  if (typeof value === 'string') {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value.trim())
    if (m) return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
  }
  return new Date(value)
}

/** "2026-08-06" -> "6 Aug 2026" */
export function prettyDate(value, opts = {}) {
  if (!value) return '—'
  const d = toLocalDate(value)
  if (Number.isNaN(d.getTime())) return String(value)
  return d.toLocaleDateString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    ...opts,
  })
}

export function prettyDateTime(value) {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return String(value)
  return d.toLocaleString(undefined, {
    day: 'numeric',
    month: 'short',
    hour: 'numeric',
    minute: '2-digit',
  })
}

/** Human relative time: "2 hours ago", "just now". */
export function relativeTime(value) {
  if (!value) return ''
  const then = new Date(value).getTime()
  if (Number.isNaN(then)) return ''
  const diff = Date.now() - then
  const mins = Math.round(diff / 60000)
  if (mins < 1) return 'just now'
  if (mins < 60) return `${mins} min ago`
  const hours = Math.round(mins / 60)
  if (hours < 24) return `${hours} hr${hours === 1 ? '' : 's'} ago`
  const days = Math.round(hours / 24)
  if (days < 30) return `${days} day${days === 1 ? '' : 's'} ago`
  return prettyDate(value)
}

export const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

/** [0,2,4] -> "Mon, Wed, Fri"; [] -> "Every day" */
export function scheduleDays(daysOfWeek) {
  if (!daysOfWeek?.length) return 'Every day'
  if (daysOfWeek.length === 7) return 'Every day'
  return daysOfWeek
    .slice()
    .sort((a, b) => a - b)
    .map((d) => DAY_NAMES[d])
    .join(', ')
}

/** Local YYYY-MM-DD (never UTC — avoids the schedule jumping a day). */
export function isoDate(date = new Date()) {
  const d = new Date(date)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(
    d.getDate(),
  ).padStart(2, '0')}`
}

/**
 * Join descriptive fields, dropping blanks and case-insensitive repeats.
 * `food_relation` is derived from `instructions`, so the two frequently carry
 * the same phrase ("after food") and would otherwise print twice.
 */
export function describeDose(...parts) {
  const seen = new Set()
  const out = []
  for (const part of parts.flat()) {
    const text = typeof part === 'string' ? part.trim() : part ? String(part) : ''
    if (!text) continue
    const key = text.toLowerCase()
    if (seen.has(key)) continue
    seen.add(key)
    out.push(text)
  }
  return out.join(' · ')
}

export function bytes(n) {
  if (!n) return ''
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

export const STATUS_TINT = {
  active: 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300',
  completed: 'bg-slate-500/12 text-slate-600 dark:text-slate-300',
  stopped: 'bg-rose-500/12 text-rose-700 dark:text-rose-300',
  pending: 'bg-amber-500/12 text-amber-700 dark:text-amber-300',
  processing: 'bg-sky-500/12 text-sky-700 dark:text-sky-300',
  failed: 'bg-rose-500/12 text-rose-700 dark:text-rose-300',
}
