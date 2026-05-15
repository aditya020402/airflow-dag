import { useParams, useNavigate, useSearchParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import {
  Play,
  ExternalLink,
  CheckCircle,
  XCircle,
  AlertCircle,
  UserCheck,
  PlusCircle,
  Loader,
  RefreshCw,
  GitBranch,
  GitMerge,
  Clock,
  FormInput,
  ArrowLeft,
  Pencil,
} from 'lucide-react'
import clsx from 'clsx'
import toast from 'react-hot-toast'
import { alertsApi } from '../api/alerts'
import { resolutionApi, ExecutionSummary, HumanInputNeeded } from '../api/resolution'
import { useWorkflowStream } from '../hooks/useWorkflowStream'
import LiveWorkflowView from '../components/LiveWorkflowView'
import DagEditor, { type DagConfigShape } from '../components/DagEditor'

// Resolution phase ends at these nodes. The triage ISSUE_CREATION_NODE also
// emits workflow_complete on the same room — we must not treat it as terminal here.
const RESOLUTION_TERMINAL_NODES = new Set(['UPDATE_ISSUE_NODE', 'ESCALATE_NODE'])

// Node sets for the two pipeline views
const PHASE1_NODES = new Set([
  'ISSUE_FETCH_NODE',
  'PLANNER_NODE',
  'GENERATOR_NODE',
  'USER_INPUT_NODE',
  'COMPILER_NODE',
  'VALIDATOR_NODE',
  'FIX_NODE',
  'APPROVAL_NODE',
])
const PHASE2_NODES = new Set([
  'EXECUTION_NODE',
  'GITLAB_PIPELINE_NODE',
  'AIRFLOW_DEPLOY_NODE',
  'AIRFLOW_MONITOR_NODE',
  'LOG_ANALYZER_NODE',
  'UPDATE_ISSUE_NODE',
  'ESCALATE_NODE',
])

const STATUS_STYLES: Record<string, string> = {
  pending: 'bg-elevated text-dim',
  awaiting_input: 'bg-blue-500/20 text-blue-400 animate-pulse',
  validating: 'bg-blue-500/20 text-blue-400',
  compiling: 'bg-purple-500/20 text-purple-400',
  running: 'bg-yellow-500/20 text-yellow-400 animate-pulse',
  success: 'bg-green-500/20 text-green-400',
  failed: 'bg-red-500/20 text-red-400',
  cancelled: 'bg-elevated text-dim',
}

const STATUS_LABELS: Record<string, string> = {
  pending: 'Pending',
  awaiting_input: 'Awaiting Input',
  validating: 'Validating',
  compiling: 'Compiling',
  running: 'Running',
  success: 'Success',
  failed: 'Failed',
  cancelled: 'Cancelled',
}

function fmtStatus(s: string): string {
  return STATUS_LABELS[s] ?? s.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
}

export default function ResolutionPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const queryClient = useQueryClient()

  // executionId is persisted in ?run=<id> so refresh restores state
  const executionId = searchParams.get('run')
  const setExecutionId = (eid: string) => setSearchParams({ run: eid }, { replace: true })

  // Poll until gitlab_issue_id is set
  const { data: alert } = useQuery({
    queryKey: ['alert', id],
    queryFn: () => alertsApi.get(id!),
    enabled: !!id,
    refetchInterval: (query) => {
      const a = query.state.data
      if (!a) return 2000
      if (a.gitlab_issue_id || a.status === 'failed') return false
      return 2000
    },
  })

  // Run history — fetch all executions for this alert
  const { data: runHistory = [], isLoading: historyLoading } = useQuery({
    queryKey: ['executions', id],
    queryFn: () => resolutionApi.listForAlert(id!),
    enabled: !!id,
    refetchInterval: 8000,
  })

  // Auto-restore: if no ?run= in URL but history exists, select the latest run
  useEffect(() => {
    if (!executionId && runHistory.length > 0) {
      setSearchParams({ run: runHistory[0].execution_id }, { replace: true })
    }
  }, [executionId, runHistory]) // eslint-disable-line react-hooks/exhaustive-deps

  // WebSocket stream — same room as triage so resolution events flow in after issue creation
  const { events, nodes, isConnected, currentNode } = useWorkflowStream(id ?? null, {
    terminalNodes: RESOLUTION_TERMINAL_NODES,
  })

  const issueCreated = !!alert?.gitlab_issue_id
  const issueFailed = alert?.status === 'failed'

  // Resolution trigger
  const triggerMutation = useMutation({
    mutationFn: () => resolutionApi.trigger(String(alert?.gitlab_issue_id)),
    onSuccess: (data) => {
      toast.success('Resolution workflow started')
      setExecutionId(data.execution_id)
    },
    onError: () => toast.error('Failed to start resolution workflow'),
  })

  // Execution status poll for selected run
  const { data: execStatus } = useQuery({
    queryKey: ['execution', executionId],
    queryFn: () => resolutionApi.getStatus(executionId!),
    enabled: !!executionId,
    refetchInterval: (query) => {
      const s = query.state.data?.status
      return !s || ['success', 'failed', 'cancelled'].includes(s) ? false : 4000
    },
  })

  // Human-input gate — use WebSocket event when available, fall back to exec status poll.
  // This dual-source approach means the form shows even if the WebSocket missed the event.
  const userInputEvent = events.find((e) => e.node === 'USER_INPUT_NODE' && e.type === 'user_input_required')

  const inputsNeeded: HumanInputNeeded[] = useMemo(() => {
    // WebSocket event is the primary source (has current_value pre-fills from AI)
    if (Array.isArray(userInputEvent?.data?.inputs_needed) && (userInputEvent!.data.inputs_needed as HumanInputNeeded[]).length > 0) {
      return userInputEvent!.data.inputs_needed as HumanInputNeeded[]
    }
    // Fall back to exec status (always available via REST poll, no pre-fills)
    if (Array.isArray(execStatus?.human_inputs_needed) && execStatus!.human_inputs_needed.length > 0) {
      return execStatus!.human_inputs_needed
    }
    return []
  }, [userInputEvent, execStatus?.human_inputs_needed])

  const [userInputValues, setUserInputValues] = useState<Record<string, string>>({})
  const [showDagEditor, setShowDagEditor] = useState(false)

  const updateConfigMutation = useMutation({
    mutationFn: (cfg: DagConfigShape) =>
      resolutionApi.updateConfig(executionId!, cfg as unknown as Record<string, unknown>),
    onSuccess: () => {
      toast.success('Config saved — recompiling…')
      setShowDagEditor(false)
      queryClient.invalidateQueries({ queryKey: ['execution', executionId] })
    },
    onError: () => toast.error('Failed to save config'),
  })

  // Sync pre-fills whenever inputsNeeded changes (e.g. when WebSocket event arrives
  // after the REST-poll-based form was already shown with empty values)
  useEffect(() => {
    if (inputsNeeded.length === 0) return
    setUserInputValues((prev) => {
      const merged: Record<string, string> = {}
      for (const item of inputsNeeded) {
        const key = `${item.step_id}.${item.param}`
        // Keep whatever the user already typed; only pre-fill blank fields
        merged[key] = prev[key] ?? (item.current_value || '')
      }
      return merged
    })
  }, [inputsNeeded])

  const userInputMutation = useMutation({
    mutationFn: () => resolutionApi.submitUserInputs(executionId!, userInputValues),
    onSuccess: () => {
      toast.success('Inputs submitted — resuming compilation')
      setUserInputValues({})
      queryClient.invalidateQueries({ queryKey: ['execution', executionId] })
    },
    onError: () => toast.error('Failed to submit inputs'),
  })

  // Show the form whenever the execution is awaiting input OR the WebSocket event is present
  // and the status hasn't moved past awaiting_input yet.
  const needsUserInput = useMemo(() => {
    const s = execStatus?.status
    if (s === 'awaiting_input') return true
    if (userInputEvent && s !== 'validating' && s !== 'compiling' && s !== 'running' && s !== 'success' && s !== 'failed') return true
    return false
  }, [userInputEvent, execStatus?.status])

  // Resolution approval (APPROVAL_NODE human gate)
  const approvalEvent = events.find((e) => e.node === 'APPROVAL_NODE' && e.type === 'checkpoint')

  // approvalGranted is true once Phase 2 has started. We use sessionStorage so that
  // a page refresh doesn't flash back to the approval gate before execStatus loads.
  const approvalGranted = useMemo(() => {
    if (executionId && sessionStorage.getItem(`approved:${executionId}`) === '1') return true
    const s = execStatus?.status
    return s === 'running' || s === 'success' || s === 'failed'
  }, [executionId, execStatus?.status])

  const approvalMutation = useMutation({
    mutationFn: () => resolutionApi.approve(executionId!),
    onSuccess: () => {
      if (executionId) sessionStorage.setItem(`approved:${executionId}`, '1')
      toast.success('Execution approved — running pipeline')
      queryClient.invalidateQueries({ queryKey: ['execution', executionId] })
      queryClient.invalidateQueries({ queryKey: ['executions', id] })
    },
    onError: () => toast.error('Approval failed'),
  })

  const isDone = execStatus?.status === 'success' || execStatus?.status === 'failed'

  const activeStatuses = ['pending', 'validating', 'compiling', 'running']
  const hasActiveRun = runHistory.some((r: ExecutionSummary) => activeStatuses.includes(r.status))
  const canRerun: boolean = runHistory.length > 0 && runHistory[0]?.status === 'failed' && !hasActiveRun

  const rerunButton = canRerun ? (
    <button
      onClick={() => triggerMutation.mutate()}
      disabled={triggerMutation.isPending}
      className="btn-primary flex items-center gap-2 bg-yellow-700 hover:bg-yellow-600"
    >
      <RefreshCw size={16} />
      {triggerMutation.isPending ? 'Starting…' : 'Rerun Pipeline'}
    </button>
  ) : null

  const execNodeData = nodes['EXECUTION_NODE']?.data as Record<string, unknown> | undefined
  const dagFile: string | null = execNodeData?.dag_file != null ? String(execNodeData.dag_file) : null
  const nodeBranch: string | null = execNodeData?.branch != null ? String(execNodeData.branch) : null
  const nodeMrUrl: string | null = execNodeData?.mr_url != null ? String(execNodeData.mr_url) : null

  return (
    <div className="max-w-5xl mx-auto p-8">
      {/* ── Header ── */}
      <div className="flex items-start justify-between mb-8">
        <div>
          <h1 className="text-2xl font-bold">Automated Resolution</h1>
          <p className="text-dim mt-1">
            {issueCreated
              ? `AI-generated Airflow DAG for GitLab Issue #${alert?.gitlab_issue_id}`
              : 'Creating GitLab issue from triage results…'}
          </p>
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={() => navigate(`/alerts/${id}/review`)}
            className="btn-secondary flex items-center gap-2"
          >
            <ArrowLeft size={16} />
            Triage Review
          </button>
          {alert?.gitlab_issue_url && (
            <a
              href={alert.gitlab_issue_url}
              target="_blank"
              rel="noopener noreferrer"
              className="btn-secondary flex items-center gap-2"
            >
              <ExternalLink size={16} />
              GitLab Issue
            </a>
          )}
          <button
            onClick={() => navigate('/alerts/new')}
            className="btn-secondary flex items-center gap-2"
          >
            <PlusCircle size={16} />
            New Alert
          </button>
        </div>
      </div>

      {/* ── Phase 0: waiting for GitLab issue to be created ── */}
      {!issueCreated && !issueFailed && (
        <div className="grid grid-cols-2 gap-6">
          <LiveWorkflowView
            nodes={nodes}
            events={events}
            isConnected={isConnected}
            currentNode={currentNode}
          />
          <div className="card flex flex-col items-center justify-center py-12 text-center">
            <Loader size={32} className="text-blue-500 animate-spin mb-4" />
            <p className="text-main font-medium mb-1">Creating GitLab Issue</p>
            <p className="text-sm text-faint">
              The AI is finalising the draft and opening a GitLab issue.
              <br />This usually takes a few seconds.
            </p>
          </div>
        </div>
      )}

      {/* ── Issue creation failed ── */}
      {issueFailed && (
        <div className="card border border-red-900/50 text-center py-12">
          <AlertCircle size={32} className="text-red-400 mx-auto mb-4" />
          <p className="text-main font-medium mb-1">GitLab issue creation failed</p>
          <p className="text-sm text-faint mb-6">
            Check your GitLab token and project ID in the environment config.
          </p>
          <div className="flex gap-3 justify-center">
            <button onClick={() => navigate('/alerts')} className="btn-secondary">
              Back to Alerts
            </button>
            <button onClick={() => navigate('/alerts/new')} className="btn-primary flex items-center gap-2">
              <PlusCircle size={16} />
              Submit Another Alert
            </button>
          </div>
        </div>
      )}

      {/* ── Phase 1: issue created, resolution not yet started ── */}
      {issueCreated && !executionId && !historyLoading && runHistory.length === 0 && (
        <div className="card text-center py-12">
          <CheckCircle size={32} className="text-green-400 mx-auto mb-4" />
          <p className="text-lg font-semibold mb-1">
            GitLab Issue #{alert?.gitlab_issue_id} Created
          </p>
          <p className="text-dim text-sm mb-8">
            The AI will now generate an Airflow DAG config, validate it through 5 safety layers,
            and trigger a GitLab CI/CD pipeline to apply the fix.
          </p>
          <div className="flex gap-3 justify-center">
            <button
              onClick={() => triggerMutation.mutate()}
              disabled={triggerMutation.isPending}
              className="btn-primary flex items-center gap-2"
            >
              <Play size={16} />
              {triggerMutation.isPending ? 'Starting…' : 'Start Resolution Workflow'}
            </button>
            <button
              onClick={() => navigate('/alerts/new')}
              className="btn-secondary flex items-center gap-2"
            >
              <PlusCircle size={16} />
              Submit Another Alert
            </button>
          </div>
        </div>
      )}

      {/* ── Phase 2: resolution pipeline running ── */}
      {issueCreated && executionId && (
        <div className="grid grid-cols-2 gap-6">
          {/* Left: phase-split pipeline view + gate/done cards */}
          <div className="space-y-4">
            {!approvalGranted ? (
              <LiveWorkflowView
                nodes={nodes}
                events={events}
                isConnected={isConnected}
                currentNode={currentNode}
                allowedNodes={PHASE1_NODES}
                title="Planning & Compilation"
              />
            ) : (
              <LiveWorkflowView
                nodes={nodes}
                events={events}
                isConnected={isConnected}
                currentNode={currentNode}
                allowedNodes={PHASE2_NODES}
                title="Execution Pipeline"
              />
            )}

            {/* USER_INPUT_NODE gate — collect params that AI can't infer */}
            {needsUserInput && inputsNeeded.length > 0 && (
              <div className="card border border-blue-700/50">
                <div className="flex items-center gap-3 mb-3">
                  <FormInput size={20} className="text-blue-400" />
                  <h3 className="font-semibold text-blue-300">Human Input Required</h3>
                </div>
                <p className="text-sm text-dim mb-4">
                  The following parameters cannot be inferred automatically. Please provide them
                  before the resolution plan is compiled.
                </p>
                <div className="space-y-3 mb-4">
                  {inputsNeeded.map((item) => {
                    const key = `${item.step_id}.${item.param}`
                    return (
                      <div key={key}>
                        <label className="block text-xs font-medium text-blue-200 mb-1">
                          {item.param}
                        </label>
                        <p className="text-xs text-faint mb-1">{item.prompt}</p>
                        <input
                          type="text"
                          className="w-full px-3 py-2 bg-elevated border border-dim rounded-lg text-sm text-main focus:outline-none focus:border-blue-500"
                          placeholder={`Enter ${item.param}…`}
                          value={userInputValues[key] ?? ''}
                          onChange={(e) =>
                            setUserInputValues((prev) => ({ ...prev, [key]: e.target.value }))
                          }
                        />
                      </div>
                    )
                  })}
                </div>
                <button
                  onClick={() => userInputMutation.mutate()}
                  disabled={
                    userInputMutation.isPending ||
                    inputsNeeded.some((item) => !userInputValues[`${item.step_id}.${item.param}`]?.trim())
                  }
                  className="btn-primary w-full flex items-center justify-center gap-2 bg-blue-700 hover:bg-blue-600 disabled:opacity-50"
                >
                  <FormInput size={16} />
                  {userInputMutation.isPending ? 'Submitting…' : 'Submit & Continue Compilation'}
                </button>
              </div>
            )}

            {/* APPROVAL_NODE human gate — only shown when Phase 2 hasn't started */}
            {approvalEvent && !approvalGranted && (
              <div className="card border border-yellow-700/50">
                <div className="flex items-center gap-3 mb-3">
                  <UserCheck size={20} className="text-yellow-400" />
                  <h3 className="font-semibold text-yellow-300">Approve DAG Execution</h3>
                </div>
                <p className="text-sm text-dim mb-4">
                  Review the compiled DAG config below, then approve to trigger the GitLab
                  pipeline. This gate only runs on the first execution.
                </p>
                {approvalEvent.data && (
                  <div className="p-3 bg-elevated rounded-lg text-xs mb-4 space-y-1">
                    <p className="text-dim">
                      DAG ID:{' '}
                      <span className="font-mono text-blue-300">
                        {String(approvalEvent.data.dag_id || '—')}
                      </span>
                    </p>
                    <p className="text-dim">
                      Steps:{' '}
                      <span className="text-main">{String(approvalEvent.data.steps ?? '—')}</span>
                    </p>
                  </div>
                )}
                <button
                  onClick={() => approvalMutation.mutate()}
                  disabled={approvalMutation.isPending}
                  className="btn-primary w-full flex items-center justify-center gap-2 bg-yellow-700 hover:bg-yellow-600"
                >
                  <UserCheck size={16} />
                  {approvalMutation.isPending ? 'Approving…' : 'Approve & Execute Pipeline'}
                </button>
              </div>
            )}

            {/* Feedback loop indicator — only relevant once Phase 2 is running */}
            {approvalGranted && nodes['FIX_NODE'] && (
              <div className="card border border-purple-900/50">
                <div className="flex items-center gap-3 mb-2">
                  <RefreshCw size={16} className="text-purple-400" />
                  <h3 className="text-sm font-semibold text-purple-300">Auto-Correction Loop</h3>
                </div>
                <p className="text-xs text-dim">
                  Validation errors found — AI is automatically fixing the DAG config and
                  re-validating. Retry{' '}
                  <span className="text-purple-300 font-medium">
                    {String(nodes['FIX_NODE'].data.attempt ?? '?')}
                  </span>{' '}
                  / 3
                </p>
                {Array.isArray(nodes['FIX_NODE'].data.errors) && (
                  <ul className="mt-2 space-y-0.5">
                    {(nodes['FIX_NODE'].data.errors as string[]).slice(0, 3).map((e, i) => (
                      <li key={i} className="text-xs text-red-400 flex gap-1.5">
                        <span>•</span>{e}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {/* Done — actions */}
            {isDone && (
              <div className="card text-center py-6">
                {execStatus?.status === 'success' ? (
                  <CheckCircle size={28} className="text-green-400 mx-auto mb-3" />
                ) : (
                  <XCircle size={28} className="text-red-400 mx-auto mb-3" />
                )}
                <p className="font-semibold mb-4">
                  {execStatus?.status === 'success' ? 'Resolution Complete' : 'Resolution Failed'}
                </p>
                <div className="flex gap-3 justify-center flex-wrap">
                  <button
                    onClick={() => navigate('/alerts')}
                    className="btn-secondary"
                  >
                    All Alerts
                  </button>
                  {rerunButton}
                  <button
                    onClick={() => navigate('/alerts/new')}
                    className="btn-secondary flex items-center gap-2"
                  >
                    <PlusCircle size={16} />
                    New Alert
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Right: execution details */}
          <div className="space-y-4">
            {/* Branch + MR */}
            {(execStatus?.branch_name != null || nodeBranch != null) && (
              <div className="card">
                <h2 className="font-semibold mb-3">{'GitLab Branch & MR'}</h2>
                <div className="space-y-2 text-sm">
                  {(execStatus?.branch_name != null || nodeBranch != null) && (
                    <div className="flex items-center gap-2 text-main">
                      <GitBranch size={14} className="text-blue-400 flex-shrink-0" />
                      <span className="font-mono text-blue-300 break-all">
                        {execStatus?.branch_name ?? nodeBranch ?? '—'}
                      </span>
                    </div>
                  )}
                  {(execStatus?.mr_url != null || nodeMrUrl != null) && (
                    <a
                      href={execStatus?.mr_url ?? nodeMrUrl ?? '#'}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="flex items-center gap-2 text-green-400 hover:text-green-300"
                    >
                      <GitMerge size={14} className="flex-shrink-0" />
                      View Merge Request
                      <ExternalLink size={12} />
                    </a>
                  )}
                  {dagFile !== null && (
                    <p className="text-xs text-faint flex items-center gap-1.5">
                      <span className="text-dim">DAG:</span>
                      <span className="font-mono">{dagFile}</span>
                    </p>
                  )}
                </div>
              </div>
            )}

            {/* Status */}
            <div className="card">
              <div className="flex items-center justify-between mb-4">
                <h2 className="font-semibold">Execution Status</h2>
                {execStatus?.status && (
                  <span className={clsx('badge', STATUS_STYLES[execStatus.status] || 'bg-elevated text-dim')}>
                    {fmtStatus(execStatus.status)}
                  </span>
                )}
              </div>
              <div className="grid grid-cols-3 gap-4 text-sm">
                <div>
                  <p className="text-xs text-faint mb-1">Pipeline</p>
                  <p className="font-mono">{execStatus?.pipeline_id ?? '—'}</p>
                </div>
                <div>
                  <p className="text-xs text-faint mb-1">Retries</p>
                  <p>{execStatus?.retry_count ?? 0} / 3</p>
                </div>
                <div>
                  <p className="text-xs text-faint mb-1">Validation</p>
                  {!execStatus ? (
                    <p>—</p>
                  ) : execStatus.validation_errors.length === 0 ? (
                    <p className="text-green-400">Passed</p>
                  ) : (
                    <p className="text-red-400">{execStatus.validation_errors.length} errors</p>
                  )}
                </div>
              </div>
            </div>

            {/* Resolution plan */}
            {nodes['PLANNER_NODE']?.status === 'complete' && (
              <div className="card">
                <h2 className="font-semibold mb-3">Resolution Plan</h2>
                <div className="space-y-2 text-sm">
                  <Row label="Steps" value={String(nodes['PLANNER_NODE'].data.steps ?? '—')} />
                  <Row label="Risk Level" value={String(nodes['PLANNER_NODE'].data.risk_level ?? '—')} />
                  <Row
                    label="Approval Required"
                    value={String(nodes['PLANNER_NODE'].data.requires_approval ?? '—')}
                  />
                </div>
              </div>
            )}

            {/* Generated DAG config — summary + editor toggle */}
            {nodes['GENERATOR_NODE']?.status === 'complete' && !approvalGranted && (
              <div className="card">
                <div className="flex items-center justify-between mb-3">
                  <h2 className="font-semibold">Generated DAG Config</h2>
                  {execStatus?.dag_config && Object.keys(execStatus.dag_config).length > 0 && (
                    <button
                      onClick={() => setShowDagEditor((v) => !v)}
                      className="btn-secondary flex items-center gap-1.5 text-xs"
                    >
                      <Pencil size={12} />
                      {showDagEditor ? 'Hide Editor' : 'Edit in DAG Editor'}
                    </button>
                  )}
                </div>

                {!showDagEditor && (
                  <div className="space-y-2 text-sm">
                    <Row
                      label="DAG ID"
                      value={
                        <span className="font-mono text-blue-400">
                          {String(nodes['GENERATOR_NODE'].data.dag_id ?? '—')}
                        </span>
                      }
                    />
                    <Row label="Steps" value={String(nodes['GENERATOR_NODE'].data.steps ?? '—')} />
                    <Row
                      label="Operators"
                      value={
                        Array.isArray(nodes['GENERATOR_NODE'].data.operators)
                          ? (nodes['GENERATOR_NODE'].data.operators as string[]).join(', ')
                          : '—'
                      }
                    />
                  </div>
                )}

                {showDagEditor && execStatus?.dag_config && (
                  <DagEditor
                    initialConfig={execStatus.dag_config as unknown as DagConfigShape}
                    onSave={(cfg) => updateConfigMutation.mutate(cfg)}
                    onCancel={() => setShowDagEditor(false)}
                    isSaving={updateConfigMutation.isPending}
                  />
                )}
              </div>
            )}

            {/* Compiled DAG info */}
            {nodes['COMPILER_NODE']?.status === 'complete' && (
              <div className="card">
                <h2 className="font-semibold mb-2">Compiled Airflow DAG</h2>
                <p className="text-sm text-dim">
                  <span className="text-main font-medium">
                    {String(nodes['COMPILER_NODE'].data.lines ?? '—')}
                  </span>{' '}
                  lines of Python generated from JSON config
                </p>
              </div>
            )}

            {/* Validation errors (from validator node or exec status) */}
            {(nodes['VALIDATOR_NODE']?.status === 'error' || (execStatus?.validation_errors?.length ?? 0) > 0) && (
              <div className="card border border-red-900/40">
                <h2 className="font-semibold text-red-400 mb-3">Validation Errors</h2>
                <ul className="space-y-1.5">
                  {(execStatus?.validation_errors ?? (nodes['VALIDATOR_NODE']?.data?.errors as string[] ?? [])).map(
                    (err, i) => (
                      <li key={i} className="text-sm text-red-300 flex items-start gap-2">
                        <AlertCircle size={13} className="mt-0.5 flex-shrink-0" />
                        {err}
                      </li>
                    ),
                  )}
                </ul>
              </div>
            )}

            {/* Pipeline execution logs */}
            {Array.isArray(execStatus?.execution_logs) && execStatus.execution_logs.length > 0 && (
              <div className="card">
                <h2 className="font-semibold mb-4">Pipeline Execution Logs</h2>
                <div className="space-y-3">
                  {execStatus.execution_logs.map((log, i) => (
                    <div key={i} className="p-3 bg-elevated rounded-lg">
                      <div className="flex items-center gap-3 mb-1.5">
                        {log.analysis.resolution_confirmed ? (
                          <CheckCircle size={15} className="text-green-400 flex-shrink-0" />
                        ) : (
                          <XCircle size={15} className="text-red-400 flex-shrink-0" />
                        )}
                        <span className="text-sm font-medium">Pipeline #{log.pipeline_id}</span>
                        <span className="badge bg-gray-700 text-main text-xs">{log.status}</span>
                      </div>
                      <p className="text-sm text-main">{log.analysis.summary}</p>
                      {log.analysis.failure_reason && (
                        <p className="text-xs text-red-400 mt-1.5">
                          Failure: {log.analysis.failure_reason}
                        </p>
                      )}
                      {log.analysis.is_retryable && log.analysis.retry_suggestion && (
                        <p className="text-xs text-yellow-400 mt-1">
                          Retry hint: {log.analysis.retry_suggestion}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Log analyzer summary */}
            {nodes['LOG_ANALYZER_NODE']?.status === 'complete' && (
              <div className="card">
                <h2 className="font-semibold mb-3">AI Log Analysis</h2>
                <div className="space-y-2 text-sm">
                  <Row
                    label="Pipeline Status"
                    value={String(nodes['LOG_ANALYZER_NODE'].data.pipeline_status ?? '—')}
                  />
                  <Row
                    label="Resolved"
                    value={
                      <span className={nodes['LOG_ANALYZER_NODE'].data.resolved ? 'text-green-400' : 'text-red-400'}>
                        {nodes['LOG_ANALYZER_NODE'].data.resolved ? 'Yes' : 'No'}
                      </span>
                    }
                  />
                  {Boolean(nodes['LOG_ANALYZER_NODE'].data.summary) && (
                    <p className="text-dim text-xs pt-1">
                      {String(nodes['LOG_ANALYZER_NODE'].data.summary)}
                    </p>
                  )}
                  {Boolean(nodes['LOG_ANALYZER_NODE'].data.failure_reason) && (
                    <p className="text-xs text-red-400">
                      {String(nodes['LOG_ANALYZER_NODE'].data.failure_reason)}
                    </p>
                  )}
                  {Boolean(nodes['LOG_ANALYZER_NODE'].data.retryable) && (
                    <p className="text-xs text-yellow-400">
                      Retryable — AI fix loop will run
                    </p>
                  )}
                </div>
              </div>
            )}

            {/* Run history */}
            {runHistory.length > 0 && (
              <div className="card">
                <h2 className="font-semibold mb-3 flex items-center gap-2">
                  <Clock size={15} className="text-dim" />
                  Run History
                </h2>
                <div className="space-y-1">
                  {runHistory.map((run: ExecutionSummary) => {
                    const isActive = run.execution_id === executionId
                    const statusStyle = STATUS_STYLES[run.status] ?? 'bg-elevated text-dim'
                    const ts = run.created_at
                      ? new Date(run.created_at).toLocaleString(undefined, {
                          month: 'short', day: 'numeric',
                          hour: '2-digit', minute: '2-digit',
                        })
                      : '—'
                    return (
                      <button
                        key={run.execution_id}
                        onClick={() => setSearchParams({ run: run.execution_id }, { replace: true })}
                        className={clsx(
                          'w-full text-left px-3 py-2 rounded-lg flex items-center gap-3 text-sm transition-colors',
                          isActive ? 'bg-blue-600/15 border border-blue-500/30' : 'hover:bg-elevated',
                        )}
                      >
                        <span className={clsx('badge text-xs flex-shrink-0', statusStyle)}>
                          {fmtStatus(run.status)}
                        </span>
                        <span className="text-dim text-xs flex-shrink-0">{ts}</span>
                        {run.branch_name && (
                          <span className="font-mono text-xs text-faint truncate">
                            {run.branch_name}
                          </span>
                        )}
                        {run.retry_count > 0 && (
                          <span className="ml-auto text-xs text-faint flex-shrink-0">
                            {run.retry_count} retr{run.retry_count === 1 ? 'y' : 'ies'}
                          </span>
                        )}
                      </button>
                    )
                  })}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex justify-between">
      <span className="text-faint">{label}</span>
      <span className="text-main">{value}</span>
    </div>
  )
}
