import { AnimatePresence, motion } from 'framer-motion'
import { ArrowRight, Bot, Check, FileText, Pill, Sparkles, Wrench } from 'lucide-react'

/**
 * Renders the live ADK agent pipeline: which agent is active, what it handed
 * off to, and which tools it called. This is the multi-agent system made
 * visible instead of hidden behind one opaque answer.
 */

export const AGENT_META = {
  medassist_coordinator: {
    label: 'Coordinator',
    icon: Sparkles,
    tint: 'text-violet-600 dark:text-violet-300',
    bg: 'bg-violet-500/12',
    ring: 'ring-violet-500/30',
  },
  document_agent: {
    label: 'Document Agent',
    icon: FileText,
    tint: 'text-sky-600 dark:text-sky-300',
    bg: 'bg-sky-500/12',
    ring: 'ring-sky-500/30',
  },
  medication_agent: {
    label: 'Medication Agent',
    icon: Pill,
    tint: 'text-brand-600 dark:text-brand-300',
    bg: 'bg-brand-500/12',
    ring: 'ring-brand-500/30',
  },
  assistant_agent: {
    label: 'Assistant Agent',
    icon: Bot,
    tint: 'text-amber-600 dark:text-amber-300',
    bg: 'bg-amber-500/12',
    ring: 'ring-amber-500/30',
  },
}

export function agentMeta(name) {
  return (
    AGENT_META[name] ?? {
      label: (name ?? 'Agent').replace(/_/g, ' '),
      icon: Bot,
      tint: 'text-slate-600 dark:text-slate-300',
      bg: 'bg-slate-500/12',
      ring: 'ring-slate-500/30',
    }
  )
}

/** Small inline pill naming the agent that produced a message. */
export function AgentPill({ name, className = '' }) {
  const { label, icon: Icon, tint, bg } = agentMeta(name)
  return (
    <span className={`chip ${bg} ${tint} ${className}`}>
      <Icon size={11} />
      {label}
    </span>
  )
}

/**
 * The step list. `steps` is the array of trace entries:
 *   { type: 'transfer', name, detail } | { type: 'tool', name, detail }
 */
export function AgentTrace({ steps = [], active = false, compact = false }) {
  if (!steps.length && !active) return null

  return (
    <div className={compact ? '' : 'card p-3.5'}>
      {!compact && (
        <div className="flex items-center gap-1.5 text-[11px] font-semibold muted uppercase tracking-wider mb-2.5">
          <Wrench size={11} />
          Agent pipeline
        </div>
      )}
      <ol className="flex flex-col gap-1.5">
        <AnimatePresence initial={false}>
          {steps.map((step, i) => (
            <motion.li
              key={`${step.type}-${step.name}-${i}`}
              initial={{ opacity: 0, x: -6 }}
              animate={{ opacity: 1, x: 0 }}
              transition={{ duration: 0.22, delay: Math.min(i * 0.02, 0.2) }}
              className="flex items-center gap-2 text-[12.5px]"
            >
              {step.type === 'transfer' ? (
                <TransferStep step={step} />
              ) : (
                <ToolStep step={step} done={i < steps.length - 1 || !active} />
              )}
            </motion.li>
          ))}
        </AnimatePresence>
        {active && (
          <motion.li
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            className="flex items-center gap-2 text-[12.5px] muted"
          >
            <span className="flex gap-1 pl-0.5" aria-hidden>
              {[0, 1, 2].map((d) => (
                <motion.span
                  key={d}
                  className="size-1.5 rounded-full bg-brand-500"
                  animate={{ opacity: [0.25, 1, 0.25] }}
                  transition={{ duration: 1.1, repeat: Infinity, delay: d * 0.18 }}
                />
              ))}
            </span>
            <span>Working…</span>
          </motion.li>
        )}
      </ol>
    </div>
  )
}

function TransferStep({ step }) {
  // detail looks like "Coordinator → Document Agent"
  const [from, to] = (step.detail ?? '').split('→').map((s) => s.trim())
  const target = agentMeta(step.name)
  return (
    <span className="flex items-center gap-1.5 flex-wrap">
      {from && <span className="muted">{from}</span>}
      <ArrowRight size={12} className="muted shrink-0" />
      <span className={`chip ${target.bg} ${target.tint}`}>
        <target.icon size={11} />
        {to || target.label}
      </span>
    </span>
  )
}

function ToolStep({ step, done }) {
  return (
    <span className="flex items-center gap-2 muted">
      <span
        className={`grid place-items-center size-4 rounded-full shrink-0 ${
          done ? 'bg-emerald-500/18 text-emerald-600 dark:text-emerald-400' : 'bg-slate-500/15'
        }`}
      >
        {done ? <Check size={10} strokeWidth={3} /> : <Wrench size={9} />}
      </span>
      <span className="truncate">{step.detail || step.name}</span>
    </span>
  )
}

/**
 * Static diagram of the agent team, shown on the Chat page so the architecture
 * is legible at a glance.
 */
export function AgentTeamDiagram({ agents = [], activeAgent }) {
  const specialists = agents.filter((a) => a.name !== 'medassist_coordinator')
  const root = agents.find((a) => a.name === 'medassist_coordinator')

  return (
    <div className="flex flex-col gap-2">
      {root && <AgentNode agent={root} active={activeAgent === root.name} isRoot />}
      {specialists.length > 0 && (
        <div className="pl-4 ml-3 border-l-2 border-dashed flex flex-col gap-2 pt-1">
          {specialists.map((a) => (
            <AgentNode key={a.name} agent={a} active={activeAgent === a.name} />
          ))}
        </div>
      )}
    </div>
  )
}

function AgentNode({ agent, active, isRoot }) {
  const meta = agentMeta(agent.name)
  return (
    <motion.div
      animate={active ? { scale: [1, 1.02, 1] } : {}}
      transition={{ duration: 0.4 }}
      className={`flex items-start gap-2.5 rounded-xl px-2.5 py-2 transition-colors ${
        active ? `${meta.bg} ring-1 ${meta.ring}` : ''
      }`}
    >
      <span className={`grid place-items-center size-7 rounded-lg shrink-0 ${meta.bg} ${meta.tint}`}>
        <meta.icon size={14} />
      </span>
      <div className="min-w-0">
        <div className="text-[12.5px] font-medium flex items-center gap-1.5">
          {meta.label}
          {isRoot && <span className="chip bg-slate-500/12 muted !text-[9px] !py-0">ROOT</span>}
        </div>
        <div className="text-[11px] muted leading-snug">{agent.description}</div>
      </div>
    </motion.div>
  )
}
