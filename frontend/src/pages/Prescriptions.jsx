import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import {
  Building2,
  History,
  FileText,
  Pill,
  Stethoscope,
  Trash2,
  Upload as UploadIcon,
  User,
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
import { describeDose, prettyDate, prettyTime, relativeTime, scheduleDays, STATUS_TINT } from '../lib/format'

export default function Prescriptions() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { data, error, loading, reload } = useFetch(() => api.listPrescriptions(), [])
  const [openId, setOpenId] = useState(id ? Number(id) : null)
  const toast = useToast()

  useEffect(() => setOpenId(id ? Number(id) : null), [id])

  async function remove(pid) {
    if (!window.confirm('Delete this prescription and all of its medicines?')) return
    try {
      await api.deletePrescription(pid)
      toast.success('Prescription deleted.')
      // Leave the /prescriptions/:id route too, or the effect on `id` would
      // immediately reopen the modal for a row that no longer exists.
      navigate('/prescriptions', { replace: true })
      reload()
    } catch (e) {
      toast.error(e.message)
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Prescriptions</h1>
          <p className="text-sm muted mt-1">Every document you've uploaded, with what was read from it.</p>
        </div>
        <Link to="/upload" className="btn btn-primary">
          <UploadIcon size={15} />
          Upload
        </Link>
      </header>

      {loading && !data && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-44" />
          ))}
        </div>
      )}
      {error && <ErrorNote onRetry={reload}>{error}</ErrorNote>}

      {data && data.length === 0 && (
        <Card>
          <EmptyState
            icon={FileText}
            title="No prescriptions yet"
            hint="Upload a photo or PDF and the agents will read it for you."
            action={
              <Link to="/upload" className="btn btn-primary">
                <UploadIcon size={15} />
                Upload a prescription
              </Link>
            }
          />
        </Card>
      )}

      {data && data.length > 0 && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {data.map((p) => (
            <button
              key={p.id}
              onClick={() => navigate(`/prescriptions/${p.id}`)}
              className="card overflow-hidden text-left hover:shadow-md transition-shadow flex flex-col"
            >
              {/* A real thumbnail of the document, not a generic file icon. */}
              <div className="relative h-40 bg-slate-500/8 border-b overflow-hidden shrink-0">
                <Thumbnail id={p.id} alt={p.filename} />
                <span className={`chip absolute top-2.5 right-2.5 backdrop-blur ${STATUS_TINT[p.status] ?? ''}`}>
                  {p.status}
                </span>
              </div>

              <div className="p-4 flex flex-col gap-3 flex-1">
              <div className="min-w-0">
                <div className="font-semibold text-[14px] truncate">
                  {p.doctor_name || p.filename}
                </div>
                <div className="text-[11.5px] muted truncate">
                  {p.hospital || p.diagnosis || 'No clinic recorded'}
                </div>
              </div>

              {p.medications?.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {p.medications.slice(0, 3).map((m) => (
                    <span key={m.id} className="chip bg-slate-500/10">
                      {m.name}
                    </span>
                  ))}
                  {p.medications.length > 3 && (
                    <span className="chip bg-slate-500/10 muted">
                      +{p.medications.length - 3}
                    </span>
                  )}
                </div>
              )}

              {p.error && (
                <p className="text-[11.5px] text-rose-600 dark:text-rose-400 line-clamp-2">{p.error}</p>
              )}

              <div className="text-[11px] muted mt-auto pt-1 border-t">
                {prettyDate(p.prescription_date) !== '—'
                  ? prettyDate(p.prescription_date)
                  : relativeTime(p.uploaded_at)}
                {' · '}
                {p.medications?.length ?? 0} medicine(s)
              </div>
              </div>
            </button>
          ))}
        </div>
      )}

      {data && data.length > 0 && <MedicalTimeline />}

      <DetailModal
        prescriptionId={openId}
        onClose={() => navigate('/prescriptions')}
        onDelete={remove}
      />
    </div>
  )
}

/**
 * Server-rendered page image for any document type. Falls back to an icon if
 * the render fails (corrupt file, exotic format) rather than showing a broken
 * image, which is what the generic file icon looked like before.
 */
function Thumbnail({ id, alt, className = '' }) {
  const [failed, setFailed] = useState(false)

  if (failed) {
    return (
      <div className="absolute inset-0 grid place-items-center muted">
        <FileText size={30} />
      </div>
    )
  }
  return (
    <img
      src={api.previewUrl(id, 600)}
      alt={alt}
      loading="lazy"
      onError={() => setFailed(true)}
      className={`absolute inset-0 w-full h-full object-cover object-top ${className}`}
    />
  )
}

/** Chronological medical history — prescriptions plus course-end milestones. */
function MedicalTimeline() {
  const { data, loading } = useFetch(() => api.timeline(), [])
  const navigate = useNavigate()

  if (loading) return <Skeleton className="h-40" />
  if (!data?.length) return null

  return (
    <Card className="p-5">
      <SectionTitle
        icon={History}
        title="Medical history"
        subtitle="Prescriptions and course milestones, newest first"
      />
      <ol className="flex flex-col">
        {data.map((e, i) => {
          const isRx = e.kind === 'prescription'
          return (
            <li key={`${e.kind}-${e.prescription_id ?? e.medication_id}-${i}`} className="flex gap-4">
              <div className="flex flex-col items-center shrink-0 w-24">
                <span className="text-[11px] muted tabular-nums whitespace-nowrap">
                  {prettyDate(e.date, { year: undefined })}
                </span>
                <span
                  className={`mt-1.5 size-2.5 rounded-full ring-4 ${
                    isRx ? 'bg-brand-500 ring-brand-500/15' : 'bg-slate-400 ring-slate-400/15'
                  }`}
                />
                {i < data.length - 1 && <span className="flex-1 w-px bg-current opacity-15 my-1" />}
              </div>
              <div className="flex-1 min-w-0 pb-4">
                <button
                  onClick={() => isRx && navigate(`/prescriptions/${e.prescription_id}`)}
                  disabled={!isRx}
                  className={`w-full text-left rounded-xl border px-3.5 py-2.5 transition-colors ${
                    isRx ? 'hover:bg-slate-500/5' : 'opacity-75 cursor-default'
                  }`}
                >
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="text-[13px] font-medium truncate">{e.title}</span>
                    {isRx && (
                      <span className={`chip shrink-0 ${STATUS_TINT[e.status] ?? ''}`}>{e.status}</span>
                    )}
                  </div>
                  {e.subtitle && <div className="text-[11.5px] muted truncate mt-0.5">{e.subtitle}</div>}
                  {e.medications?.length > 0 && (
                    <div className="flex flex-wrap gap-1 mt-1.5">
                      {e.medications.map((m) => (
                        <span key={m} className="chip bg-slate-500/10 !text-[10px]">
                          {m}
                        </span>
                      ))}
                    </div>
                  )}
                </button>
              </div>
            </li>
          )
        })}
      </ol>
    </Card>
  )
}

function DetailModal({ prescriptionId, onClose, onDelete }) {
  const { data, error, loading } = useFetch(
    () => (prescriptionId ? api.getPrescription(prescriptionId) : null),
    [prescriptionId],
  )

  if (!prescriptionId) return null

  return (
    <Modal open onClose={onClose} wide title={data?.doctor_name || data?.filename || 'Prescription'}>
      {loading && <Skeleton className="h-64" />}
      {error && <ErrorNote>{error}</ErrorNote>}
      {data && (
        <div className="grid gap-6 lg:grid-cols-2">
          {/* Original document */}
          <div className="flex flex-col gap-3">
            <SectionTitle icon={FileText} title="Original document" />
            {/* Always a server-rendered PNG: browsers won't put a PDF in an
                <img>, and <object> support is inconsistent enough that it
                often showed nothing at all. */}
            <a
              href={api.fileUrl(data.id)}
              target="_blank"
              rel="noreferrer"
              className="block rounded-xl border overflow-hidden bg-slate-500/5 hover:border-brand-500/40 transition-colors"
            >
              <img
                src={api.previewUrl(data.id, 1100)}
                alt={data.filename}
                className="w-full max-h-[30rem] object-contain"
              />
            </a>
            <p className="text-[11px] muted flex items-center justify-between gap-3">
              <span className="truncate">{data.filename}</span>
              <a
                href={api.fileUrl(data.id)}
                target="_blank"
                rel="noreferrer"
                className="underline shrink-0 hover:text-[color:var(--text)]"
              >
                Open original
              </a>
            </p>
          </div>

          {/* Extracted record */}
          <div className="flex flex-col gap-4">
            <div>
              <SectionTitle icon={Stethoscope} title="What the agents read" />
              <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-2 text-[13px]">
                <Field icon={User} label="Doctor" value={data.doctor_name} extra={data.doctor_specialty} />
                <Field icon={Building2} label="Clinic" value={data.hospital} />
                <Field icon={User} label="Patient" value={data.patient_name} />
                <Field label="Date" value={prettyDate(data.prescription_date)} />
                <Field label="Diagnosis" value={data.diagnosis} />
              </dl>
              {data.summary && (
                <p className="text-[12.5px] muted mt-3 leading-relaxed border-l-2 border-brand-500/40 pl-3">
                  {data.summary}
                </p>
              )}
            </div>

            <div>
              <SectionTitle icon={Pill} title={`Medicines (${data.medications.length})`} />
              <div className="flex flex-col gap-2">
                {data.medications.map((m) => (
                  <div key={m.id} className="rounded-xl border px-3.5 py-3">
                    <div className="flex items-baseline justify-between gap-3">
                      <span className="text-[13.5px] font-semibold truncate">{m.name}</span>
                      <span className={`chip shrink-0 ${STATUS_TINT[m.status] ?? ''}`}>
                        {m.status}
                      </span>
                    </div>
                    <div className="text-[12px] muted mt-1.5 flex flex-col gap-0.5">
                      <span>
                        {describeDose(m.dosage, m.frequency, m.duration_text) || '—'}
                      </span>
                      <span>
                        {(m.times ?? []).map(prettyTime).join(', ')} · {scheduleDays(m.days_of_week)}
                        {m.end_date && ` · until ${prettyDate(m.end_date)}`}
                      </span>
                      {m.purpose && <span className="italic">For: {m.purpose}</span>}
                      {m.instructions && <span>{m.instructions}</span>}
                    </div>
                  </div>
                ))}
                {data.medications.length === 0 && (
                  <p className="text-[13px] muted">No medicines were read from this document.</p>
                )}
              </div>
            </div>

            <button onClick={() => onDelete(data.id)} className="btn btn-danger self-start mt-auto">
              <Trash2 size={15} />
              Delete prescription
            </button>
          </div>
        </div>
      )}
    </Modal>
  )
}

function Field({ icon: Icon, label, value, extra }) {
  if (!value || value === '—') return null
  return (
    <>
      <dt className="muted flex items-center gap-1.5 whitespace-nowrap">
        {Icon && <Icon size={13} />}
        {label}
      </dt>
      <dd className="font-medium min-w-0 break-words">
        {value}
        {extra && <span className="muted font-normal"> · {extra}</span>}
      </dd>
    </>
  )
}
