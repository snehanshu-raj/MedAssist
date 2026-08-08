import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Bell,
  BellOff,
  CalendarDays,
  CalendarCheck,
  CalendarPlus,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Circle,
  Clock,
  Download,
  Pill,
} from 'lucide-react'

import { api } from '../api'
import {
  Card,
  EmptyState,
  ErrorNote,
  Modal,
  SectionTitle,
  Skeleton,
  useFetch,
  useToast,
} from '../components/ui'
import { describeDose, isoDate, prettyDate, prettyTime, scheduleDays, STATUS_TINT } from '../lib/format'

export default function Schedule() {
  const [offset, setOffset] = useState(0)
  const [editing, setEditing] = useState(null)
  const [syncing, setSyncing] = useState(false)
  const toast = useToast()

  async function syncCalendar() {
    setSyncing(true)
    try {
      const r = await api.syncCalendar()
      const bits = []
      if (r.added.length) bits.push(`Added ${r.added.join(', ')}`)
      if (r.skipped.length) bits.push(`${r.skipped.length} already there`)
      if (r.failed.length) bits.push(`${r.failed.length} failed`)
      toast.success(bits.join(' · ') || 'Nothing to add.')
      meds.reload()
    } catch (e) {
      toast.error(e.message)
    } finally {
      setSyncing(false)
    }
  }

  const day = new Date()
  day.setDate(day.getDate() + offset)
  const dayIso = isoDate(day)

  const schedule = useFetch(() => api.getSchedule(dayIso, 1), [dayIso])
  const meds = useFetch(() => api.listMedications(), [])

  async function toggle(slot) {
    try {
      await api.logDose({
        medication_id: slot.medication_id,
        scheduled_date: dayIso,
        scheduled_time: slot.time,
        taken: !slot.taken,
      })
      schedule.reload()
    } catch (e) {
      toast.error(e.message)
    }
  }

  const slots = schedule.data?.[0]?.slots ?? []
  const active = (meds.data ?? []).filter((m) => m.status === 'active')
  const inactive = (meds.data ?? []).filter((m) => m.status !== 'active')

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Schedule</h1>
          <p className="text-sm muted mt-1">Your daily doses, and how reminders are set up.</p>
        </div>
        <div className="flex gap-2">
          <button onClick={syncCalendar} disabled={syncing} className="btn btn-primary">
            <CalendarPlus size={15} />
            {syncing ? 'Adding…' : 'Add all to Google Calendar'}
          </button>
          <a href={api.icsUrl()} className="btn btn-ghost" download>
            <Download size={15} />
            Export .ics
          </a>
        </div>
      </header>

      <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
        {/* ── Day timeline ──────────────────────────────────────────────── */}
        <Card className="p-5">
          <div className="flex items-center justify-between gap-3 mb-4">
            <div className="min-w-0">
              <h2 className="text-[15px] font-semibold tracking-tight">
                {offset === 0 ? 'Today' : offset === 1 ? 'Tomorrow' : offset === -1 ? 'Yesterday' : prettyDate(day, { weekday: 'short' })}
              </h2>
              <p className="text-xs muted mt-0.5">{prettyDate(day, { weekday: 'long' })}</p>
            </div>
            <div className="flex items-center gap-1 shrink-0">
              <button onClick={() => setOffset((o) => o - 1)} className="btn btn-ghost !p-2" aria-label="Previous day">
                <ChevronLeft size={16} />
              </button>
              {offset !== 0 && (
                <button onClick={() => setOffset(0)} className="btn btn-ghost !px-2.5 !py-1.5 !text-xs">
                  Today
                </button>
              )}
              <button onClick={() => setOffset((o) => o + 1)} className="btn btn-ghost !p-2" aria-label="Next day">
                <ChevronRight size={16} />
              </button>
            </div>
          </div>

          {schedule.loading && !schedule.data && <Skeleton className="h-56" />}
          {schedule.error && <ErrorNote onRetry={schedule.reload}>{schedule.error}</ErrorNote>}

          {schedule.data && slots.length === 0 && (
            <EmptyState
              icon={CalendarDays}
              title="No doses scheduled"
              hint={
                active.length
                  ? 'Nothing is due on this day.'
                  : 'Upload a prescription and the Medication Agent will build your schedule.'
              }
              action={
                !active.length && (
                  <Link to="/upload" className="btn btn-primary">
                    Upload a prescription
                  </Link>
                )
              }
            />
          )}

          {slots.length > 0 && <Timeline slots={slots} onToggle={toggle} dayIso={dayIso} />}
        </Card>

        {/* ── Medication list ───────────────────────────────────────────── */}
        <div className="flex flex-col gap-4">
          <Card className="p-4">
            <SectionTitle icon={Pill} title="Active medicines" subtitle={`${active.length} on your plan`} />
            {meds.loading && !meds.data && <Skeleton className="h-40" />}
            <div className="flex flex-col gap-2">
              {active.map((m) => (
                <MedRow key={m.id} med={m} onEdit={() => setEditing(m)} />
              ))}
              {meds.data && active.length === 0 && (
                <p className="text-[13px] muted py-2">No active medicines.</p>
              )}
            </div>
          </Card>

          {inactive.length > 0 && (
            <Card className="p-4">
              <SectionTitle icon={Clock} title="Past medicines" subtitle={`${inactive.length} finished or stopped`} />
              <div className="flex flex-col gap-2">
                {inactive.map((m) => (
                  <MedRow key={m.id} med={m} onEdit={() => setEditing(m)} />
                ))}
              </div>
            </Card>
          )}
        </div>
      </div>

      <EditMedication
        med={editing}
        onClose={() => setEditing(null)}
        onSaved={() => {
          setEditing(null)
          meds.reload()
          schedule.reload()
        }}
      />
    </div>
  )
}

function Timeline({ slots, onToggle, dayIso }) {
  // Group by clock time so a 9 AM row shows every medicine due at 9 AM.
  const groups = slots.reduce((acc, s) => {
    ;(acc[s.time] ??= []).push(s)
    return acc
  }, {})
  const times = Object.keys(groups).sort()

  // "Past" only means anything on today's column. On a future day nothing has
  // happened yet; on a past day every dose is behind us.
  const today = isoDate()
  const nowHHMM =
    dayIso === today ? new Date().toTimeString().slice(0, 5) : dayIso < today ? '24:00' : '00:00'

  return (
    <ol className="flex flex-col">
      {times.map((time, i) => {
        const past = time < nowHHMM
        return (
          <li key={time} className="flex gap-4">
            {/* Rail */}
            <div className="flex flex-col items-center shrink-0 w-20">
              <span className={`text-[12px] font-semibold tabular-nums ${past ? 'muted' : ''}`}>
                {prettyTime(time)}
              </span>
              <span
                className={`mt-1.5 size-2.5 rounded-full ring-4 ${
                  groups[time].every((s) => s.taken)
                    ? 'bg-emerald-500 ring-emerald-500/15'
                    : past
                      ? 'bg-amber-500 ring-amber-500/15'
                      : 'bg-brand-500 ring-brand-500/15'
                }`}
              />
              {i < times.length - 1 && <span className="flex-1 w-px bg-current opacity-15 my-1" />}
            </div>

            {/* Doses */}
            <div className="flex-1 min-w-0 flex flex-col gap-2 pb-4">
              {groups[time].map((slot) => (
                <button
                  key={`${slot.medication_id}-${slot.time}`}
                  onClick={() => onToggle(slot)}
                  className={`w-full flex items-center gap-3 rounded-xl border px-3.5 py-2.5 text-left transition-colors ${
                    slot.taken ? 'bg-emerald-500/8 border-emerald-500/30' : 'hover:bg-slate-500/5'
                  }`}
                >
                  {slot.taken ? (
                    <CheckCircle2 size={17} className="text-emerald-600 dark:text-emerald-400 shrink-0" />
                  ) : (
                    <Circle size={17} className="muted shrink-0" />
                  )}
                  <span className="min-w-0 flex-1">
                    <span className={`text-[13.5px] font-medium block truncate ${slot.taken ? 'line-through opacity-60' : ''}`}>
                      {slot.medication}
                    </span>
                    <span className="text-[11.5px] muted block truncate">
                      {describeDose(slot.dosage, slot.food_relation, slot.instructions)}
                    </span>
                  </span>
                </button>
              ))}
            </div>
          </li>
        )
      })}
    </ol>
  )
}

function MedRow({ med, onEdit }) {
  return (
    <button
      onClick={onEdit}
      className="w-full text-left rounded-xl border px-3.5 py-2.5 hover:bg-slate-500/5 transition-colors"
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-[13px] font-medium truncate">{med.name}</span>
        <span className={`chip shrink-0 ${STATUS_TINT[med.status] ?? ''}`}>{med.status}</span>
      </div>
      <div className="text-[11.5px] muted mt-1 truncate">
        {describeDose(med.dosage, (med.times ?? []).map(prettyTime).join(', '))}
      </div>
      <div className="text-[11px] muted mt-0.5 flex items-center gap-2 flex-wrap">
        <span>{scheduleDays(med.days_of_week)}</span>
        {med.end_date && <span>· until {prettyDate(med.end_date)}</span>}
        {med.email_reminders && (
          <span className="chip bg-brand-500/12 text-brand-700 dark:text-brand-300 !py-0 !text-[9.5px]">
            <Bell size={9} />
            email
          </span>
        )}
        {med.calendar_event_ids?.length > 0 && (
          <span className="chip bg-sky-500/12 text-sky-700 dark:text-sky-300 !py-0 !text-[9.5px]">
            <CalendarPlus size={9} />
            calendar
          </span>
        )}
      </div>
    </button>
  )
}

function EditMedication({ med, onClose, onSaved }) {
  const [times, setTimes] = useState('')
  const [duration, setDuration] = useState('')
  const [status, setStatus] = useState('active')
  const [emailOn, setEmailOn] = useState(false)
  const [onCalendar, setOnCalendar] = useState(false)
  const [calBusy, setCalBusy] = useState(false)
  const [saving, setSaving] = useState(false)
  const toast = useToast()

  // Re-seed every time the modal opens, keyed on the medicine. Seeding only
  // once per id would carry unsaved edits from a previous open back into the
  // form — and straight into the next Save.
  useEffect(() => {
    if (!med) return
    setTimes((med.times ?? []).join(', '))
    setDuration(med.duration_days ?? '')
    setStatus(med.status)
    setEmailOn(!!med.email_reminders)
    setOnCalendar((med.calendar_event_ids ?? []).length > 0)
  }, [med])

  if (!med) return null

  async function toggleCalendar() {
    setCalBusy(true)
    try {
      if (onCalendar) {
        await api.removeFromCalendar(med.id)
        setOnCalendar(false)
        toast.success(`${med.name} removed from Google Calendar.`)
      } else {
        await api.addToCalendar(med.id)
        setOnCalendar(true)
        toast.success(`${med.name} added to Google Calendar.`)
      }
    } catch (e) {
      toast.error(e.message)
    } finally {
      setCalBusy(false)
    }
  }

  async function save() {
    setSaving(true)
    try {
      await api.updateMedication(med.id, {
        times: times.split(',').map((t) => t.trim()).filter(Boolean),
        duration_days: duration === '' ? null : Number(duration),
        status,
        email_reminders: emailOn,
      })
      toast.success(`${med.name} updated.`)
      onSaved()
    } catch (e) {
      toast.error(e.message)
    } finally {
      setSaving(false)
    }
  }

  async function remove() {
    if (!window.confirm(`Delete ${med.name} from your plan?`)) return
    try {
      await api.deleteMedication(med.id)
      toast.success(`${med.name} removed.`)
      onSaved()
    } catch (e) {
      toast.error(e.message)
    }
  }

  return (
    <Modal open onClose={onClose} title={med.name}>
      <div className="flex flex-col gap-4">
        <div className="text-[12.5px] muted">
          {describeDose(med.dosage, med.frequency, med.purpose) || 'No details recorded'}
        </div>

        <label className="flex flex-col gap-1.5">
          <span className="text-[12.5px] font-medium">Dose times</span>
          <input
            className="input"
            value={times}
            onChange={(e) => setTimes(e.target.value)}
            placeholder="08:00, 20:00"
          />
          <span className="text-[11px] muted">Comma-separated. 24-hour or "8am, 8pm" both work.</span>
        </label>

        <label className="flex flex-col gap-1.5">
          <span className="text-[12.5px] font-medium">Course length (days)</span>
          <input
            className="input"
            type="number"
            min="0"
            value={duration}
            onChange={(e) => setDuration(e.target.value)}
            placeholder="Leave empty for ongoing"
          />
        </label>

        <label className="flex flex-col gap-1.5">
          <span className="text-[12.5px] font-medium">Status</span>
          <select className="input" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="active">Active</option>
            <option value="completed">Completed</option>
            <option value="stopped">Stopped</option>
          </select>
        </label>

        <button
          onClick={() => setEmailOn((v) => !v)}
          className={`flex items-center gap-3 rounded-xl border px-3.5 py-3 text-left transition-colors ${
            emailOn ? 'bg-brand-500/8 border-brand-500/30' : 'hover:bg-slate-500/5'
          }`}
        >
          {emailOn ? (
            <Bell size={17} className="text-brand-600 dark:text-brand-300 shrink-0" />
          ) : (
            <BellOff size={17} className="muted shrink-0" />
          )}
          <span className="min-w-0">
            <span className="text-[13px] font-medium block">Email reminders</span>
            <span className="text-[11.5px] muted block">
              {emailOn ? 'On — an email at each dose time' : 'Off'}
            </span>
          </span>
        </button>

        {/* Calendar sync applies immediately — it isn't part of Save, because
            it talks to Google rather than just editing the local record. */}
        <button
          onClick={toggleCalendar}
          disabled={calBusy}
          className={`flex items-center gap-3 rounded-xl border px-3.5 py-3 text-left transition-colors disabled:opacity-50 ${
            onCalendar ? 'bg-sky-500/8 border-sky-500/30' : 'hover:bg-slate-500/5'
          }`}
        >
          {onCalendar ? (
            <CalendarCheck size={17} className="text-sky-600 dark:text-sky-300 shrink-0" />
          ) : (
            <CalendarPlus size={17} className="muted shrink-0" />
          )}
          <span className="min-w-0">
            <span className="text-[13px] font-medium block">Google Calendar</span>
            <span className="text-[11.5px] muted block">
              {calBusy
                ? 'Talking to Google…'
                : onCalendar
                  ? 'Events created — tap to remove them'
                  : 'Not on your calendar — tap to add'}
            </span>
          </span>
        </button>

        <div className="flex gap-2 pt-1">
          <button onClick={save} disabled={saving} className="btn btn-primary flex-1">
            {saving ? 'Saving…' : 'Save changes'}
          </button>
          <button onClick={remove} className="btn btn-danger">
            Delete
          </button>
        </div>
      </div>
    </Modal>
  )
}
