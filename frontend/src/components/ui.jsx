import { AlertTriangle, CheckCircle2, Info, Loader2, X } from 'lucide-react'
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'

/* ── Primitives ──────────────────────────────────────────────────────────── */

export function Card({ className = '', children, ...rest }) {
  return (
    <div className={`card ${className}`} {...rest}>
      {children}
    </div>
  )
}

export function SectionTitle({ icon: Icon, title, subtitle, action }) {
  return (
    <div className="flex items-start justify-between gap-4 mb-4">
      <div className="flex items-start gap-3 min-w-0">
        {Icon && (
          <span className="grid place-items-center size-9 rounded-xl bg-brand-500/12 text-brand-600 dark:text-brand-300 shrink-0">
            <Icon size={17} />
          </span>
        )}
        <div className="min-w-0">
          <h2 className="text-[15px] font-semibold tracking-tight truncate">{title}</h2>
          {subtitle && <p className="text-xs muted mt-0.5">{subtitle}</p>}
        </div>
      </div>
      {action}
    </div>
  )
}

export function Badge({ tint = '', children, className = '' }) {
  return <span className={`chip ${tint} ${className}`}>{children}</span>
}

export function Spinner({ size = 16, className = '' }) {
  return <Loader2 size={size} className={`animate-spin ${className}`} />
}

export function EmptyState({ icon: Icon, title, hint, action }) {
  return (
    <div className="text-center py-12 px-6">
      {Icon && (
        <div className="mx-auto grid place-items-center size-14 rounded-2xl bg-brand-500/10 text-brand-600 dark:text-brand-300 mb-4">
          <Icon size={24} />
        </div>
      )}
      <p className="font-medium text-sm">{title}</p>
      {hint && <p className="text-xs muted mt-1.5 max-w-sm mx-auto leading-relaxed">{hint}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  )
}

export function Skeleton({ className = '' }) {
  return <div className={`shimmer rounded-xl ${className}`} />
}

export function ErrorNote({ children, onRetry }) {
  if (!children) return null
  return (
    <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-500/8 px-3.5 py-3 text-[13px] text-rose-700 dark:text-rose-300">
      <AlertTriangle size={15} className="mt-0.5 shrink-0" />
      <div className="min-w-0 flex-1">
        <span className="break-words">{children}</span>
        {onRetry && (
          <button onClick={onRetry} className="ml-2 underline font-medium hover:no-underline">
            Retry
          </button>
        )}
      </div>
    </div>
  )
}

/** A labelled progress meter used for adherence and dose completion. */
export function Meter({ value, max = 100, tint = 'bg-brand-500', className = '' }) {
  const pct = max > 0 ? Math.min(100, Math.max(0, (value / max) * 100)) : 0
  return (
    <div className={`h-1.5 w-full rounded-full bg-slate-500/15 overflow-hidden ${className}`}>
      <div
        className={`h-full rounded-full ${tint} transition-[width] duration-500 ease-out`}
        style={{ width: `${pct}%` }}
      />
    </div>
  )
}

export function Modal({ open, onClose, title, children, wide = false }) {
  useEffect(() => {
    if (!open) return
    const onKey = (e) => e.key === 'Escape' && onClose?.()
    window.addEventListener('keydown', onKey)
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', onKey)
      document.body.style.overflow = ''
    }
  }, [open, onClose])

  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 grid place-items-center p-4 sm:p-6">
      <div className="absolute inset-0 bg-slate-950/50 backdrop-blur-sm" onClick={onClose} />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={typeof title === 'string' ? title : 'Dialog'}
        className={`card relative w-full ${wide ? 'max-w-5xl' : 'max-w-lg'} max-h-[88vh] flex flex-col animate-in`}
      >
        <div className="flex items-center justify-between gap-4 px-5 py-4 border-b shrink-0">
          <h3 className="font-semibold text-sm truncate">{title}</h3>
          <button onClick={onClose} className="btn btn-ghost !p-1.5" aria-label="Close">
            <X size={16} />
          </button>
        </div>
        <div className="overflow-y-auto p-5">{children}</div>
      </div>
    </div>
  )
}

/* ── Toasts ──────────────────────────────────────────────────────────────── */

const ToastCtx = createContext(() => {})
export const useToast = () => useContext(ToastCtx)

const TOAST_STYLE = {
  success: { icon: CheckCircle2, cls: 'border-emerald-500/35 text-emerald-700 dark:text-emerald-300' },
  error: { icon: AlertTriangle, cls: 'border-rose-500/35 text-rose-700 dark:text-rose-300' },
  info: { icon: Info, cls: 'border-brand-500/35 text-brand-700 dark:text-brand-300' },
}

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([])

  const push = useCallback((message, kind = 'info') => {
    const id = Math.random().toString(36).slice(2)
    setToasts((t) => [...t, { id, message, kind }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 5000)
  }, [])

  const value = useMemo(
    () => Object.assign(push, {
      success: (m) => push(m, 'success'),
      error: (m) => push(m, 'error'),
      info: (m) => push(m, 'info'),
    }),
    [push],
  )

  return (
    <ToastCtx.Provider value={value}>
      {children}
      <div className="fixed bottom-5 right-5 z-[60] flex flex-col gap-2 w-[min(24rem,calc(100vw-2.5rem))]">
        {toasts.map((t) => {
          const { icon: Icon, cls } = TOAST_STYLE[t.kind] ?? TOAST_STYLE.info
          return (
            <div
              key={t.id}
              role="status"
              className={`card border ${cls} px-3.5 py-3 text-[13px] flex items-start gap-2.5 animate-in`}
            >
              <Icon size={15} className="mt-0.5 shrink-0" />
              <span className="flex-1 break-words leading-snug">{t.message}</span>
              <button
                onClick={() => setToasts((x) => x.filter((y) => y.id !== t.id))}
                className="opacity-50 hover:opacity-100 shrink-0"
                aria-label="Dismiss"
              >
                <X size={13} />
              </button>
            </div>
          )
        })}
      </div>
    </ToastCtx.Provider>
  )
}

/* ── Data fetching ───────────────────────────────────────────────────────── */

/** Minimal fetch hook: { data, error, loading, reload }. */
export function useFetch(fn, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true })
  const [nonce, setNonce] = useState(0)

  useEffect(() => {
    let alive = true
    setState((s) => ({ ...s, loading: true }))
    Promise.resolve(fn())
      .then((data) => alive && setState({ data, error: null, loading: false }))
      .catch((error) => alive && setState({ data: null, error: error.message, loading: false }))
    return () => {
      alive = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, nonce])

  return { ...state, reload: useCallback(() => setNonce((n) => n + 1), []) }
}
