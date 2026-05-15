import { useState, useEffect, ChangeEvent, ReactNode } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  Terminal, Shield, Check, X, Edit2, Save,
  Code2, Settings2, AlertOctagon, ChevronRight,
  Plus, ExternalLink, Download, Clock, CheckCircle2, XCircle, UserCheck,
} from 'lucide-react'
import clsx from 'clsx'
import toast from 'react-hot-toast'
import {
  operatorsApi,
  Operator,
  OperatorUpdate,
  OperatorRequest,
  OperatorRequestCreate,
} from '../api/operators'

// ─── Helpers ──────────────────────────────────────────────────────────────────

interface HumanParamEntry {
  param: string
  prompt: string
}

function humanParamsToEntries(params: string[], prompts: Record<string, string>): HumanParamEntry[] {
  return params.map((p) => ({ param: p, prompt: prompts[p] ?? '' }))
}

function entriesToHumanParams(entries: HumanParamEntry[]): { params: string[]; prompts: Record<string, string> } {
  const params = entries.map((e) => e.param).filter(Boolean)
  const prompts: Record<string, string> = {}
  for (const e of entries) {
    if (e.param) prompts[e.param] = e.prompt
  }
  return { params, prompts }
}

function apiDataToRequestForm(
  data: OperatorRequestCreate & { version?: string; adapter_config?: Record<string, unknown> },
): RequestFormState {
  return {
    name: data.name,
    operator_id: data.operator_id,
    description: data.description,
    justification: data.justification ?? '',
    adapter_type: data.adapter_type,
    airflow_operator_class: data.airflow_operator_class ?? '',
    allowed_environments: (data.allowed_environments ?? []).join(', '),
    requires_approval: data.requires_approval ?? false,
    code_template: data.code_template ?? '',
    parameters_schema: JSON.stringify(data.parameters_schema ?? {}, null, 2),
    output_schema: JSON.stringify(data.output_schema ?? {}, null, 2),
    safety_rules: JSON.stringify(data.safety_rules ?? {}, null, 2),
    constraints: JSON.stringify(data.constraints ?? {}, null, 2),
    human_param_entries: humanParamsToEntries(
      data.human_required_params ?? [],
      (data.human_param_prompts ?? {}) as Record<string, string>,
    ),
  }
}

// ─── Types ────────────────────────────────────────────────────────────────────

interface FormState {
  name: string
  description: string
  code_template: string
  adapter_type: string
  airflow_operator_class: string
  is_active: boolean
  requires_approval: boolean
  allowed_environments: string
  parameters_schema: string
  output_schema: string
  constraints: string
  safety_rules: string
  adapter_config: string
  human_param_entries: HumanParamEntry[]
}

interface RequestFormState {
  name: string
  operator_id: string
  description: string
  justification: string
  adapter_type: string
  airflow_operator_class: string
  allowed_environments: string
  requires_approval: boolean
  code_template: string
  parameters_schema: string
  output_schema: string
  safety_rules: string
  constraints: string
  human_param_entries: HumanParamEntry[]
}

function operatorToForm(op: Operator): FormState {
  return {
    name: op.name,
    description: op.description,
    code_template: op.code_template ?? '',
    adapter_type: op.adapter_type,
    airflow_operator_class: op.airflow_operator_class ?? '',
    is_active: op.is_active,
    requires_approval: op.requires_approval,
    allowed_environments: op.allowed_environments.join(', '),
    parameters_schema: JSON.stringify(op.parameters_schema, null, 2),
    output_schema: JSON.stringify(op.output_schema ?? {}, null, 2),
    constraints: JSON.stringify(op.constraints, null, 2),
    safety_rules: JSON.stringify(op.safety_rules, null, 2),
    adapter_config: JSON.stringify(op.adapter_config, null, 2),
    human_param_entries: humanParamsToEntries(op.human_required_params ?? [], op.human_param_prompts ?? {}),
  }
}

const emptyRequestForm = (): RequestFormState => ({
  name: '',
  operator_id: '',
  description: '',
  justification: '',
  adapter_type: 'airflow',
  airflow_operator_class: '',
  allowed_environments: 'dev, staging, production',
  requires_approval: false,
  code_template: '',
  parameters_schema: '{}',
  output_schema: '{}',
  safety_rules: '{}',
  constraints: '{}',
  human_param_entries: [],
})

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function OperatorsPage() {
  const [tab, setTab] = useState<'library' | 'requests'>('library')
  const [selectedOp, setSelectedOp] = useState<Operator | null>(null)
  const [editMode, setEditMode] = useState(false)
  const [requestFormCtx, setRequestFormCtx] = useState<{ seed: RequestFormState; resubmitIid?: number } | null>(null)

  const { data: operators, isLoading } = useQuery({
    queryKey: ['operators'],
    queryFn: operatorsApi.list,
  })

  const { data: requests, isLoading: requestsLoading } = useQuery({
    queryKey: ['operator-requests'],
    queryFn: operatorsApi.listRequests,
    enabled: tab === 'requests',
  })

  const handleSelect = (op: Operator) => {
    setSelectedOp(op)
    setEditMode(false)
  }

  return (
    <div className="p-8">
      <div className="mb-6 flex items-start justify-between">
        <div>
          <h1 className="text-2xl font-bold">Operator Registry</h1>
          <p className="text-dim mt-1">
            Pre-approved operators the AI can use in resolution DAGs.
          </p>
        </div>
        {tab === 'requests' && (
          <button
            onClick={() => setRequestFormCtx({ seed: emptyRequestForm() })}
            className="btn-primary flex items-center gap-2"
          >
            <Plus size={15} />
            Request New Operator
          </button>
        )}
      </div>

      {/* Tabs */}
      <div className="flex gap-1 mb-6 border-b border-dim">
        {(['library', 'requests'] as const).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={clsx(
              'px-4 py-2 text-sm font-medium transition-colors border-b-2 -mb-px capitalize',
              tab === t
                ? 'border-blue-500 text-blue-400'
                : 'border-transparent text-faint hover:text-main',
            )}
          >
            {t === 'library' ? 'Library' : 'Contribution Requests'}
          </button>
        ))}
      </div>

      {/* Library tab */}
      {tab === 'library' && (
        isLoading ? (
          <div className="text-dim">Loading operators…</div>
        ) : (
          <div className="grid grid-cols-2 gap-4">
            {operators?.map((op: Operator) => (
              <OperatorCard
                key={op.id}
                operator={op}
                isSelected={selectedOp?.id === op.id}
                onSelect={() => handleSelect(op)}
              />
            ))}
          </div>
        )
      )}

      {/* Requests tab */}
      {tab === 'requests' && (
        <RequestsList
          requests={requests ?? []}
          isLoading={requestsLoading}
          onResubmit={(seed, resubmitIid) => setRequestFormCtx({ seed, resubmitIid })}
        />
      )}

      {/* Detail / edit panel */}
      {selectedOp && tab === 'library' && (
        <OperatorPanel
          operator={selectedOp}
          editMode={editMode}
          setEditMode={setEditMode}
          onClose={() => setSelectedOp(null)}
          onUpdated={(updated: Operator) => setSelectedOp(updated)}
        />
      )}

      {/* Request form slide-over */}
      {requestFormCtx !== null && (
        <RequestFormPanel
          initialData={requestFormCtx.seed}
          resubmitIid={requestFormCtx.resubmitIid}
          onClose={() => setRequestFormCtx(null)}
        />
      )}
    </div>
  )
}

// ─── Operator Card ─────────────────────────────────────────────────────────────

function OperatorCard({
  operator,
  isSelected,
  onSelect,
}: {
  operator: Operator
  isSelected: boolean
  onSelect: () => void
}) {
  return (
    <button
      onClick={onSelect}
      className={clsx(
        'card text-left space-y-3 transition-all cursor-pointer',
        isSelected
          ? 'border border-blue-500/40 bg-blue-600/5'
          : 'hover:border-dim border border-transparent',
      )}
    >
      <div className="flex items-start justify-between">
        <div className="flex items-start gap-3">
          <div className="w-9 h-9 bg-blue-600/20 border border-blue-600/30 rounded-lg flex items-center justify-center flex-shrink-0">
            <Terminal size={16} className="text-blue-400" />
          </div>
          <div>
            <p className="font-medium text-sm">{operator.name}</p>
            <p className="text-xs font-mono text-faint mt-0.5">
              {operator.operator_id} v{operator.version}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          {operator.requires_approval && (
            <span className="badge bg-yellow-500/20 text-yellow-400">Needs Approval</span>
          )}
          <span
            className={clsx(
              'badge',
              operator.is_active
                ? 'bg-green-500/20 text-green-400'
                : 'bg-elevated text-faint',
            )}
          >
            {operator.is_active ? 'Active' : 'Inactive'}
          </span>
          <ChevronRight size={14} className={clsx('text-faint', isSelected && 'text-blue-400')} />
        </div>
      </div>

      <p className="text-sm text-dim line-clamp-2">{operator.description}</p>

      <div className="flex items-center gap-3 text-xs text-faint">
        <span className="font-mono">{operator.adapter_type}</span>
        {operator.airflow_operator_class && (
          <>
            <span>·</span>
            <span className="font-mono">{operator.airflow_operator_class}</span>
          </>
        )}
      </div>

      <div className="flex flex-wrap gap-1">
        {operator.allowed_environments.map((env) => (
          <span key={env} className="badge bg-elevated text-dim text-xs">
            {env}
          </span>
        ))}
      </div>
    </button>
  )
}

// ─── Requests list ─────────────────────────────────────────────────────────────

function RequestsList({
  requests,
  isLoading,
  onResubmit,
}: {
  requests: OperatorRequest[]
  isLoading: boolean
  onResubmit: (seed: RequestFormState, resubmitIid: number) => void
}) {
  const queryClient = useQueryClient()
  const [loadingIid, setLoadingIid] = useState<number | null>(null)
  const [selectedRequest, setSelectedRequest] = useState<OperatorRequest | null>(null)

  const importMutation = useMutation({
    mutationFn: (iid: number) => operatorsApi.importRequest(iid),
    onSuccess: (op: Operator) => {
      toast.success(`Operator "${op.name}" imported to library`)
      queryClient.invalidateQueries({ queryKey: ['operators'] })
      queryClient.invalidateQueries({ queryKey: ['operator-requests'] })
    },
    onError: (err: { response?: { data?: { detail?: string } } }) => {
      const msg = err?.response?.data?.detail ?? 'Failed to import operator'
      toast.error(msg)
    },
  })

  const handleResubmit = async (iid: number) => {
    setLoadingIid(iid)
    try {
      const data = await operatorsApi.getRequestData(iid)
      onResubmit(apiDataToRequestForm(data), iid)
    } catch {
      toast.error('Failed to load request data')
    } finally {
      setLoadingIid(null)
    }
  }

  if (isLoading) return <div className="text-dim">Loading requests…</div>

  if (requests.length === 0) {
    return (
      <div className="text-center py-16 text-faint">
        <Terminal size={32} className="mx-auto mb-3 opacity-30" />
        <p className="text-sm">No contribution requests yet.</p>
        <p className="text-xs mt-1 text-faint">
          Use "Request New Operator" to propose an operator for the library.
        </p>
      </div>
    )
  }

  return (
    <>
    <div className="space-y-3">
      {requests.map((req: OperatorRequest) => (
        <div key={req.iid} className="card flex items-start justify-between gap-4">
          <button
            className="flex-1 min-w-0 text-left"
            onClick={() => setSelectedRequest(req)}
          >
            <div className="flex items-center gap-2 mb-1">
              <RequestStatusBadge req={req} />
              <span className="text-xs text-faint font-mono">#{req.iid}</span>
            </div>
            <p className="font-medium text-sm truncate hover:text-blue-400 transition-colors">{req.title}</p>
            <p className="text-xs text-faint mt-0.5">
              by {req.author} · {new Date(req.created_at).toLocaleDateString()}
            </p>
          </button>
          <div className="flex items-center gap-2 flex-shrink-0">
            <a
              href={req.web_url}
              target="_blank"
              rel="noopener noreferrer"
              className="btn-secondary flex items-center gap-1.5 text-xs py-1.5"
            >
              <ExternalLink size={12} />
              GitLab
            </a>
            {req.is_rejected && (
              <button
                onClick={() => handleResubmit(req.iid)}
                disabled={loadingIid === req.iid}
                className="btn-secondary flex items-center gap-1.5 text-xs py-1.5"
              >
                <Edit2 size={12} />
                {loadingIid === req.iid ? 'Loading…' : 'Edit & Resubmit'}
              </button>
            )}
            {req.is_approved && (
              <button
                onClick={() => importMutation.mutate(req.iid)}
                disabled={importMutation.isPending}
                className="btn-primary flex items-center gap-1.5 text-xs py-1.5"
              >
                <Download size={12} />
                {importMutation.isPending ? 'Importing…' : 'Import'}
              </button>
            )}
          </div>
        </div>
      ))}
    </div>
    {selectedRequest && (
      <RequestDetailPanel
        req={selectedRequest}
        onClose={() => setSelectedRequest(null)}
        onResubmit={(seed: RequestFormState, iid: number) => { setSelectedRequest(null); onResubmit(seed, iid) }}
      />
    )}
    </>
  )
}

// ─── Request detail panel ─────────────────────────────────────────────────────

function RequestDetailPanel({
  req,
  onClose,
  onResubmit,
}: {
  req: OperatorRequest
  onClose: () => void
  onResubmit: (seed: RequestFormState, iid: number) => void
}) {
  const [loadingResubmit, setLoadingResubmit] = useState(false)
  const [data, setData] = useState<(OperatorRequestCreate & { version?: string; adapter_config?: Record<string, unknown> }) | null>(null)
  const [loadError, setLoadError] = useState(false)

  useEffect(() => {
    setData(null)
    setLoadError(false)
    operatorsApi.getRequestData(req.iid)
      .then(setData)
      .catch(() => setLoadError(true))
  }, [req.iid])

  const handleResubmit = async () => {
    if (!data) return
    setLoadingResubmit(true)
    onResubmit(apiDataToRequestForm(data), req.iid)
    setLoadingResubmit(false)
  }

  const codeCls = 'bg-canvas border border-dim rounded-lg p-4 text-xs font-mono text-main overflow-x-auto whitespace-pre leading-relaxed'

  return (
    <>
      <div className="fixed inset-0 bg-black/50 z-40" onClick={onClose} />
      <div className="fixed right-0 top-0 h-full w-[620px] bg-surface border-l border-dim z-50 flex flex-col overflow-hidden shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between p-5 border-b border-dim flex-shrink-0">
          <div className="flex-1 min-w-0 pr-4">
            <div className="flex items-center gap-2 mb-1">
              <RequestStatusBadge req={req} />
              <span className="text-xs text-faint font-mono">#{req.iid}</span>
            </div>
            <p className="font-semibold text-sm">{req.title}</p>
            <p className="text-xs text-faint mt-0.5">
              by {req.author} · {new Date(req.created_at).toLocaleDateString()}
            </p>
          </div>
          <div className="flex items-center gap-2 flex-shrink-0">
            <a
              href={req.web_url}
              target="_blank"
              rel="noopener noreferrer"
              className="btn-secondary flex items-center gap-1.5 text-xs py-1.5"
            >
              <ExternalLink size={12} />
              GitLab
            </a>
            {req.is_rejected && (
              <button
                onClick={handleResubmit}
                disabled={!data || loadingResubmit}
                className="btn-secondary flex items-center gap-1.5 text-xs py-1.5"
              >
                <Edit2 size={12} />
                Edit & Resubmit
              </button>
            )}
            <button onClick={onClose} className="p-1.5 hover:bg-elevated rounded-lg text-dim">
              <X size={18} />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-6">
          {loadError && (
            <p className="text-sm text-red-400">Failed to load operator data from GitLab.</p>
          )}
          {!data && !loadError && (
            <p className="text-sm text-faint">Loading operator details…</p>
          )}
          {data && (
            <>
              {data.justification && (
                <Section title="Justification">
                  <p className="text-sm text-dim leading-relaxed">{data.justification}</p>
                </Section>
              )}

              <Section title="Description">
                <p className="text-sm text-dim leading-relaxed">{data.description}</p>
              </Section>

              <div className="flex flex-wrap gap-2 text-xs">
                <span className="badge bg-elevated text-dim font-mono">{data.adapter_type}</span>
                {data.airflow_operator_class && (
                  <span className="badge bg-purple-500/10 text-purple-400 font-mono">{data.airflow_operator_class}</span>
                )}
                {data.requires_approval && (
                  <span className="badge bg-yellow-500/20 text-yellow-400">Needs Approval</span>
                )}
                {(data.allowed_environments ?? []).map((env: string) => (
                  <span key={env} className="badge bg-elevated text-dim">{env}</span>
                ))}
              </div>

              {data.code_template && (
                <Section icon={<Code2 size={13} className="text-purple-400" />} title="Airflow Task Code">
                  <pre className={codeCls}>{data.code_template}</pre>
                </Section>
              )}

              <Section icon={<Settings2 size={13} className="text-blue-400" />} title="Parameters Schema">
                <pre className={codeCls}>{JSON.stringify(data.parameters_schema ?? {}, null, 2)}</pre>
              </Section>

              {Object.keys(data.output_schema ?? {}).length > 0 && (
                <Section icon={<AlertOctagon size={13} className="text-blue-300" />} title="Output Schema">
                  <pre className={codeCls}>{JSON.stringify(data.output_schema, null, 2)}</pre>
                </Section>
              )}

              {Object.keys(data.safety_rules ?? {}).length > 0 && (
                <Section icon={<Shield size={13} className="text-green-400" />} title="Safety Rules">
                  <pre className={codeCls}>{JSON.stringify(data.safety_rules, null, 2)}</pre>
                </Section>
              )}

              {Object.keys(data.constraints ?? {}).length > 0 && (
                <Section icon={<AlertOctagon size={13} className="text-orange-400" />} title="Constraints">
                  <pre className={codeCls}>{JSON.stringify(data.constraints, null, 2)}</pre>
                </Section>
              )}
            </>
          )}
        </div>
      </div>
    </>
  )
}

function RequestStatusBadge({ req }: { req: OperatorRequest }) {
  if (req.is_approved) {
    return (
      <span className="inline-flex items-center gap-1 badge bg-green-500/20 text-green-400">
        <CheckCircle2 size={10} />
        Approved
      </span>
    )
  }
  if (req.is_rejected) {
    return (
      <span className="inline-flex items-center gap-1 badge bg-red-500/20 text-red-400">
        <XCircle size={10} />
        Rejected
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-1 badge bg-yellow-500/20 text-yellow-400">
      <Clock size={10} />
      Pending Review
    </span>
  )
}

// ─── Request form panel ────────────────────────────────────────────────────────

function RequestFormPanel({
  initialData,
  resubmitIid,
  onClose,
}: {
  initialData: RequestFormState
  resubmitIid?: number
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const [form, setForm] = useState<RequestFormState>(initialData)
  const isResubmit = resubmitIid !== undefined

  const submitMutation = useMutation({
    mutationFn: (data: OperatorRequestCreate) =>
      isResubmit
        ? operatorsApi.resubmitRequest(resubmitIid!, data)
        : operatorsApi.submitRequest(data),
    onSuccess: (res: { iid: number; web_url: string; title: string }) => {
      toast.success(isResubmit ? `Request #${res.iid} resubmitted` : `Request #${res.iid} submitted to GitLab`)
      queryClient.invalidateQueries({ queryKey: ['operator-requests'] })
      onClose()
    },
    onError: () => toast.error(isResubmit ? 'Failed to resubmit request' : 'Failed to submit request'),
  })

  const handleSubmit = () => {
    let parameters_schema: Record<string, unknown>
    let output_schema: Record<string, unknown>
    let safety_rules: Record<string, unknown>
    let constraints: Record<string, unknown>
    try {
      parameters_schema = JSON.parse(form.parameters_schema) as Record<string, unknown>
      output_schema = JSON.parse(form.output_schema) as Record<string, unknown>
      safety_rules = JSON.parse(form.safety_rules) as Record<string, unknown>
      constraints = JSON.parse(form.constraints) as Record<string, unknown>
    } catch {
      toast.error('Invalid JSON in schema fields')
      return
    }

    if (!form.name || !form.operator_id || !form.description || !form.justification) {
      toast.error('Please fill in all required fields')
      return
    }

    const { params: human_required_params, prompts: human_param_prompts } = entriesToHumanParams(form.human_param_entries)

    submitMutation.mutate({
      name: form.name,
      operator_id: form.operator_id,
      description: form.description,
      justification: form.justification,
      adapter_type: form.adapter_type,
      airflow_operator_class: form.airflow_operator_class || null,
      allowed_environments: form.allowed_environments
        .split(',')
        .map((s: string) => s.trim())
        .filter(Boolean),
      requires_approval: form.requires_approval,
      code_template: form.code_template || null,
      parameters_schema,
      output_schema,
      safety_rules,
      constraints,
      human_required_params,
      human_param_prompts,
    })
  }

  const setText =
    (key: keyof RequestFormState) =>
    (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      setForm((prev: RequestFormState) => ({ ...prev, [key]: e.target.value }))

  const setChecked =
    (key: keyof RequestFormState) => (e: ChangeEvent<HTMLInputElement>) =>
      setForm((prev: RequestFormState) => ({ ...prev, [key]: e.target.checked }))

  const inputCls =
    'w-full bg-elevated border border-dim rounded-lg px-3 py-2 text-sm text-main focus:outline-none focus:border-blue-500 transition-colors'
  const codeCls =
    'w-full bg-canvas border border-dim rounded-lg p-3 text-xs font-mono text-main focus:outline-none focus:border-blue-500 transition-colors resize-y'

  return (
    <>
      <div className="fixed inset-0 bg-black/50 z-40" onClick={onClose} />
      <div className="fixed right-0 top-0 h-full w-[620px] bg-surface border-l border-dim z-50 flex flex-col overflow-hidden shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between p-5 border-b border-dim flex-shrink-0">
          <div>
            <p className="font-semibold">{isResubmit ? `Resubmit Request #${resubmitIid}` : 'Request New Operator'}</p>
            <p className="text-xs text-faint mt-0.5">
              {isResubmit
                ? 'Updates the existing GitLab issue and resets it to pending review'
                : 'Opens a GitLab issue in the operator library for maintainer review'}
            </p>
          </div>
          <button onClick={onClose} className="p-1.5 hover:bg-elevated rounded-lg text-dim">
            <X size={18} />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-5">
          <Field label="Operator Name" required>
            <input
              type="text"
              value={form.name}
              onChange={setText('name')}
              className={inputCls}
              placeholder="e.g. SSH Command Runner"
            />
          </Field>

          <Field label="Operator ID" hint="Format: category.action" required>
            <input
              type="text"
              value={form.operator_id}
              onChange={setText('operator_id')}
              className={inputCls}
              placeholder="e.g. ssh.run_command"
            />
          </Field>

          <Field label="Description" required>
            <textarea
              value={form.description}
              onChange={setText('description')}
              rows={3}
              className={`${inputCls} resize-none`}
              placeholder="What does this operator do?"
            />
          </Field>

          <Field label="Justification" hint="Why is this operator needed?" required>
            <textarea
              value={form.justification}
              onChange={setText('justification')}
              rows={3}
              className={`${inputCls} resize-none`}
              placeholder="Describe the use case and why existing operators don't cover it…"
            />
          </Field>

          <div className="grid grid-cols-2 gap-4">
            <Field label="Adapter Type" required>
              <input
                type="text"
                value={form.adapter_type}
                onChange={setText('adapter_type')}
                className={inputCls}
                placeholder="e.g. airflow"
              />
            </Field>
            <Field label="Airflow Operator Class">
              <input
                type="text"
                value={form.airflow_operator_class}
                onChange={setText('airflow_operator_class')}
                className={inputCls}
                placeholder="e.g. SSHOperator"
              />
            </Field>
          </div>

          <Field label="Allowed Environments" hint="Comma-separated">
            <input
              type="text"
              value={form.allowed_environments}
              onChange={setText('allowed_environments')}
              className={inputCls}
            />
          </Field>

          <div className="flex items-center gap-6 py-1">
            <label className="flex items-center gap-2.5 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={form.requires_approval}
                onChange={setChecked('requires_approval')}
                className="w-4 h-4 accent-yellow-500 cursor-pointer"
              />
              <span className="text-sm text-main">Requires Approval per use</span>
            </label>
          </div>

          <Field
            label="Code Template"
            hint="Optional Python snippet"
            icon={<Code2 size={12} className="text-purple-400" />}
          >
            <textarea
              value={form.code_template}
              onChange={setText('code_template')}
              rows={8}
              className={codeCls}
              spellCheck={false}
              placeholder="# Optional: Airflow task code template"
            />
          </Field>

          <Field
            label="Parameters Schema"
            hint="JSON Schema"
            icon={<Settings2 size={12} className="text-blue-400" />}
          >
            <textarea
              value={form.parameters_schema}
              onChange={setText('parameters_schema')}
              rows={5}
              className={codeCls}
              spellCheck={false}
            />
          </Field>

          <Field
            label="Output Schema"
            hint="JSON Schema describing what this operator returns"
            icon={<AlertOctagon size={12} className="text-blue-300" />}
          >
            <textarea
              value={form.output_schema}
              onChange={setText('output_schema')}
              rows={5}
              className={codeCls}
              spellCheck={false}
            />
          </Field>

          <Field label="Safety Rules" icon={<Shield size={12} className="text-green-400" />}>
            <textarea
              value={form.safety_rules}
              onChange={setText('safety_rules')}
              rows={4}
              className={codeCls}
              spellCheck={false}
            />
          </Field>

          <Field label="Constraints">
            <textarea
              value={form.constraints}
              onChange={setText('constraints')}
              rows={4}
              className={codeCls}
              spellCheck={false}
            />
          </Field>

          <HumanParamsBuilder
            entries={form.human_param_entries}
            onChange={(entries) => setForm((prev: RequestFormState) => ({ ...prev, human_param_entries: entries }))}
          />
        </div>

        {/* Footer */}
        <div className="p-5 border-t border-dim flex items-center justify-end gap-3 flex-shrink-0">
          <button onClick={onClose} className="btn-secondary text-sm">
            Cancel
          </button>
          <button
            onClick={handleSubmit}
            disabled={submitMutation.isPending}
            className="btn-primary flex items-center gap-2 text-sm"
          >
            <Plus size={14} />
            {submitMutation.isPending
              ? isResubmit ? 'Resubmitting…' : 'Submitting…'
              : isResubmit ? 'Resubmit Request' : 'Submit Request'}
          </button>
        </div>
      </div>
    </>
  )
}

// ─── Operator detail/edit panel ───────────────────────────────────────────────

function OperatorPanel({
  operator,
  editMode,
  setEditMode,
  onClose,
  onUpdated,
}: {
  operator: Operator
  editMode: boolean
  setEditMode: (v: boolean) => void
  onClose: () => void
  onUpdated: (op: Operator) => void
}) {
  const queryClient = useQueryClient()
  const [form, setForm] = useState<FormState>(() => operatorToForm(operator))

  useEffect(() => {
    setForm(operatorToForm(operator))
  }, [operator.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const updateMutation = useMutation({
    mutationFn: (data: OperatorUpdate) =>
      operatorsApi.update(operator.operator_id, data, operator.version),
    onSuccess: (updated: Operator) => {
      toast.success('Operator updated')
      queryClient.invalidateQueries({ queryKey: ['operators'] })
      onUpdated(updated)
      setEditMode(false)
    },
    onError: () => toast.error('Failed to save operator'),
  })

  const handleSave = () => {
    let parameters_schema: Record<string, unknown>
    let constraints: Record<string, unknown>
    let safety_rules: Record<string, unknown>
    let adapter_config: Record<string, unknown>
    let output_schema: Record<string, unknown>
    try {
      parameters_schema = JSON.parse(form.parameters_schema) as Record<string, unknown>
      output_schema = JSON.parse(form.output_schema) as Record<string, unknown>
      constraints = JSON.parse(form.constraints) as Record<string, unknown>
      safety_rules = JSON.parse(form.safety_rules) as Record<string, unknown>
      adapter_config = JSON.parse(form.adapter_config) as Record<string, unknown>
    } catch {
      toast.error('Invalid JSON — check schema fields')
      return
    }

    const { params: human_required_params, prompts: human_param_prompts } = entriesToHumanParams(form.human_param_entries)

    updateMutation.mutate({
      name: form.name,
      description: form.description,
      code_template: form.code_template || null,
      adapter_type: form.adapter_type,
      airflow_operator_class: form.airflow_operator_class || null,
      is_active: form.is_active,
      requires_approval: form.requires_approval,
      allowed_environments: form.allowed_environments
        .split(',')
        .map((s: string) => s.trim())
        .filter(Boolean),
      parameters_schema,
      output_schema,
      constraints,
      safety_rules,
      adapter_config,
      human_required_params,
      human_param_prompts,
    })
  }

  return (
    <>
      <div className="fixed inset-0 bg-black/50 z-40" onClick={onClose} />
      <div className="fixed right-0 top-0 h-full w-[600px] bg-surface border-l border-dim z-50 flex flex-col overflow-hidden shadow-2xl">
        <div className="flex items-start justify-between p-5 border-b border-dim flex-shrink-0">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 bg-blue-600/20 border border-blue-600/30 rounded-lg flex items-center justify-center flex-shrink-0">
              <Terminal size={16} className="text-blue-400" />
            </div>
            <div>
              <p className="font-semibold text-sm">{operator.name}</p>
              <p className="text-xs font-mono text-faint">
                {operator.operator_id} v{operator.version}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {!editMode ? (
              <button
                onClick={() => setEditMode(true)}
                className="btn-secondary flex items-center gap-1.5 text-sm py-1.5"
              >
                <Edit2 size={13} />
                Edit
              </button>
            ) : (
              <>
                <button onClick={() => setEditMode(false)} className="btn-secondary text-sm py-1.5">
                  Cancel
                </button>
                <button
                  onClick={handleSave}
                  disabled={updateMutation.isPending}
                  className="btn-primary flex items-center gap-1.5 text-sm py-1.5"
                >
                  <Save size={13} />
                  {updateMutation.isPending ? 'Saving…' : 'Save'}
                </button>
              </>
            )}
            <button
              onClick={onClose}
              className="p-1.5 hover:bg-elevated rounded-lg text-dim transition-colors"
            >
              <X size={18} />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-6">
          {editMode ? (
            <EditForm form={form} setForm={setForm} />
          ) : (
            <DetailView operator={operator} />
          )}
        </div>
      </div>
    </>
  )
}

// ─── Detail view ──────────────────────────────────────────────────────────────

function DetailView({ operator }: { operator: Operator }) {
  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2 flex-wrap">
        <span
          className={clsx(
            'badge',
            operator.is_active ? 'bg-green-500/20 text-green-400' : 'bg-elevated text-faint',
          )}
        >
          {operator.is_active ? 'Active' : 'Inactive'}
        </span>
        {operator.requires_approval && (
          <span className="badge bg-yellow-500/20 text-yellow-400">Needs Approval</span>
        )}
        <span className="badge bg-elevated text-dim font-mono">{operator.adapter_type}</span>
        {operator.airflow_operator_class && (
          <span className="badge bg-purple-500/10 text-purple-400 font-mono">
            {operator.airflow_operator_class}
          </span>
        )}
      </div>

      <Section title="Description">
        <p className="text-sm text-dim leading-relaxed">{operator.description}</p>
      </Section>

      {operator.code_template && (
        <Section icon={<Code2 size={13} className="text-purple-400" />} title="Airflow Task Code">
          <pre className="bg-canvas border border-dim rounded-lg p-4 text-xs font-mono text-main overflow-x-auto whitespace-pre leading-relaxed">
            {operator.code_template}
          </pre>
        </Section>
      )}

      <Section title="Allowed Environments">
        <div className="flex flex-wrap gap-1.5">
          {operator.allowed_environments.map((env) => (
            <span key={env} className="badge bg-elevated text-main">
              {env}
            </span>
          ))}
        </div>
      </Section>

      <Section icon={<Settings2 size={13} className="text-blue-400" />} title="Parameters Schema">
        <pre className="bg-canvas border border-dim rounded-lg p-4 text-xs font-mono text-main overflow-x-auto whitespace-pre">
          {JSON.stringify(operator.parameters_schema, null, 2)}
        </pre>
      </Section>

      {Object.keys(operator.output_schema ?? {}).length > 0 && (
        <Section icon={<AlertOctagon size={13} className="text-blue-300" />} title="Output Schema">
          <pre className="bg-canvas border border-dim rounded-lg p-4 text-xs font-mono text-main overflow-x-auto whitespace-pre">
            {JSON.stringify(operator.output_schema, null, 2)}
          </pre>
        </Section>
      )}

      {Object.keys(operator.safety_rules).length > 0 && (
        <Section icon={<Shield size={13} className="text-green-400" />} title="Safety Rules">
          <div className="space-y-1.5">
            {Object.entries(operator.safety_rules).map(([k, v]) => (
              <div key={k} className="flex items-start gap-2 text-xs">
                <Check size={10} className="text-green-500 mt-0.5 flex-shrink-0" />
                <span className="text-dim">
                  <span className="text-main">{k}:</span>{' '}
                  <span className="font-mono">{JSON.stringify(v)}</span>
                </span>
              </div>
            ))}
          </div>
        </Section>
      )}

      {Object.keys(operator.constraints).length > 0 && (
        <Section icon={<AlertOctagon size={13} className="text-orange-400" />} title="Constraints">
          <pre className="bg-canvas border border-dim rounded-lg p-4 text-xs font-mono text-main overflow-x-auto whitespace-pre">
            {JSON.stringify(operator.constraints, null, 2)}
          </pre>
        </Section>
      )}

      {Object.keys(operator.adapter_config).length > 0 && (
        <Section title="Adapter Config">
          <pre className="bg-canvas border border-dim rounded-lg p-4 text-xs font-mono text-main overflow-x-auto whitespace-pre">
            {JSON.stringify(operator.adapter_config, null, 2)}
          </pre>
        </Section>
      )}

      {(operator.human_required_params ?? []).length > 0 && (
        <Section icon={<UserCheck size={13} className="text-amber-400" />} title="Human-Required Parameters">
          <div className="space-y-2">
            {(operator.human_required_params ?? []).map((param) => (
              <div key={param} className="flex items-start gap-2 bg-amber-500/5 border border-amber-500/20 rounded-lg px-3 py-2">
                <span className="font-mono text-xs text-amber-400 flex-shrink-0 w-36 truncate">{param}</span>
                <span className="text-xs text-dim">
                  {operator.human_param_prompts?.[param] || 'No prompt configured'}
                </span>
              </div>
            ))}
          </div>
        </Section>
      )}
    </div>
  )
}

// ─── Edit form ────────────────────────────────────────────────────────────────

function EditForm({
  form,
  setForm,
}: {
  form: FormState
  setForm: (f: FormState) => void
}) {
  const setText =
    (key: keyof FormState) =>
    (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      setForm({ ...form, [key]: e.target.value })

  const setChecked =
    (key: keyof FormState) => (e: ChangeEvent<HTMLInputElement>) =>
      setForm({ ...form, [key]: e.target.checked })

  const inputCls =
    'w-full bg-elevated border border-dim rounded-lg px-3 py-2 text-sm text-main focus:outline-none focus:border-blue-500 transition-colors'
  const codeCls =
    'w-full bg-canvas border border-dim rounded-lg p-3 text-xs font-mono text-main focus:outline-none focus:border-blue-500 transition-colors resize-y'

  return (
    <div className="space-y-5">
      <Field label="Name">
        <input type="text" value={form.name} onChange={setText('name')} className={inputCls} />
      </Field>

      <Field label="Description">
        <textarea
          value={form.description}
          onChange={setText('description')}
          rows={3}
          className={`${inputCls} resize-none`}
        />
      </Field>

      <Field
        label="Airflow Task Code Template"
        hint="Python snippet shown to users — uses Jinja {{ params.x }} placeholders"
        icon={<Code2 size={12} className="text-purple-400" />}
      >
        <textarea
          value={form.code_template}
          onChange={setText('code_template')}
          rows={10}
          className={codeCls}
          spellCheck={false}
        />
      </Field>

      <div className="grid grid-cols-2 gap-4">
        <Field label="Adapter Type">
          <input
            type="text"
            value={form.adapter_type}
            onChange={setText('adapter_type')}
            className={inputCls}
          />
        </Field>
        <Field label="Airflow Operator Class">
          <input
            type="text"
            value={form.airflow_operator_class}
            onChange={setText('airflow_operator_class')}
            className={inputCls}
            placeholder="e.g. SSHOperator"
          />
        </Field>
      </div>

      <Field label="Allowed Environments" hint="Comma-separated: dev, staging, production">
        <input
          type="text"
          value={form.allowed_environments}
          onChange={setText('allowed_environments')}
          className={inputCls}
          placeholder="dev, staging, production"
        />
      </Field>

      <div className="flex items-center gap-6 py-1">
        <label className="flex items-center gap-2.5 cursor-pointer select-none">
          <input
            type="checkbox"
            checked={form.is_active}
            onChange={setChecked('is_active')}
            className="w-4 h-4 accent-blue-500 cursor-pointer"
          />
          <span className="text-sm text-main">Active</span>
        </label>
        <label className="flex items-center gap-2.5 cursor-pointer select-none">
          <input
            type="checkbox"
            checked={form.requires_approval}
            onChange={setChecked('requires_approval')}
            className="w-4 h-4 accent-yellow-500 cursor-pointer"
          />
          <span className="text-sm text-main">Requires Approval</span>
        </label>
      </div>

      <Field
        label="Parameters Schema"
        hint="JSON Schema defining the inputs this operator accepts"
        icon={<Settings2 size={12} className="text-blue-400" />}
      >
        <textarea
          value={form.parameters_schema}
          onChange={setText('parameters_schema')}
          rows={8}
          className={codeCls}
          spellCheck={false}
        />
      </Field>

      <Field
        label="Output Schema"
        hint="JSON Schema describing the structure and format of this operator's output"
        icon={<AlertOctagon size={12} className="text-blue-300" />}
      >
        <textarea
          value={form.output_schema}
          onChange={setText('output_schema')}
          rows={8}
          className={codeCls}
          spellCheck={false}
        />
      </Field>

      <Field label="Safety Rules" icon={<Shield size={12} className="text-green-400" />}>
        <textarea
          value={form.safety_rules}
          onChange={setText('safety_rules')}
          rows={5}
          className={codeCls}
          spellCheck={false}
        />
      </Field>

      <Field label="Constraints">
        <textarea
          value={form.constraints}
          onChange={setText('constraints')}
          rows={4}
          className={codeCls}
          spellCheck={false}
        />
      </Field>

      <Field label="Adapter Config">
        <textarea
          value={form.adapter_config}
          onChange={setText('adapter_config')}
          rows={4}
          className={codeCls}
          spellCheck={false}
        />
      </Field>

      <HumanParamsBuilder
        entries={form.human_param_entries}
        onChange={(entries) => setForm({ ...form, human_param_entries: entries })}
      />
    </div>
  )
}

// ─── Human-required param builder ────────────────────────────────────────────

function HumanParamsBuilder({
  entries,
  onChange,
}: {
  entries: HumanParamEntry[]
  onChange: (entries: HumanParamEntry[]) => void
}) {
  const inputCls =
    'bg-elevated border border-dim rounded-lg px-3 py-2 text-sm text-main focus:outline-none focus:border-blue-500 transition-colors'

  const addEntry = () => onChange([...entries, { param: '', prompt: '' }])

  const removeEntry = (i: number) => onChange(entries.filter((_, idx) => idx !== i))

  const updateEntry = (i: number, field: 'param' | 'prompt', value: string) => {
    const next = entries.map((e, idx) => (idx === i ? { ...e, [field]: value } : e))
    onChange(next)
  }

  return (
    <div>
      <div className="flex items-center gap-1.5 mb-2">
        <UserCheck size={12} className="text-amber-400" />
        <label className="text-xs text-dim">Human-Required Parameters</label>
        <span className="text-xs text-faint ml-1">— params the AI cannot fill; user must supply before execution</span>
      </div>

      <div className="space-y-2">
        {entries.map((entry, i) => (
          <div key={i} className="flex gap-2 items-start">
            <input
              type="text"
              value={entry.param}
              onChange={(e) => updateEntry(i, 'param', e.target.value)}
              placeholder="param_name"
              className={`${inputCls} w-36 font-mono text-xs flex-shrink-0`}
            />
            <input
              type="text"
              value={entry.prompt}
              onChange={(e) => updateEntry(i, 'prompt', e.target.value)}
              placeholder="Prompt shown to the user (e.g. Enter the target server IP)"
              className={`${inputCls} flex-1 text-xs`}
            />
            <button
              type="button"
              onClick={() => removeEntry(i)}
              className="p-2 hover:bg-elevated rounded-lg text-faint hover:text-red-400 transition-colors flex-shrink-0"
            >
              <X size={13} />
            </button>
          </div>
        ))}
      </div>

      <button
        type="button"
        onClick={addEntry}
        className="mt-2 flex items-center gap-1.5 text-xs text-faint hover:text-blue-400 transition-colors py-1"
      >
        <Plus size={12} />
        Add human-required parameter
      </button>
    </div>
  )
}

// ─── Helpers ──────────────────────────────────────────────────────────────────

function Section({
  title,
  icon,
  children,
}: {
  title: string
  icon?: ReactNode
  children: ReactNode
}) {
  return (
    <div>
      <div className="flex items-center gap-1.5 mb-2">
        {icon}
        <h3 className="text-xs font-medium text-dim uppercase tracking-wide">{title}</h3>
      </div>
      {children}
    </div>
  )
}

function Field({
  label,
  hint,
  icon,
  required,
  children,
}: {
  label: string
  hint?: string
  icon?: ReactNode
  required?: boolean
  children: ReactNode
}) {
  return (
    <div>
      <div className="flex items-center gap-1.5 mb-1.5">
        {icon}
        <label className="text-xs text-dim">
          {label}
          {required && <span className="text-red-400 ml-0.5">*</span>}
        </label>
        {hint && <span className="text-xs text-faint ml-1">— {hint}</span>}
      </div>
      {children}
    </div>
  )
}
