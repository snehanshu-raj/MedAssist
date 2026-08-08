import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Eraser, FileText, Image as ImageIcon, Paperclip, Send, Sparkles, User, X } from 'lucide-react'

import { api } from '../api'
import { AgentPill, AgentTeamDiagram, AgentTrace, agentMeta } from '../components/AgentTrace'
import { Card, EmptyState, ErrorNote, SectionTitle, useFetch, useToast } from '../components/ui'

const SESSION = 'default'
const ACCEPT = 'image/jpeg,image/png,image/webp,image/heic,application/pdf'

export default function Chat() {
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [streaming, setStreaming] = useState(false)
  const [liveSteps, setLiveSteps] = useState([])
  const [activeAgent, setActiveAgent] = useState(null)
  const [error, setError] = useState(null)
  const [file, setFile] = useState(null)
  const [dragging, setDragging] = useState(false)
  const scrollRef = useRef(null)
  const inputRef = useRef(null)
  const fileRef = useRef(null)
  const abortRef = useRef(null)
  const toast = useToast()

  const { data: team } = useFetch(() => api.agents(), [])
  const { data: history, loading } = useFetch(() => api.chatHistory(SESSION), [])

  useEffect(() => {
    if (history) setMessages(history.map((m) => ({ ...m, trace: m.trace ?? [] })))
  }, [history])

  useLayoutEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' })
  }, [messages, liveSteps, streaming])

  // Abort an in-flight stream if the user navigates away mid-reply.
  useEffect(() => () => abortRef.current?.abort(), [])

  async function send(text) {
    const message = (text ?? input).trim()
    if (!message || streaming) return

    const attached = file
    setInput('')
    setFile(null)
    if (fileRef.current) fileRef.current.value = ''
    // The composer auto-grows as you type; shrink it back once it's empty.
    if (inputRef.current) inputRef.current.style.height = 'auto'
    setError(null)
    setLiveSteps([])
    setStreaming(true)
    setMessages((m) => [
      ...m,
      { role: 'user', content: message, attachment: attached?.name, id: `u-${Date.now()}` },
    ])

    // The document has to exist server side before the agents can read it.
    let prescriptionId = null
    if (attached) {
      try {
        prescriptionId = (await api.uploadPrescription(attached)).id
      } catch (e) {
        setError(e.message)
        setStreaming(false)
        return
      }
    }

    const steps = []
    let replyAgent = null
    let replyText = ''

    const controller = new AbortController()
    abortRef.current = controller

    try {
      await api.chatStream(message, SESSION, (ev) => {
        if (ev.type === 'transfer') {
          steps.push({ type: 'transfer', name: ev.to, detail: ev.label })
          setLiveSteps([...steps])
          setActiveAgent(ev.to)
        } else if (ev.type === 'tool') {
          steps.push({ type: 'tool', name: ev.name, detail: ev.label })
          setLiveSteps([...steps])
        } else if (ev.type === 'text') {
          replyText = replyText ? `${replyText}\n\n${ev.content}` : ev.content
          replyAgent = ev.agent
        } else if (ev.type === 'error') {
          setError(ev.message)
        }
      }, { signal: controller.signal, prescriptionId })

      if (replyText) {
        setMessages((m) => [
          ...m,
          {
            role: 'assistant',
            content: replyText,
            agent: replyAgent,
            trace: steps,
            id: `a-${Date.now()}`,
          },
        ])
      }
    } catch (e) {
      // An abort is the user navigating away, not a failure worth showing.
      if (e.name !== 'AbortError') setError(e.message)
    } finally {
      abortRef.current = null
      setStreaming(false)
      setLiveSteps([])
      inputRef.current?.focus()
    }
  }

  function pickFile(f) {
    if (!f) return
    if (f.size > 20 * 1024 * 1024) {
      setError('That file is larger than 20 MB.')
      return
    }
    setError(null)
    setFile(f)
    if (!input.trim()) setInput('Please read this prescription and set up my schedule.')
    inputRef.current?.focus()
  }

  async function clear() {
    try {
      await api.clearChat(SESSION)
      setMessages([])
      toast.success('Conversation cleared.')
    } catch (e) {
      toast.error(e.message)
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Assistant</h1>
          <p className="text-sm muted mt-1">
            Ask about your medicines. Requests are routed to the right specialist agent.
          </p>
        </div>
        {messages.length > 0 && (
          <button onClick={clear} className="btn btn-ghost">
            <Eraser size={15} />
            Clear
          </button>
        )}
      </header>

      <div className="grid gap-6 lg:grid-cols-[1fr_18rem]">
        {/* ── Conversation ──────────────────────────────────────────────── */}
        <Card className="flex flex-col overflow-hidden" style={{ height: 'min(72vh, 46rem)' }}>
          <div
            ref={scrollRef}
            onDragOver={(e) => {
              e.preventDefault()
              setDragging(true)
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault()
              setDragging(false)
              pickFile(e.dataTransfer.files?.[0])
            }}
            className={`flex-1 overflow-y-auto p-5 flex flex-col gap-5 transition-colors ${
              dragging ? 'bg-brand-500/8' : ''
            }`}
          >
            {loading ? null : messages.length === 0 ? (
              <EmptyState
                icon={Sparkles}
                title="Ask me anything about your prescriptions"
                hint="Attach a prescription photo and I will read it, build your schedule and set up reminders. Or just ask about medicines you already have."
              />
            ) : (
              messages.map((m) => <Bubble key={m.id ?? `${m.role}-${m.created_at}`} message={m} />)
            )}

            {streaming && (
              <div className="flex gap-3">
                <Avatar agent={activeAgent} />
                <div className="flex-1 min-w-0 pt-1">
                  <AgentTrace steps={liveSteps} active compact />
                </div>
              </div>
            )}

            {error && <ErrorNote>{error}</ErrorNote>}
          </div>

          {/* ── Composer ────────────────────────────────────────────────── */}
          <div className="border-t p-3.5 shrink-0" style={{ background: 'var(--surface)' }}>
            {messages.length === 0 && team?.suggestions && (
              <div className="flex flex-wrap gap-1.5 mb-2.5">
                {team.suggestions.map((s) => (
                  <button
                    key={s}
                    onClick={() => send(s)}
                    disabled={streaming}
                    className="chip bg-slate-500/10 hover:bg-brand-500/12 hover:text-brand-700 dark:hover:text-brand-300 transition-colors disabled:opacity-50 !font-medium"
                  >
                    {s}
                  </button>
                ))}
              </div>
            )}
            {file && (
              <div className="flex items-center gap-2.5 rounded-xl border bg-brand-500/5 px-3 py-2 mb-2.5">
                <span className="grid place-items-center size-8 rounded-lg bg-brand-500/12 text-brand-600 dark:text-brand-300 shrink-0">
                  {file.type === 'application/pdf' ? <FileText size={15} /> : <ImageIcon size={15} />}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="text-[12.5px] font-medium block truncate">{file.name}</span>
                  <span className="text-[11px] muted block">Attached prescription</span>
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setFile(null)
                    if (fileRef.current) fileRef.current.value = ''
                  }}
                  className="muted hover:text-rose-600 transition-colors shrink-0 p-1"
                  aria-label="Remove attachment"
                >
                  <X size={14} />
                </button>
              </div>
            )}
            <form
              onSubmit={(e) => {
                e.preventDefault()
                send()
              }}
              className="flex items-end gap-2"
            >
              <input
                ref={fileRef}
                type="file"
                accept={ACCEPT}
                className="hidden"
                onChange={(e) => pickFile(e.target.files?.[0])}
              />
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                disabled={streaming}
                title="Attach a prescription"
                aria-label="Attach a prescription"
                className="btn btn-ghost !p-2.5 shrink-0"
              >
                <Paperclip size={16} />
              </button>
              <textarea
                ref={inputRef}
                rows={1}
                value={input}
                onChange={(e) => {
                  setInput(e.target.value)
                  e.target.style.height = 'auto'
                  e.target.style.height = `${Math.min(e.target.scrollHeight, 140)}px`
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault()
                    send()
                  }
                }}
                placeholder={file ? 'Add a note, or just send' : 'Ask a question, or attach a prescription'}
                disabled={streaming}
                className="input resize-none max-h-36 leading-relaxed"
              />
              <button
                type="submit"
                disabled={streaming || !input.trim()}
                className="btn btn-primary !p-2.5 shrink-0"
                aria-label="Send"
              >
                <Send size={16} />
              </button>
            </form>
          </div>
        </Card>

        {/* ── Team sidebar ──────────────────────────────────────────────── */}
        <div className="flex flex-col gap-4">
          <Card className="p-4">
            <SectionTitle icon={Sparkles} title="Agent team" subtitle="Google ADK multi-agent" />
            <AgentTeamDiagram agents={team?.agents ?? []} activeAgent={activeAgent} />
          </Card>
          <Card className="p-4">
            <p className="text-[11.5px] muted leading-relaxed">
              Each agent can hand off directly to any other. The coordinator routes your first
              message; after that whichever specialist is handling you can pass you along when the
              topic changes.
            </p>
          </Card>
        </div>
      </div>
    </div>
  )
}

function Bubble({ message }) {
  const isUser = message.role === 'user'

  // History rows record the attachment in the trace; live rows carry it directly.
  const attachedName =
    message.attachment ||
    (message.trace ?? []).find((t) => t.type === 'attachment')?.name

  if (isUser) {
    return (
      <div className="flex gap-3 justify-end">
        <div className="max-w-[85%] flex flex-col items-end gap-1.5">
          {attachedName && (
            <span className="chip bg-brand-500/15 text-brand-700 dark:text-brand-300">
              <Paperclip size={11} />
              {attachedName === 'prescription' ? 'Prescription attached' : attachedName}
            </span>
          )}
          <div className="rounded-2xl rounded-br-md bg-brand-600 text-white px-4 py-2.5 text-[13.5px] leading-relaxed whitespace-pre-wrap">
            {message.content}
          </div>
        </div>
        <span className="grid place-items-center size-8 rounded-xl bg-slate-500/15 shrink-0 mt-0.5">
          <User size={15} />
        </span>
      </div>
    )
  }

  return (
    <div className="flex gap-3">
      <Avatar agent={message.agent} />
      <div className="min-w-0 flex-1">
        {message.agent && <AgentPill name={message.agent} className="mb-1.5" />}
        {message.trace?.length > 0 && (
          <details className="mb-2 group">
            <summary className="text-[11px] muted cursor-pointer select-none hover:text-[color:var(--text)] transition-colors">
              {message.trace.filter((t) => t.type === 'transfer').length} handoff(s) ·{' '}
              {message.trace.filter((t) => t.type === 'tool').length} tool call(s)
            </summary>
            <div className="mt-2 pl-1">
              <AgentTrace steps={message.trace} compact />
            </div>
          </details>
        )}
        <div className="prose-med rounded-2xl rounded-tl-md border px-4 py-3">
          <Markdown remarkPlugins={[remarkGfm]}>{message.content}</Markdown>
        </div>
      </div>
    </div>
  )
}

function Avatar({ agent }) {
  const meta = agentMeta(agent ?? 'medassist_coordinator')
  return (
    <span className={`grid place-items-center size-8 rounded-xl shrink-0 mt-0.5 ${meta.bg} ${meta.tint}`}>
      <meta.icon size={15} />
    </span>
  )
}
