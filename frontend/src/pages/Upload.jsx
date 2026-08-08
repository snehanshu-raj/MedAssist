import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { motion } from 'framer-motion'
import {
  CheckCircle2,
  FileText,
  Image as ImageIcon,
  RefreshCw,
  Sparkles,
  Upload as UploadIcon,
  X,
} from 'lucide-react'

import { api } from '../api'
import { AgentTrace } from '../components/AgentTrace'
import { Card, ErrorNote, SectionTitle, useToast } from '../components/ui'
import { bytes, prettyDate, prettyTime, scheduleDays } from '../lib/format'

const ACCEPT = 'image/jpeg,image/png,image/webp,image/heic,application/pdf'

export default function Upload() {
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const [phase, setPhase] = useState('idle') // idle | working | done | error
  const [steps, setSteps] = useState([])
  const [messages, setMessages] = useState([])
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  const [dragging, setDragging] = useState(false)
  const inputRef = useRef(null)
  const previewRef = useRef(null)
  const uploadedIdRef = useRef(null)  // reuse the stored doc on 'Process again'
  const toast = useToast()
  const navigate = useNavigate()

  const choose = useCallback((f) => {
    if (!f) return
    if (f.size > 20 * 1024 * 1024) {
      setError('That file is larger than 20 MB.')
      return
    }
    setFile(f)
    uploadedIdRef.current = null
    setError(null)
    setSteps([])
    setMessages([])
    setResult(null)
    setPhase('idle')
    setPreview((old) => {
      if (old) URL.revokeObjectURL(old)
      return f.type === 'application/pdf' ? null : URL.createObjectURL(f)
    })
  }, [])

  // Release the last object URL when leaving the page.
  useEffect(() => {
    previewRef.current = preview
  }, [preview])
  useEffect(
    () => () => {
      if (previewRef.current) URL.revokeObjectURL(previewRef.current)
    },
    [],
  )

  function reset() {
    if (preview) URL.revokeObjectURL(preview)
    uploadedIdRef.current = null
    setFile(null)
    setPreview(null)
    setPhase('idle')
    setSteps([])
    setMessages([])
    setResult(null)
    setError(null)
    if (inputRef.current) inputRef.current.value = ''
  }

  async function run() {
    if (!file) return
    setPhase('working')
    setSteps([])
    setMessages([])
    setResult(null) // a re-run must not show the previous attempt's extraction
    setError(null)

    // "Process again" must re-run the agents over the SAME stored document.
    // Re-uploading would create a duplicate prescription and double the doses.
    let prescriptionId = uploadedIdRef.current
    if (prescriptionId == null) {
      try {
        prescriptionId = (await api.uploadPrescription(file)).id
        uploadedIdRef.current = prescriptionId
      } catch (e) {
        setError(e.message)
        setPhase('error')
        return
      }
    }

    // The stream reports failures as events rather than throwing, so track it
    // here instead of relying on state that hasn't flushed yet.
    let failed = false
    let finished = false
    let extracted = null

    try {
      await api.processPrescription(prescriptionId, (ev) => {
        if (ev.type === 'transfer') {
          setSteps((s) => [...s, { type: 'transfer', name: ev.to, detail: ev.label }])
        } else if (ev.type === 'tool') {
          setSteps((s) => [...s, { type: 'tool', name: ev.name, detail: ev.label }])
        } else if (ev.type === 'text') {
          setMessages((m) => [...m, { agent: ev.agent, content: ev.content }])
        } else if (ev.type === 'error') {
          failed = true
          setError(ev.message)
        } else if (ev.type === 'done') {
          finished = true
          extracted = ev.prescription
          setResult(ev.prescription)
        }
      })
    } catch (e) {
      setError(e.message)
      setPhase('error')
      return
    }

    if (failed) {
      setPhase('error')
      return
    }
    if (!finished) {
      // The connection closed before the server signalled completion.
      setError('The connection dropped before processing finished. Try processing again.')
      setPhase('error')
      return
    }

    const count = extracted?.medications?.length ?? 0
    setPhase('done')
    if (count > 0) {
      toast.success(`Extracted ${count} medicine${count === 1 ? '' : 's'}.`)
    } else {
      toast.error('No medicines could be read from that document.')
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">Upload a prescription</h1>
        <p className="text-sm muted mt-1">
          A photo or PDF. The agents read it, extract every medicine, and build your schedule.
        </p>
      </header>

      <div className="grid gap-6 lg:grid-cols-2">
        {/* ── Left: picker + preview ────────────────────────────────────── */}
        <Card className="p-5">
          <SectionTitle icon={FileText} title="Document" subtitle="JPG, PNG, WEBP or PDF · max 20 MB" />

          {!file ? (
            <div
              onDragOver={(e) => {
                e.preventDefault()
                setDragging(true)
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault()
                setDragging(false)
                choose(e.dataTransfer.files?.[0])
              }}
              onClick={() => inputRef.current?.click()}
              className={`grid place-items-center gap-3 rounded-2xl border-2 border-dashed px-6 py-14 cursor-pointer transition-colors ${
                dragging ? 'border-brand-500 bg-brand-500/8' : 'hover:bg-slate-500/5'
              }`}
            >
              <span className="grid place-items-center size-14 rounded-2xl bg-brand-500/12 text-brand-600 dark:text-brand-300">
                <UploadIcon size={24} />
              </span>
              <div className="text-center">
                <p className="text-sm font-medium">Drop your prescription here</p>
                <p className="text-xs muted mt-1">or click to browse</p>
              </div>
            </div>
          ) : (
            <div className="flex flex-col gap-4">
              <div className="flex items-center gap-3 rounded-xl border px-3.5 py-3">
                <span className="grid place-items-center size-10 rounded-xl bg-brand-500/12 text-brand-600 dark:text-brand-300 shrink-0">
                  {file.type === 'application/pdf' ? <FileText size={18} /> : <ImageIcon size={18} />}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="text-[13.5px] font-medium truncate">{file.name}</div>
                  <div className="text-[11.5px] muted">{bytes(file.size)}</div>
                </div>
                {phase !== 'working' && (
                  <button onClick={reset} className="btn btn-ghost !p-1.5" aria-label="Remove">
                    <X size={15} />
                  </button>
                )}
              </div>

              {/* Images preview locally straight away. A PDF can't be shown
                  in an <img>, so once it's on the server we swap to the
                  rendered first page rather than leaving a bare placeholder. */}
              {result ? (
                <div className="rounded-xl border overflow-hidden bg-slate-500/5">
                  <img
                    src={api.previewUrl(result.id, 900)}
                    alt={result.filename}
                    className="w-full max-h-[26rem] object-contain"
                  />
                </div>
              ) : preview ? (
                <div className="rounded-xl border overflow-hidden bg-slate-500/5">
                  <img src={preview} alt="Prescription preview" className="w-full max-h-[26rem] object-contain" />
                </div>
              ) : (
                <div className="rounded-xl border px-4 py-10 text-center">
                  <FileText size={30} className="mx-auto muted mb-2" />
                  <p className="text-[13px] muted">
                    PDF ready. Each page is rendered to an image for the vision model —
                    you'll see it here once it's processed.
                  </p>
                </div>
              )}

              <div className="flex gap-2">
                <button
                  onClick={run}
                  disabled={phase === 'working'}
                  className="btn btn-primary flex-1"
                >
                  {phase === 'working' ? (
                    <>
                      <RefreshCw size={15} className="animate-spin" />
                      Processing…
                    </>
                  ) : phase === 'done' ? (
                    <>
                      <RefreshCw size={15} />
                      Process again
                    </>
                  ) : (
                    <>
                      <Sparkles size={15} />
                      Process with agents
                    </>
                  )}
                </button>
                {phase === 'done' && (
                  <button onClick={reset} className="btn btn-ghost">
                    Upload another
                  </button>
                )}
              </div>
            </div>
          )}

          <input
            ref={inputRef}
            type="file"
            accept={ACCEPT}
            className="hidden"
            onChange={(e) => choose(e.target.files?.[0])}
          />
        </Card>

        {/* ── Right: live agent pipeline ────────────────────────────────── */}
        <Card className="p-5">
          <SectionTitle
            icon={Sparkles}
            title="Agent pipeline"
            subtitle="Live handoffs between the ADK agents"
          />

          {phase === 'idle' && !steps.length && (
            <div className="flex flex-col gap-3 py-2">
              <PipelinePreview />
            </div>
          )}

          {(phase === 'working' || steps.length > 0) && (
            <AgentTrace steps={steps} active={phase === 'working'} compact />
          )}

          {error && (
            <div className="mt-4">
              <ErrorNote>{error}</ErrorNote>
            </div>
          )}

          {messages.map((m, i) => (
            <motion.div
              key={i}
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              className="mt-4 rounded-xl border bg-brand-500/5 px-4 py-3 text-[13px] leading-relaxed whitespace-pre-wrap"
            >
              {m.content}
            </motion.div>
          ))}

          {result?.medications?.length > 0 && (
            <div className="mt-5">
              <div className="flex items-center gap-2 text-[13px] font-semibold mb-3">
                <CheckCircle2 size={15} className="text-emerald-600 dark:text-emerald-400" />
                Extracted {result.medications.length} medicine(s)
              </div>
              <ExtractedList prescription={result} />
              <div className="flex gap-2 mt-4">
                <button onClick={() => navigate('/schedule')} className="btn btn-primary flex-1">
                  View schedule
                </button>
                <Link to={`/prescriptions/${result.id}`} className="btn btn-ghost">
                  Details
                </Link>
              </div>
            </div>
          )}
        </Card>
      </div>
    </div>
  )
}

function ExtractedList({ prescription }) {
  return (
    <div className="flex flex-col gap-2">
      {(prescription.doctor_name || prescription.hospital) && (
        <div className="text-[12px] muted mb-1">
          {[prescription.doctor_name, prescription.hospital, prettyDate(prescription.prescription_date)]
            .filter((x) => x && x !== '—')
            .join(' · ')}
        </div>
      )}
      {prescription.medications.map((m) => (
        <div key={m.id} className="rounded-xl border px-3.5 py-2.5">
          <div className="flex items-baseline justify-between gap-3">
            <span className="text-[13.5px] font-semibold truncate">{m.name}</span>
            <span className="text-[11.5px] muted shrink-0">{m.dosage}</span>
          </div>
          <div className="text-[11.5px] muted mt-1 flex flex-wrap gap-x-2 gap-y-0.5">
            <span>{(m.times ?? []).map(prettyTime).join(', ') || '—'}</span>
            <span>· {scheduleDays(m.days_of_week)}</span>
            {m.end_date && <span>· until {prettyDate(m.end_date)}</span>}
            {m.food_relation && <span>· {m.food_relation}</span>}
          </div>
        </div>
      ))}
    </div>
  )
}

function PipelinePreview() {
  const stages = [
    { label: 'Document Agent', detail: 'Reads the scan, extracts every medicine', tint: 'bg-sky-500/12 text-sky-600 dark:text-sky-300' },
    { label: 'Medication Agent', detail: 'Builds dose times and course end dates', tint: 'bg-brand-500/12 text-brand-600 dark:text-brand-300' },
    { label: 'Assistant Agent', detail: 'Ready to answer questions about it', tint: 'bg-amber-500/12 text-amber-600 dark:text-amber-300' },
  ]
  return (
    <>
      <p className="text-[13px] muted">
        Once you start, the coordinator hands your document to each specialist in turn. You'll see
        every transfer and tool call here as it happens.
      </p>
      <ol className="flex flex-col gap-2 mt-1">
        {stages.map((s, i) => (
          <li key={s.label} className="flex items-start gap-3 rounded-xl border px-3.5 py-2.5 opacity-70">
            <span className={`grid place-items-center size-6 rounded-lg text-[11px] font-bold shrink-0 ${s.tint}`}>
              {i + 1}
            </span>
            <div className="min-w-0">
              <div className="text-[13px] font-medium">{s.label}</div>
              <div className="text-[11.5px] muted">{s.detail}</div>
            </div>
          </li>
        ))}
      </ol>
    </>
  )
}
