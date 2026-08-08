import { useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Download, FileHeart, Mail, NotebookPen, Plus, Trash2 } from 'lucide-react'

import { api } from '../api'
import { Card, EmptyState, ErrorNote, SectionTitle, Skeleton, useFetch, useToast } from '../components/ui'
import { prettyDate } from '../lib/format'

export default function Report() {
  const { data, error, loading, reload } = useFetch(() => api.report(), [])
  const notes = useFetch(() => api.listNotes(), [])
  const [emailing, setEmailing] = useState(false)
  const toast = useToast()

  async function emailIt() {
    setEmailing(true)
    try {
      const res = await api.emailReport()
      toast.success(`Report emailed to ${res.to}.`)
    } catch (e) {
      toast.error(e.message)
    } finally {
      setEmailing(false)
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Doctor visit report</h1>
          <p className="text-sm muted mt-1">
            A concise summary of your medications and history to bring to your next appointment.
          </p>
        </div>
        <div className="flex gap-2">
          <button onClick={emailIt} disabled={emailing} className="btn btn-ghost">
            <Mail size={15} />
            {emailing ? 'Sending…' : 'Email to me'}
          </button>
          <a href={api.reportDownloadUrl()} className="btn btn-primary" download>
            <Download size={15} />
            Download
          </a>
        </div>
      </header>

      <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
        <Card className="p-6 lg:p-8">
          {loading && !data && <Skeleton className="h-96" />}
          {error && <ErrorNote onRetry={reload}>{error}</ErrorNote>}
          {data && (
            <article className="prose-med">
              <Markdown remarkPlugins={[remarkGfm]}>{data.markdown}</Markdown>
            </article>
          )}
        </Card>

        <div className="flex flex-col gap-4">
          {data && (
            <Card className="p-4">
              <SectionTitle icon={FileHeart} title="At a glance" />
              <dl className="flex flex-col gap-2 text-[13px]">
                <Row label="Active medicines" value={data.active_medications.length} />
                <Row label="Past medicines" value={data.completed_medications.length} />
                <Row label="Prescriptions" value={data.prescriptions.length} />
                <Row label="7-day adherence" value={`${data.adherence_7d}%`} />
                <Row label="Symptom notes" value={data.symptom_notes.length} />
              </dl>
            </Card>
          )}

          <SymptomNotes notes={notes} onChanged={reload} />
        </div>
      </div>
    </div>
  )
}

function Row({ label, value }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <dt className="muted">{label}</dt>
      <dd className="font-semibold tabular-nums">{value}</dd>
    </div>
  )
}

function SymptomNotes({ notes, onChanged }) {
  const [text, setText] = useState('')
  const [severity, setSeverity] = useState(3)
  const [saving, setSaving] = useState(false)
  const toast = useToast()

  async function add(e) {
    e.preventDefault()
    if (!text.trim()) return
    setSaving(true)
    try {
      await api.addNote({ note: text.trim(), severity })
      setText('')
      setSeverity(3)
      notes.reload()
      onChanged()
      toast.success('Note added to your report.')
    } catch (err) {
      toast.error(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function remove(id) {
    try {
      await api.deleteNote(id)
      notes.reload()
      onChanged()
    } catch (err) {
      toast.error(err.message)
    }
  }

  return (
    <Card className="p-4">
      <SectionTitle
        icon={NotebookPen}
        title="Symptoms & notes"
        subtitle="Anything you want to raise with your doctor"
      />

      <form onSubmit={add} className="flex flex-col gap-2.5 mb-4">
        <textarea
          rows={2}
          className="input resize-none"
          placeholder="e.g. mild nausea after the morning dose"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <div className="flex items-center gap-2">
          <label className="flex items-center gap-2 flex-1 min-w-0">
            <span className="text-[11.5px] muted whitespace-nowrap">Severity</span>
            <input
              type="range"
              min="1"
              max="5"
              value={severity}
              onChange={(e) => setSeverity(Number(e.target.value))}
              className="flex-1 accent-brand-600 min-w-0"
            />
            <span className="text-[12px] font-semibold tabular-nums w-6 text-center">{severity}</span>
          </label>
          <button type="submit" disabled={saving || !text.trim()} className="btn btn-primary !py-1.5 !px-2.5">
            <Plus size={14} />
            Add
          </button>
        </div>
      </form>

      {notes.loading && !notes.data && <Skeleton className="h-20" />}
      {notes.data?.length === 0 && (
        <EmptyState title="No notes yet" hint="Symptoms you log here appear in the report." />
      )}
      <ul className="flex flex-col gap-2">
        {(notes.data ?? []).map((n) => (
          <li key={n.id} className="rounded-xl border px-3 py-2.5 flex items-start gap-2">
            <div className="min-w-0 flex-1">
              <p className="text-[12.5px] leading-snug break-words">{n.note}</p>
              <p className="text-[11px] muted mt-1">
                {prettyDate(n.noted_on)} · severity {n.severity}/5
              </p>
            </div>
            <button
              onClick={() => remove(n.id)}
              className="muted hover:text-rose-600 transition-colors shrink-0 p-1"
              aria-label="Delete note"
            >
              <Trash2 size={13} />
            </button>
          </li>
        ))}
      </ul>
    </Card>
  )
}
