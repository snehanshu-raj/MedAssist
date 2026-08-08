const BASE = '/api'

async function request(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, {
    headers: options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' },
    ...options,
  })
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try {
      const body = await res.json()
      if (body?.detail) detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* non-JSON error body — keep the status line */
    }
    throw new Error(detail)
  }
  if (res.status === 204) return null
  const type = res.headers.get('content-type') || ''
  return type.includes('application/json') ? res.json() : res.text()
}

/**
 * Consume a server-sent event stream, invoking `onEvent` per message.
 * Uses fetch (not EventSource) so we get proper error surfacing and can POST.
 */
async function streamSSE(path, onEvent, { signal } = {}) {
  const res = await fetch(`${BASE}${path}`, { signal, headers: { Accept: 'text/event-stream' } })
  if (!res.ok || !res.body) {
    let detail = `${res.status} ${res.statusText}`
    try {
      const body = await res.json()
      if (body?.detail) detail = body.detail
    } catch {
      /* keep status line */
    }
    throw new Error(detail)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })

    // SSE frames are separated by a blank line.
    const frames = buffer.split('\n\n')
    buffer = frames.pop() ?? ''
    for (const frame of frames) {
      const line = frame.split('\n').find((l) => l.startsWith('data:'))
      if (!line) continue
      try {
        onEvent(JSON.parse(line.slice(5).trim()))
      } catch {
        /* ignore malformed frame */
      }
    }
  }
}

export const api = {
  health: () => request('/health'),

  // Prescriptions
  listPrescriptions: () => request('/prescriptions'),
  getPrescription: (id) => request(`/prescriptions/${id}`),
  deletePrescription: (id) => request(`/prescriptions/${id}`, { method: 'DELETE' }),
  fileUrl: (id) => `${BASE}/prescriptions/${id}/file`,
  previewUrl: (id, width = 900) => `${BASE}/prescriptions/${id}/preview?width=${width}`,
  uploadPrescription: (file) => {
    const form = new FormData()
    form.append('file', file)
    return request('/prescriptions/upload', { method: 'POST', body: form })
  },
  processPrescription: (id, onEvent, opts) =>
    streamSSE(`/prescriptions/${id}/process`, onEvent, opts),

  // Medications & schedule
  listMedications: (status) => request(`/medications${status ? `?status=${status}` : ''}`),
  updateMedication: (id, patch) =>
    request(`/medications/${id}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  deleteMedication: (id) => request(`/medications/${id}`, { method: 'DELETE' }),
  getSchedule: (start, days = 1) =>
    request(`/schedule?${new URLSearchParams({ ...(start ? { start } : {}), days })}`),
  nextDose: () => request('/schedule/next'),
  logDose: (payload) => request('/doses', { method: 'POST', body: JSON.stringify(payload) }),
  icsUrl: () => `${BASE}/schedule/export.ics`,
  syncCalendar: () => request('/calendar/sync', { method: 'POST' }),
  addToCalendar: (id) => request(`/medications/${id}/calendar`, { method: 'POST' }),
  removeFromCalendar: (id) => request(`/medications/${id}/calendar`, { method: 'DELETE' }),

  // Dashboard & records
  dashboard: () => request('/dashboard'),
  timeline: () => request('/timeline'),

  // Chat
  agents: () => request('/chat/agents'),
  chatHistory: (sessionId = 'default') => request(`/chat/history?session_id=${sessionId}`),
  clearChat: (sessionId = 'default') =>
    request(`/chat/history?session_id=${sessionId}`, { method: 'DELETE' }),
  chatStream: (message, sessionId, onEvent, opts = {}) => {
    const params = { message, session_id: sessionId }
    // Attaching a stored prescription makes the agents read it in-conversation.
    if (opts.prescriptionId != null) params.prescription_id = opts.prescriptionId
    return streamSSE(`/chat/stream?${new URLSearchParams(params)}`, onEvent, opts)
  },

  // Reports & notes
  report: () => request('/report'),
  reportDownloadUrl: () => `${BASE}/report/download`,
  emailReport: (email) =>
    request('/report/email', { method: 'POST', body: JSON.stringify({ email }) }),
  listNotes: () => request('/notes'),
  addNote: (payload) => request('/notes', { method: 'POST', body: JSON.stringify(payload) }),
  deleteNote: (id) => request(`/notes/${id}`, { method: 'DELETE' }),

  // Settings & integrations
  getSettings: () => request('/settings'),
  updateSettings: (patch) => request('/settings', { method: 'PUT', body: JSON.stringify(patch) }),
  testEmail: (email) =>
    request('/settings/test-email', { method: 'POST', body: JSON.stringify({ email }) }),
  runReminders: () => request('/reminders/run-now', { method: 'POST' }),
  googleStatus: () => request('/google/status'),
  googleAuthUrl: () => request('/google/auth-url'),
  googleDisconnect: () => request('/google/disconnect', { method: 'POST' }),
}
