import { useState, ChangeEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { useMutation } from '@tanstack/react-query'
import { AlertTriangle, Send, Code2 } from 'lucide-react'
import { alertsApi, ManualAlertInput, Alert } from '../api/alerts'
import toast from 'react-hot-toast'

type Mode = 'manual' | 'bigpanda'

export default function AlertInputPage() {
  const navigate = useNavigate()
  const [mode, setMode] = useState<Mode>('manual')
  const [form, setForm] = useState<ManualAlertInput>({
    title: '',
    description: '',
    severity: 'medium',
    affected_service: '',
    affected_environment: '',
    additional_context: '',
  })
  const [bigPandaJson, setBigPandaJson] = useState('')
  const [jsonError, setJsonError] = useState('')

  const manualMutation = useMutation({
    mutationFn: alertsApi.createManual,
    onSuccess: (alert: Alert) => {
      toast.success('Alert submitted — starting triage')
      navigate(`/alerts/${alert.id}/processing`)
    },
  })

  const bigPandaMutation = useMutation({
    mutationFn: alertsApi.createBigPanda,
    onSuccess: (alert: Alert) => {
      toast.success('BigPanda alert submitted — starting triage')
      navigate(`/alerts/${alert.id}/processing`)
    },
  })

  const handleManualSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    manualMutation.mutate(form)
  }

  const handleBigPandaSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    setJsonError('')
    try {
      const parsed = JSON.parse(bigPandaJson)
      bigPandaMutation.mutate(parsed)
    } catch {
      setJsonError('Invalid JSON — please check your BigPanda alert payload')
    }
  }

  return (
    <div className="max-w-3xl mx-auto p-8">
      <div className="mb-8">
        <h1 className="text-2xl font-bold text-main flex items-center gap-3">
          <AlertTriangle className="text-yellow-400" size={28} />
          Submit Alert
        </h1>
        <p className="text-dim mt-1">
          Submit a new alert for AI-powered triage and automated resolution
        </p>
      </div>

      {/* Mode switcher */}
      <div className="flex gap-2 mb-6 p-1 bg-surface rounded-lg border border-dim w-fit">
        <button
          onClick={() => setMode('manual')}
          className={`px-4 py-2 rounded-md text-sm font-medium transition-colors ${
            mode === 'manual' ? 'bg-blue-600 text-white' : 'text-dim hover:text-main'
          }`}
        >
          Manual Input
        </button>
        <button
          onClick={() => setMode('bigpanda')}
          className={`px-4 py-2 rounded-md text-sm font-medium transition-colors ${
            mode === 'bigpanda' ? 'bg-blue-600 text-white' : 'text-dim hover:text-main'
          }`}
        >
          <Code2 size={14} className="inline mr-1.5" />
          BigPanda JSON
        </button>
      </div>

      {mode === 'manual' ? (
        <form onSubmit={handleManualSubmit} className="card space-y-5">
          <div>
            <label className="label">Alert Title *</label>
            <input
              type="text"
              required
              minLength={5}
              className="input"
              placeholder="e.g. High CPU usage on production API servers"
              value={form.title}
              onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
            />
          </div>

          <div>
            <label className="label">Description *</label>
            <textarea
              required
              minLength={10}
              rows={5}
              className="input resize-none"
              placeholder="Describe what's happening, when it started, any error messages..."
              value={form.description}
              onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
            />
          </div>

          <div className="grid grid-cols-3 gap-4">
            <div>
              <label className="label">Severity</label>
              <select
                className="input"
                value={form.severity}
                onChange={(e) =>
                  setForm((f) => ({
                    ...f,
                    severity: e.target.value as ManualAlertInput['severity'],
                  }))
                }
              >
                <option value="critical">Critical</option>
                <option value="high">High</option>
                <option value="medium">Medium</option>
                <option value="low">Low</option>
              </select>
            </div>
            <div>
              <label className="label">Affected Service</label>
              <input
                type="text"
                className="input"
                placeholder="api-gateway"
                value={form.affected_service || ''}
                onChange={(e) => setForm((f) => ({ ...f, affected_service: e.target.value }))}
              />
            </div>
            <div>
              <label className="label">Environment</label>
              <select
                className="input"
                value={form.affected_environment || ''}
                onChange={(e) =>
                  setForm((f) => ({ ...f, affected_environment: e.target.value }))
                }
              >
                <option value="">Unknown</option>
                <option value="production">Production</option>
                <option value="staging">Staging</option>
                <option value="dev">Dev</option>
              </select>
            </div>
          </div>

          <div>
            <label className="label">
              Additional Context
              <span className="ml-2 text-xs font-normal text-faint">Optional — paste articles, runbook links, log excerpts, or any extra details</span>
            </label>
            <textarea
              rows={5}
              className="input resize-y"
              placeholder="Paste relevant articles, runbook URLs, recent change logs, error traces, or any extra context that might help the AI analyse this alert more accurately..."
              value={form.additional_context || ''}
              onChange={(e: ChangeEvent<HTMLTextAreaElement>) => setForm((f: ManualAlertInput) => ({ ...f, additional_context: e.target.value }))}
            />
          </div>

          <button
            type="submit"
            disabled={manualMutation.isPending}
            className="btn-primary w-full"
          >
            <Send size={16} />
            {manualMutation.isPending ? 'Submitting...' : 'Submit Alert for Triage'}
          </button>
        </form>
      ) : (
        <form onSubmit={handleBigPandaSubmit} className="card space-y-5">
          <div>
            <label className="label">BigPanda Alert JSON</label>
            <p className="text-xs text-faint mb-3">
              Paste the raw JSON payload from BigPanda. The system will parse and enrich it
              automatically.
            </p>
            <textarea
              required
              rows={16}
              className="input resize-none font-mono"
              placeholder={'{\n  "id": "abc123",\n  "status": "critical",\n  "service": "api-gateway",\n  "host": "prod-api-01",\n  "check": "High CPU Usage",\n  "description": "CPU usage exceeded 95% threshold",\n  "environment": "production"\n}'}
              value={bigPandaJson}
              onChange={(e) => {
                setBigPandaJson(e.target.value)
                setJsonError('')
              }}
            />
            {jsonError && <p className="text-red-400 text-sm mt-1.5">{jsonError}</p>}
          </div>

          <button
            type="submit"
            disabled={bigPandaMutation.isPending}
            className="btn-primary w-full"
          >
            <Send size={16} />
            {bigPandaMutation.isPending ? 'Submitting...' : 'Parse & Submit Alert'}
          </button>
        </form>
      )}
    </div>
  )
}
