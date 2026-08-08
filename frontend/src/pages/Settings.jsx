import { useEffect, useState } from 'react'
import {
  BellRing,
  BrainCircuit,
  CalendarCheck2,
  CheckCircle2,
  Link2,
  Link2Off,
  Mail,
  Send,
  XCircle,
} from 'lucide-react'

import { api } from '../api'
import { Card, ErrorNote, SectionTitle, Skeleton, useFetch, useToast } from '../components/ui'

export default function Settings() {
  const { data, error, loading, reload } = useFetch(() => api.getSettings(), [])
  const [email, setEmail] = useState('')
  const [timezone, setTimezone] = useState('')
  const [seeded, setSeeded] = useState(false)
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const toast = useToast()

  // Seed the form once. Re-seeding on every refetch (which the Google OAuth
  // callback triggers) would silently discard whatever the user was typing.
  useEffect(() => {
    if (data && !seeded) {
      setEmail(data.reminder_email ?? '')
      setTimezone(data.timezone ?? '')
      setSeeded(true)
    }
  }, [data, seeded])

  // The OAuth popup posts back here when it finishes.
  useEffect(() => {
    function onMessage(e) {
      if (e.data?.source !== 'medassist-google') return
      if (e.data.success) toast.success('Google Calendar connected.')
      else toast.error('Google Calendar connection failed.')
      reload()
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [reload, toast])

  async function save() {
    setSaving(true)
    try {
      await api.updateSettings({ reminder_email: email, timezone })
      toast.success('Settings saved.')
      reload()
    } catch (e) {
      toast.error(e.message)
    } finally {
      setSaving(false)
    }
  }

  async function sendTest() {
    setTesting(true)
    try {
      const res = await api.testEmail(email)
      toast.success(`Test email sent to ${res.to}.`)
    } catch (e) {
      toast.error(e.message)
    } finally {
      setTesting(false)
    }
  }

  async function connectGoogle() {
    try {
      const { url } = await api.googleAuthUrl()
      window.open(url, 'medassist-google', 'width=520,height=680')
    } catch (e) {
      toast.error(e.message)
    }
  }

  async function disconnectGoogle() {
    try {
      await api.googleDisconnect()
      toast.success('Google Calendar disconnected.')
      reload()
    } catch (e) {
      toast.error(e.message)
    }
  }

  if (loading && !data) return <Skeleton className="h-96" />
  if (error) return <ErrorNote onRetry={reload}>{error}</ErrorNote>

  return (
    <div className="flex flex-col gap-6 max-w-3xl">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">Settings</h1>
        <p className="text-sm muted mt-1">Reminders, integrations and model configuration.</p>
      </header>

      {/* ── AI model ──────────────────────────────────────────────────── */}
      <Card className="p-5">
        <SectionTitle icon={BrainCircuit} title="AI model" subtitle="Powers the agent system" />
        <StatusRow
          ok={data.llm_provider !== 'none'}
          okText={`${data.llm_provider === 'gemini' ? 'Google Gemini' : 'OpenAI'} · ${data.llm_model}`}
          badText="No model configured"
          hint={
            data.llm_provider === 'none' ? (
              <>
                Add <code>GEMINI_API_KEY</code> to <code>backend/.env</code> and restart the
                server. Free key at{' '}
                <a
                  href="https://aistudio.google.com/apikey"
                  target="_blank"
                  rel="noreferrer"
                  className="underline font-medium"
                >
                  aistudio.google.com/apikey
                </a>
                .
              </>
            ) : (
              'Set in backend/.env. Restart the server after changing it.'
            )
          }
        />
      </Card>

      {/* ── Email reminders ───────────────────────────────────────────── */}
      <Card className="p-5">
        <SectionTitle
          icon={Mail}
          title="Email reminders"
          subtitle="Delivered at each scheduled dose time"
        />
        <StatusRow
          ok={data.email_configured}
          okText="SMTP configured"
          badText="SMTP not configured"
          hint={
            data.email_configured
              ? 'Reminders can be delivered.'
              : 'Add SMTP_USER and SMTP_PASSWORD to backend/.env. For Gmail use an App Password.'
          }
        />

        <div className="flex flex-col gap-3 mt-4">
          <label className="flex flex-col gap-1.5">
            <span className="text-[12.5px] font-medium">Reminder email address</span>
            <input
              className="input"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
            />
          </label>

          <label className="flex flex-col gap-1.5">
            <span className="text-[12.5px] font-medium">Time zone</span>
            <input
              className="input"
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              placeholder="Asia/Kolkata"
            />
            <span className="text-[11px] muted">
              An IANA name — used for calendar events and reminder timing.
            </span>
          </label>

          <div className="flex flex-wrap gap-2">
            <button onClick={save} disabled={saving} className="btn btn-primary">
              {saving ? 'Saving…' : 'Save'}
            </button>
            <button
              onClick={sendTest}
              disabled={testing || !data.email_configured}
              className="btn btn-ghost"
            >
              <Send size={15} />
              {testing ? 'Sending…' : 'Send test email'}
            </button>
          </div>
        </div>
      </Card>

      {/* ── Google Calendar ───────────────────────────────────────────── */}
      <Card className="p-5">
        <SectionTitle
          icon={CalendarCheck2}
          title="Google Calendar"
          subtitle="Recurring events for every dose"
        />
        <StatusRow
          ok={data.google_calendar_connected}
          okText="Connected"
          badText={data.google_configured ? 'Not connected' : 'OAuth not configured'}
          hint={
            data.google_calendar_connected
              ? 'The Medication Agent can add and remove dose events.'
              : data.google_configured
                ? 'Connect your account to let the agents add dose events.'
                : 'Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to backend/.env, or drop client_secret.json into backend/credentials/.'
          }
        />
        <div className="flex flex-wrap gap-2 mt-4">
          {data.google_calendar_connected ? (
            <button onClick={disconnectGoogle} className="btn btn-danger">
              <Link2Off size={15} />
              Disconnect
            </button>
          ) : (
            <button onClick={connectGoogle} disabled={!data.google_configured} className="btn btn-primary">
              <Link2 size={15} />
              Connect Google Calendar
            </button>
          )}
          <a href={api.icsUrl()} className="btn btn-ghost" download>
            Download .ics instead
          </a>
        </div>
        <p className="text-[11.5px] muted mt-3 leading-relaxed">
          No Google account needed for reminders — the .ics export imports into Google Calendar,
          Apple Calendar or Outlook and carries the same recurring alarms.
        </p>
      </Card>

      {/* ── Manual trigger ────────────────────────────────────────────── */}
      <Card className="p-5">
        <SectionTitle
          icon={BellRing}
          title="Reminder worker"
          subtitle="Checks every minute for due doses"
        />
        <button
          onClick={async () => {
            try {
              const res = await api.runReminders()
              toast.success(`Checked. Sent ${res.sent}, failed ${res.failed}.`)
            } catch (e) {
              toast.error(e.message)
            }
          }}
          className="btn btn-ghost"
        >
          Run a check now
        </button>
      </Card>
    </div>
  )
}

function StatusRow({ ok, okText, badText, hint }) {
  return (
    <div
      className={`flex items-start gap-2.5 rounded-xl border px-3.5 py-3 ${
        ok ? 'border-emerald-500/30 bg-emerald-500/8' : 'border-amber-500/30 bg-amber-500/8'
      }`}
    >
      {ok ? (
        <CheckCircle2 size={16} className="text-emerald-600 dark:text-emerald-400 mt-0.5 shrink-0" />
      ) : (
        <XCircle size={16} className="text-amber-600 dark:text-amber-400 mt-0.5 shrink-0" />
      )}
      <div className="min-w-0 text-[13px]">
        <div className="font-medium">{ok ? okText : badText}</div>
        {hint && <div className="muted text-[11.5px] mt-0.5 leading-relaxed">{hint}</div>}
      </div>
    </div>
  )
}
