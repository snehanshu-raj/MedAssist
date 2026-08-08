import { useEffect, useState } from 'react'
import { NavLink, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import {
  Activity,
  CalendarClock,
  FileHeart,
  FileText,
  LayoutDashboard,
  Menu,
  MessageCircle,
  Moon,
  Settings as SettingsIcon,
  Sun,
  Upload as UploadIcon,
  X,
} from 'lucide-react'

import { api } from './api'
import { ToastProvider, useFetch } from './components/ui'
import Chat from './pages/Chat'
import Dashboard from './pages/Dashboard'
import Prescriptions from './pages/Prescriptions'
import Report from './pages/Report'
import Schedule from './pages/Schedule'
import Settings from './pages/Settings'
import Upload from './pages/Upload'

const NAV = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/upload', label: 'Upload', icon: UploadIcon },
  { to: '/prescriptions', label: 'Prescriptions', icon: FileText },
  { to: '/schedule', label: 'Schedule', icon: CalendarClock },
  { to: '/chat', label: 'Assistant', icon: MessageCircle },
  { to: '/report', label: 'Doctor Report', icon: FileHeart },
  { to: '/settings', label: 'Settings', icon: SettingsIcon },
]

function useTheme() {
  const [dark, setDark] = useState(() => {
    const saved = localStorage.getItem('medassist-theme')
    if (saved) return saved === 'dark'
    return window.matchMedia('(prefers-color-scheme: dark)').matches
  })

  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark)
    localStorage.setItem('medassist-theme', dark ? 'dark' : 'light')
  }, [dark])

  return [dark, () => setDark((d) => !d)]
}

function Brand() {
  return (
    <div className="flex items-center gap-2.5">
      <span className="grid place-items-center size-9 rounded-xl bg-gradient-to-br from-brand-500 to-cyan-600 text-white shadow-sm shrink-0">
        <Activity size={18} strokeWidth={2.4} />
      </span>
      <div className="leading-tight min-w-0">
        <div className="font-bold text-[15px] tracking-tight">MedAssist AI</div>
        <div className="text-[10.5px] muted -mt-0.5">Prescription assistant</div>
      </div>
    </div>
  )
}

/** Warns when the backend has no LLM key — the single most likely setup problem. */
function HealthBanner() {
  const { data } = useFetch(() => api.health(), [])
  if (!data || data.llm_ready) return null
  return (
    <div className="mb-5 rounded-xl border border-amber-500/35 bg-amber-500/10 px-4 py-3 text-[13px] text-amber-800 dark:text-amber-200">
      <b>No AI model configured.</b> Add <code>GEMINI_API_KEY</code> to{' '}
      <code>backend/.env</code> and restart the server — uploads and chat need it. Get a free
      key at{' '}
      <a
        className="underline font-medium"
        href="https://aistudio.google.com/apikey"
        target="_blank"
        rel="noreferrer"
      >
        aistudio.google.com/apikey
      </a>
      .
    </div>
  )
}

function Shell() {
  const [dark, toggleTheme] = useTheme()
  const [menuOpen, setMenuOpen] = useState(false)
  const location = useLocation()

  useEffect(() => setMenuOpen(false), [location.pathname])

  const navLinks = NAV.map(({ to, label, icon: Icon, end }) => (
    <NavLink
      key={to}
      to={to}
      end={end}
      className={({ isActive }) =>
        `flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13.5px] font-medium transition-colors ${
          isActive
            ? 'bg-brand-500/12 text-brand-700 dark:text-brand-300'
            : 'muted hover:bg-slate-500/8 hover:text-[color:var(--text)]'
        }`
      }
    >
      <Icon size={17} className="shrink-0" />
      {label}
    </NavLink>
  ))

  return (
    <div className="min-h-screen flex">
      {/* Desktop sidebar */}
      <aside
        className="hidden lg:flex w-60 shrink-0 flex-col gap-6 p-4 border-r sticky top-0 h-screen"
        style={{ background: 'var(--surface)' }}
      >
        <div className="px-1 pt-1">
          <Brand />
        </div>
        <nav className="flex flex-col gap-1 flex-1">{navLinks}</nav>
        <button onClick={toggleTheme} className="btn btn-ghost justify-start">
          {dark ? <Sun size={16} /> : <Moon size={16} />}
          {dark ? 'Light mode' : 'Dark mode'}
        </button>
      </aside>

      {/* Mobile drawer */}
      {menuOpen && (
        <div className="lg:hidden fixed inset-0 z-50 flex">
          <div className="absolute inset-0 bg-slate-950/50" onClick={() => setMenuOpen(false)} />
          <aside
            className="relative w-64 p-4 flex flex-col gap-6 animate-in"
            style={{ background: 'var(--surface)' }}
          >
            <div className="flex items-center justify-between">
              <Brand />
              <button onClick={() => setMenuOpen(false)} className="btn btn-ghost !p-1.5">
                <X size={16} />
              </button>
            </div>
            <nav className="flex flex-col gap-1 flex-1">{navLinks}</nav>
            <button onClick={toggleTheme} className="btn btn-ghost justify-start">
              {dark ? <Sun size={16} /> : <Moon size={16} />}
              {dark ? 'Light mode' : 'Dark mode'}
            </button>
          </aside>
        </div>
      )}

      <div className="flex-1 min-w-0 flex flex-col">
        {/* Mobile top bar */}
        <header
          className="lg:hidden sticky top-0 z-30 flex items-center justify-between gap-3 px-4 py-3 border-b backdrop-blur"
          style={{ background: 'color-mix(in oklab, var(--surface) 88%, transparent)' }}
        >
          <button onClick={() => setMenuOpen(true)} className="btn btn-ghost !p-2" aria-label="Menu">
            <Menu size={18} />
          </button>
          <Brand />
          <button onClick={toggleTheme} className="btn btn-ghost !p-2" aria-label="Toggle theme">
            {dark ? <Sun size={16} /> : <Moon size={16} />}
          </button>
        </header>

        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-[1400px] w-full mx-auto">
          <HealthBanner />
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/upload" element={<Upload />} />
            <Route path="/prescriptions" element={<Prescriptions />} />
            <Route path="/prescriptions/:id" element={<Prescriptions />} />
            <Route path="/schedule" element={<Schedule />} />
            <Route path="/chat" element={<Chat />} />
            <Route path="/report" element={<Report />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>

        <footer className="px-6 py-5 text-center text-[11px] muted border-t">
          MedAssist AI · Multi-agent system built on Google ADK · Not a substitute for
          professional medical advice
        </footer>
      </div>
    </div>
  )
}

export default function App() {
  return (
    <ToastProvider>
      <Shell />
    </ToastProvider>
  )
}
