import { Link } from 'react-router-dom'
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import {
  AlarmClock,
  CalendarClock,
  CheckCircle2,
  Circle,
  FileText,
  Pill,
  TrendingUp,
  Upload as UploadIcon,
} from 'lucide-react'
import { useState } from 'react'

import { api } from '../api'
import { Card, EmptyState, ErrorNote, Meter, SectionTitle, Skeleton, useFetch, useToast } from '../components/ui'
import { describeDose, isoDate, prettyDate, prettyTime, relativeTime, STATUS_TINT } from '../lib/format'

export default function Dashboard() {
  const { data, error, loading, reload } = useFetch(() => api.dashboard(), [])
  const toast = useToast()
  const [busy, setBusy] = useState(null)

  async function toggleDose(slot) {
    setBusy(`${slot.medication_id}-${slot.time}`)
    try {
      await api.logDose({
        medication_id: slot.medication_id,
        scheduled_date: isoDate(),
        scheduled_time: slot.time,
        taken: !slot.taken,
      })
      reload()
    } catch (e) {
      toast.error(e.message)
    } finally {
      setBusy(null)
    }
  }

  // Only skeleton the very first load — a background refresh after checking
  // off a dose must not blank the page the user is looking at.
  if (loading && !data) return <DashboardSkeleton />
  if (error) return <ErrorNote onRetry={reload}>{error}</ErrorNote>
  if (!data) return null

  const d = data
  const hasData = d.total_prescriptions > 0

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">{greeting()}</h1>
          <p className="text-sm muted mt-1">
            {hasData
              ? `${d.doses_taken_today} of ${d.doses_today} doses taken today.`
              : 'Upload your first prescription to get started.'}
          </p>
        </div>
        <Link to="/upload" className="btn btn-primary">
          <UploadIcon size={15} />
          Upload prescription
        </Link>
      </header>

      {!hasData ? (
        <Card>
          <EmptyState
            icon={FileText}
            title="No prescriptions yet"
            hint="Upload a photo or PDF of a prescription. The Document Agent reads it, the Medication Agent builds your schedule, and the Assistant answers questions about it."
            action={
              <Link to="/upload" className="btn btn-primary">
                <UploadIcon size={15} />
                Upload your first prescription
              </Link>
            }
          />
        </Card>
      ) : (
        <>
          {/* ── Stat tiles ─────────────────────────────────────────────── */}
          <div className="grid gap-4 grid-cols-2 lg:grid-cols-4">
            <StatTile
              icon={Pill}
              label="Active medicines"
              value={d.active_medications}
              tint="text-brand-600 dark:text-brand-300 bg-brand-500/12"
            />
            <StatTile
              icon={CheckCircle2}
              label="Doses today"
              value={`${d.doses_taken_today}/${d.doses_today}`}
              tint="text-emerald-600 dark:text-emerald-300 bg-emerald-500/12"
              meter={d.doses_today ? (d.doses_taken_today / d.doses_today) * 100 : 0}
            />
            <StatTile
              icon={TrendingUp}
              label="7-day adherence"
              value={`${d.adherence_7d}%`}
              tint="text-violet-600 dark:text-violet-300 bg-violet-500/12"
              meter={d.adherence_7d}
            />
            <StatTile
              icon={FileText}
              label="Prescriptions"
              value={d.total_prescriptions}
              tint="text-sky-600 dark:text-sky-300 bg-sky-500/12"
            />
          </div>

          <div className="grid gap-6 lg:grid-cols-3">
            {/* ── Today's schedule ────────────────────────────────────── */}
            <Card className="p-5 lg:col-span-2">
              <SectionTitle
                icon={CalendarClock}
                title="Today's schedule"
                subtitle={prettyDate(new Date(), { weekday: 'long' })}
                action={
                  <Link to="/schedule" className="btn btn-ghost !py-1.5 !px-2.5 !text-xs">
                    Full schedule
                  </Link>
                }
              />
              {d.next_dose && (
                <div className="flex items-center gap-3 rounded-xl bg-brand-500/8 border border-brand-500/25 px-3.5 py-2.5 mb-4">
                  <AlarmClock size={16} className="text-brand-600 dark:text-brand-300 shrink-0" />
                  <div className="text-[13px] min-w-0">
                    <span className="font-semibold">Next: {d.next_dose.medication}</span>
                    <span className="muted"> at {prettyTime(d.next_dose.time)}</span>
                    {d.next_dose.food_relation && (
                      <span className="muted"> · {d.next_dose.food_relation}</span>
                    )}
                  </div>
                </div>
              )}
              <TodayList toggleDose={toggleDose} busy={busy} />
            </Card>

            {/* ── Adherence chart ─────────────────────────────────────── */}
            <Card className="p-5">
              <SectionTitle icon={TrendingUp} title="Adherence" subtitle="Last 7 days" />
              <AdherenceChart series={d.adherence_series} />
            </Card>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            {/* ── Ending soon ─────────────────────────────────────────── */}
            <Card className="p-5">
              <SectionTitle
                icon={AlarmClock}
                title="Ending soon"
                subtitle="Courses finishing within 5 days"
              />
              {d.ending_soon.length === 0 ? (
                <p className="text-[13px] muted py-3">Nothing ending in the next few days.</p>
              ) : (
                <ul className="flex flex-col gap-2">
                  {d.ending_soon.map((m) => (
                    <li
                      key={m.id}
                      className="flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5"
                    >
                      <div className="min-w-0">
                        <div className="text-[13.5px] font-medium truncate">{m.name}</div>
                        <div className="text-[11.5px] muted">{m.dosage}</div>
                      </div>
                      <span className="chip bg-amber-500/12 text-amber-700 dark:text-amber-300 shrink-0">
                        ends {prettyDate(m.end_date, { year: undefined })}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>

            {/* ── Recent uploads ──────────────────────────────────────── */}
            <Card className="p-5">
              <SectionTitle
                icon={FileText}
                title="Recent uploads"
                action={
                  <Link to="/prescriptions" className="btn btn-ghost !py-1.5 !px-2.5 !text-xs">
                    View all
                  </Link>
                }
              />
              <ul className="flex flex-col gap-2">
                {d.recent_uploads.map((p) => (
                  <li key={p.id}>
                    <Link
                      to={`/prescriptions/${p.id}`}
                      className="flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 hover:bg-slate-500/5 transition-colors"
                    >
                      <div className="min-w-0">
                        <div className="text-[13.5px] font-medium truncate">
                          {p.doctor_name || p.filename}
                        </div>
                        <div className="text-[11.5px] muted">
                          {p.medications?.length ?? 0} medicine(s) ·{' '}
                          {relativeTime(p.uploaded_at)}
                        </div>
                      </div>
                      <span className={`chip shrink-0 ${STATUS_TINT[p.status] ?? ''}`}>
                        {p.status}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            </Card>
          </div>
        </>
      )}
    </div>
  )
}

/* ── Today's dose list (own fetch so check-offs refresh instantly) ────────── */

function TodayList({ toggleDose, busy }) {
  const { data, error, loading, reload } = useFetch(() => api.getSchedule(isoDate(), 1), [])

  if (loading && !data) return <Skeleton className="h-32" />
  if (error) return <ErrorNote onRetry={reload}>{error}</ErrorNote>

  const slots = data?.[0]?.slots ?? []
  if (!slots.length) {
    return <p className="text-[13px] muted py-3">No doses scheduled for today.</p>
  }

  return (
    <ul className="flex flex-col gap-1.5">
      {slots.map((slot) => {
        const key = `${slot.medication_id}-${slot.time}`
        return (
          <li key={key}>
            <button
              onClick={async () => {
                await toggleDose(slot)
                reload()
              }}
              disabled={busy === key}
              className={`w-full flex items-center gap-3 rounded-xl border px-3.5 py-2.5 text-left transition-colors ${
                slot.taken
                  ? 'bg-emerald-500/8 border-emerald-500/30'
                  : 'hover:bg-slate-500/5'
              } disabled:opacity-50`}
            >
              {slot.taken ? (
                <CheckCircle2 size={17} className="text-emerald-600 dark:text-emerald-400 shrink-0" />
              ) : (
                <Circle size={17} className="muted shrink-0" />
              )}
              <span className="text-[12.5px] font-semibold tabular-nums w-[4.5rem] shrink-0 muted">
                {prettyTime(slot.time)}
              </span>
              <span className="min-w-0 flex-1">
                <span
                  className={`text-[13.5px] font-medium block truncate ${
                    slot.taken ? 'line-through opacity-60' : ''
                  }`}
                >
                  {slot.medication}
                </span>
                <span className="text-[11.5px] muted block truncate">
                  {describeDose(slot.dosage, slot.food_relation)}
                </span>
              </span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}

/* ── Pieces ──────────────────────────────────────────────────────────────── */

function StatTile({ icon: Icon, label, value, tint, meter }) {
  return (
    <Card className="p-4">
      <div className="flex items-start justify-between gap-2">
        <span className={`grid place-items-center size-9 rounded-xl ${tint}`}>
          <Icon size={17} />
        </span>
      </div>
      <div className="mt-3 text-2xl font-bold tracking-tight tabular-nums">{value}</div>
      <div className="text-[11.5px] muted mt-0.5">{label}</div>
      {meter !== undefined && <Meter value={meter} className="mt-2.5" />}
    </Card>
  )
}

function AdherenceChart({ series = [] }) {
  const data = series.map((s) => ({ ...s, value: s.pct ?? 0 }))
  const hasAny = series.some((s) => s.scheduled > 0)

  if (!hasAny) {
    return (
      <p className="text-[13px] muted py-8 text-center">
        No doses scheduled in the last week yet.
      </p>
    )
  }

  return (
    <div className="h-44 -ml-2">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <defs>
            <linearGradient id="adherenceFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#14b8a6" stopOpacity={0.35} />
              <stop offset="100%" stopColor="#14b8a6" stopOpacity={0.02} />
            </linearGradient>
          </defs>
          <CartesianGrid strokeDasharray="3 3" stroke="currentColor" opacity={0.12} vertical={false} />
          <XAxis
            dataKey="label"
            tick={{ fontSize: 11, fill: 'currentColor', opacity: 0.6 }}
            axisLine={false}
            tickLine={false}
          />
          <YAxis
            domain={[0, 100]}
            ticks={[0, 50, 100]}
            tick={{ fontSize: 11, fill: 'currentColor', opacity: 0.6 }}
            axisLine={false}
            tickLine={false}
            width={32}
            unit="%"
          />
          <Tooltip
            contentStyle={{
              background: 'var(--surface-raised)',
              border: '1px solid var(--border)',
              borderRadius: 12,
              fontSize: 12,
              color: 'var(--text)',
            }}
            formatter={(v, _n, item) => [
              `${item.payload.taken}/${item.payload.scheduled} doses (${v}%)`,
              'Taken',
            ]}
          />
          <Area
            type="monotone"
            dataKey="value"
            stroke="#0d9488"
            strokeWidth={2.2}
            fill="url(#adherenceFill)"
            dot={{ r: 3, fill: '#0d9488', strokeWidth: 0 }}
            activeDot={{ r: 5 }}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  )
}

function DashboardSkeleton() {
  return (
    <div className="flex flex-col gap-6">
      <Skeleton className="h-12 w-72" />
      <div className="grid gap-4 grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-28" />
        ))}
      </div>
      <div className="grid gap-6 lg:grid-cols-3">
        <Skeleton className="h-72 lg:col-span-2" />
        <Skeleton className="h-72" />
      </div>
    </div>
  )
}

function greeting() {
  const h = new Date().getHours()
  if (h < 12) return 'Good morning'
  if (h < 18) return 'Good afternoon'
  return 'Good evening'
}
