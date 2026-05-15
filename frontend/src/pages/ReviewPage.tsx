import { useParams, useNavigate } from 'react-router-dom'
import { useQuery, useMutation } from '@tanstack/react-query'
import { useState, useEffect, useRef } from 'react'
import {
  Check, X, MessageSquare, RotateCcw, Loader, ExternalLink,
  ChevronDown, ChevronUp, RefreshCw, ArrowRight,
} from 'lucide-react'
import toast from 'react-hot-toast'
import { alertsApi, TriageApproval, TriageStatus } from '../api/alerts'
import SeverityBadge from '../components/SeverityBadge'
import ConfidenceBar from '../components/ConfidenceBar'
import LiveWorkflowView from '../components/LiveWorkflowView'
import { useWorkflowStream, NodeState, NodeStatus, WorkflowEvent } from '../hooks/useWorkflowStream'

type UIMode = 'review' | 'feedback' | 'reanalyzing'

interface FeedbackRound {
  iteration: number
  feedback: string
  at: string
}

// Only show triage-phase nodes in the pipeline view on this page.
// Resolution nodes share the same WebSocket room and must be filtered out.
const TRIAGE_NODES = new Set([
  'INGEST_NODE',
  'CONTEXT_AGGREGATION_NODE',
  'CLASSIFICATION_NODE',
  'SIMILARITY_SEARCH_NODE',
  'ROOT_CAUSE_NODE',
  'DRAFT_GENERATION_NODE',
  'USER_REVIEW_NODE',
  'ISSUE_CREATION_NODE',
])

function capitalize(s: string): string {
  if (!s) return s
  return s.charAt(0).toUpperCase() + s.slice(1)
}

// Build pipeline nodes directly from REST API data so the pipeline is always
// visible immediately — no WebSocket delay on page load.
function buildSyntheticPipeline(triage: TriageStatus): {
  nodes: Record<string, NodeState>
  events: WorkflowEvent[]
} {
  const makeNode = (status: NodeStatus, data: Record<string, unknown> = {}): NodeState => ({
    name: '',
    status,
    data,
  })

  const syntheticNodes: Record<string, NodeState> = {}

  syntheticNodes['INGEST_NODE'] = makeNode('complete', { msg: 'Alert normalised' })
  syntheticNodes['CONTEXT_AGGREGATION_NODE'] = makeNode('complete', { msg: 'Context collected' })

  if (triage.classification) {
    const cls = triage.classification as Record<string, unknown>
    syntheticNodes['CLASSIFICATION_NODE'] = makeNode('complete', {
      classification: String(cls.full || `${cls.category}.${cls.subcategory}`),
      severity: String(cls.severity || ''),
    })
  }

  if (triage.similar_incidents !== null && triage.similar_incidents !== undefined) {
    syntheticNodes['SIMILARITY_SEARCH_NODE'] = makeNode('complete', {
      found: triage.similar_incidents.length,
      top_match: (triage.similar_incidents[0] as Record<string, unknown>)?.title ?? null,
    })
  }

  if (triage.root_cause) {
    const rc = triage.root_cause as Record<string, unknown>
    syntheticNodes['ROOT_CAUSE_NODE'] = makeNode('complete', {
      root_cause: String(rc.primary_cause || ''),
      confidence: triage.confidence ?? 0,
    })
  }

  if (triage.draft_issue) {
    const di = triage.draft_issue as Record<string, unknown>
    syntheticNodes['DRAFT_GENERATION_NODE'] = makeNode('complete', {
      title: String(di.title || ''),
      priority: String(di.priority || ''),
    })
  }

  // If issue already created, show that node too
  if (triage.gitlab_issue_id) {
    syntheticNodes['ISSUE_CREATION_NODE'] = makeNode('complete', {
      msg: `Issue #${triage.gitlab_issue_id} created`,
    })
  } else {
    syntheticNodes['USER_REVIEW_NODE'] = makeNode('checkpoint', {
      msg: 'Awaiting your review',
      confidence: triage.confidence ?? 0,
    })
  }

  const ORDER = [
    'INGEST_NODE',
    'CONTEXT_AGGREGATION_NODE',
    'CLASSIFICATION_NODE',
    'SIMILARITY_SEARCH_NODE',
    'ROOT_CAUSE_NODE',
    'DRAFT_GENERATION_NODE',
    'USER_REVIEW_NODE',
    'ISSUE_CREATION_NODE',
  ]

  let idCounter = -1
  const syntheticEvents: WorkflowEvent[] = []
  for (const name of ORDER) {
    const node = syntheticNodes[name]
    if (!node) continue
    if (node.status === 'checkpoint') {
      syntheticEvents.push({ id: idCounter--, type: 'checkpoint', node: name, data: node.data, timestamp: '' })
    } else {
      syntheticEvents.push({ id: idCounter--, type: 'node_start', node: name, data: {}, timestamp: '' })
      syntheticEvents.push({ id: idCounter--, type: 'node_complete', node: name, data: node.data, timestamp: '' })
    }
  }

  return { nodes: syntheticNodes, events: syntheticEvents }
}

export default function ReviewPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()

  const [mode, setMode] = useState<UIMode>('review')
  const [feedback, setFeedback] = useState('')
  const [notes, setNotes] = useState('')
  const [history, setHistory] = useState<FeedbackRound[]>([])
  const [showDraftDesc, setShowDraftDesc] = useState(false)
  const prevStatusRef = useRef<string | undefined>(undefined)

  const isReanalyzing = mode === 'reanalyzing'

  // Fetch triage status
  const { data: triage, isLoading, refetch } = useQuery({
    queryKey: ['triage', id],
    queryFn: () => alertsApi.getTriageStatus(id!),
    enabled: !!id,
    refetchInterval: isReanalyzing ? 2000 : false,
  })

  // Fetch full alert (needed for rerun and severity fallback)
  const { data: alert } = useQuery({
    queryKey: ['alert', id],
    queryFn: () => alertsApi.get(id!),
    enabled: !!id,
  })

  const { events: wsEvents, nodes: wsNodes, isConnected, currentNode } = useWorkflowStream(id ?? null)

  const { nodes: syntheticNodes, events: syntheticEvents } =
    triage ? buildSyntheticPipeline(triage) : { nodes: {} as ReturnType<typeof buildSyntheticPipeline>['nodes'], events: [] as ReturnType<typeof buildSyntheticPipeline>['events'] }

  const hasWsData = wsEvents.length > 0
  const events = hasWsData ? wsEvents : syntheticEvents
  const nodes  = hasWsData ? wsNodes  : syntheticNodes

  // An alert is read-only once the issue has been created (it's past the review stage)
  const isReadOnly = triage
    ? (triage.status === 'issue_created' || triage.status === 'resolved' || triage.status === 'resolving' || !!triage.gitlab_issue_id)
    : false

  // Detect transition from triaging → triaged (re-analysis finished)
  useEffect(() => {
    const prev = prevStatusRef.current
    prevStatusRef.current = triage?.status
    if (prev === 'triaging' && triage?.status === 'triaged' && isReanalyzing) {
      setMode('review')
      refetch()
      toast.success('Re-analysis complete — review the updated draft')
    }
  }, [triage?.status, isReanalyzing, refetch])

  useEffect(() => {
    if (triage?.status === 'triaging' && mode === 'review') {
      setMode('reanalyzing')
    }
  }, [triage?.status]) // eslint-disable-line react-hooks/exhaustive-deps

  const approveMutation = useMutation({
    mutationFn: (approval: TriageApproval) => alertsApi.approveTriage(id!, approval),
    onSuccess: (_result: { status: string; alert_id: string }, vars: TriageApproval) => {
      if (vars.approval_status === 'approved') {
        toast.success('Approved — creating GitLab issue')
        navigate(`/alerts/${id}/resolution`)
      } else if (vars.approval_status === 'rejected') {
        toast('Alert cancelled', { icon: '🚫' })
        navigate('/alerts')
      } else if (vars.approval_status === 'edited') {
        const iteration = (triage?.re_analysis_count ?? 0) + 1
        setHistory((prev: FeedbackRound[]) => [
          ...prev,
          { iteration, feedback: feedback.trim(), at: new Date().toLocaleTimeString() },
        ])
        setFeedback('')
        setMode('reanalyzing')
        toast('Feedback submitted — re-analysing…', { icon: '🔄' })
      }
    },
    onError: () => toast.error('Action failed — please try again'),
  })

  // Rerun: create a new alert with same context and navigate to it
  const rerunMutation = useMutation({
    mutationFn: () => {
      const draft = triage?.draft_issue as Record<string, unknown> | null
      const draftTitle = draft ? String(draft.title || '') : ''
      const draftDesc = draft ? String(draft.description || '') : ''
      const rootCause = triage?.root_cause as Record<string, unknown> | null
      const rc = rootCause ? String(rootCause.primary_cause || '') : ''

      const additionalContext = [
        draftTitle ? `Previous issue title: ${draftTitle}` : '',
        rc ? `Root cause: ${rc}` : '',
        draftDesc ? `Previous issue description:\n${draftDesc}` : '',
      ].filter(Boolean).join('\n\n')

      return alertsApi.createManual({
        title: alert?.title || 'Rerun: ' + (draftTitle || 'Alert'),
        description: alert?.title || draftTitle || 'Rerun of previous alert',
        severity: (alert?.severity as 'critical' | 'high' | 'medium' | 'low') || 'medium',
        affected_service: alert?.affected_service || undefined,
        affected_environment: alert?.affected_environment || undefined,
        additional_context: additionalContext,
      })
    },
    onSuccess: (newAlert) => {
      toast.success('New alert created — starting triage')
      navigate(`/alerts/${newAlert.id}/processing`)
    },
    onError: () => toast.error('Failed to create rerun alert'),
  })

  const handleSendFeedback = () => {
    if (!feedback.trim()) {
      toast.error('Please describe what needs to change')
      return
    }
    approveMutation.mutate({
      approval_status: 'edited',
      user_edits: {},
      feedback: feedback.trim(),
      reviewer_notes: notes || undefined,
    })
  }

  const handleApprove = () => {
    approveMutation.mutate({
      approval_status: 'approved',
      user_edits: {},
      reviewer_notes: notes || undefined,
    })
  }

  const handleCancel = () => {
    approveMutation.mutate({
      approval_status: 'rejected',
      user_edits: {},
      reviewer_notes: notes || undefined,
    })
  }

  if (isLoading) {
    return (
      <div className="flex items-center justify-center h-full p-8">
        <Loader size={24} className="text-blue-500 animate-spin mr-3" />
        <span className="text-dim">Loading triage results…</span>
      </div>
    )
  }
  if (!triage) return <div className="p-8 text-red-400">Triage data not found</div>

  const classification = triage.classification as Record<string, unknown> | null
  const rootCause = triage.root_cause as Record<string, unknown> | null
  const draft = triage.draft_issue as Record<string, unknown> | null
  const iteration = (triage.re_analysis_count ?? 0) + 1
  // Severity: prefer from classification, fall back to alert field
  const severity = String(classification?.severity || alert?.severity || '')

  return (
    <div className="max-w-6xl mx-auto p-8">
      {/* ── Header ── */}
      <div className="flex items-start justify-between mb-8">
        <div>
          <div className="flex items-center gap-3 mb-1">
            <h1 className="text-2xl font-bold">
              {isReadOnly ? 'Alert Triage Result' : 'Review AI Draft'}
            </h1>
            {/* Only show iteration badge during active review sessions */}
            {!isReadOnly && iteration > 1 && (
              <span className="px-2.5 py-0.5 rounded-full text-xs font-medium bg-purple-500/20 text-purple-300 border border-purple-500/30">
                Iteration #{iteration}
              </span>
            )}
          </div>
          <p className="text-dim">
            {isReadOnly
              ? `Triage completed · GitLab Issue #${triage.gitlab_issue_id} created`
              : mode === 'reanalyzing'
              ? 'AI is re-analysing based on your feedback…'
              : 'Approve to create the GitLab issue, or send feedback to refine the draft'}
          </p>
        </div>

        {/* Actions — differ between read-only and active review */}
        {isReadOnly ? (
          <div className="flex gap-2">
            {triage.gitlab_issue_url && (
              <a
                href={triage.gitlab_issue_url}
                target="_blank"
                rel="noopener noreferrer"
                className="btn-secondary flex items-center gap-2 text-sm"
              >
                <ExternalLink size={15} />
                GitLab Issue #{triage.gitlab_issue_id}
              </a>
            )}
            <button
              onClick={() => navigate(`/alerts/${id}/resolution`)}
              className="btn-secondary flex items-center gap-2 text-sm"
            >
              <ArrowRight size={15} />
              View Resolution
            </button>
            <button
              onClick={() => rerunMutation.mutate()}
              disabled={rerunMutation.isPending}
              className="btn-primary flex items-center gap-2 text-sm"
            >
              <RefreshCw size={15} className={rerunMutation.isPending ? 'animate-spin' : ''} />
              {rerunMutation.isPending ? 'Creating…' : 'Rerun'}
            </button>
          </div>
        ) : (
          <>
            {mode === 'review' && (
              <div className="flex gap-2">
                <button
                  onClick={() => setMode('feedback')}
                  disabled={approveMutation.isPending}
                  className="btn-secondary flex items-center gap-2 text-sm"
                >
                  <MessageSquare size={15} />
                  Send Feedback
                </button>
                <button
                  onClick={handleApprove}
                  disabled={approveMutation.isPending}
                  className="btn-primary flex items-center gap-2 bg-green-700 hover:bg-green-600 text-sm"
                >
                  <Check size={15} />
                  {approveMutation.isPending ? 'Processing…' : 'Approve & Create Issue'}
                </button>
              </div>
            )}
            {mode === 'feedback' && (
              <button
                onClick={() => setMode('review')}
                className="btn-secondary text-sm"
              >
                ← Back to review
              </button>
            )}
          </>
        )}
      </div>

      {/* ── Re-analyzing state ── */}
      {mode === 'reanalyzing' && (
        <div className="mb-6 p-4 bg-blue-500/10 border border-blue-500/30 rounded-xl flex items-center gap-4">
          <Loader size={20} className="text-blue-400 animate-spin flex-shrink-0" />
          <div>
            <p className="text-sm font-medium text-blue-300">Re-analysing based on your feedback</p>
            <p className="text-xs text-faint mt-0.5">
              The AI is revisiting the root cause and regenerating the issue draft. This usually takes 15–30 seconds.
            </p>
          </div>
        </div>
      )}

      {/* ── Feedback history thread ── */}
      {history.length > 0 && (
        <div className="mb-6 space-y-2">
          {history.map((round: FeedbackRound) => (
            <div
              key={round.iteration}
              className="px-4 py-3 bg-elevated/60 border border-dim/50 rounded-lg flex items-start gap-3"
            >
              <RotateCcw size={14} className="text-purple-400 flex-shrink-0 mt-0.5" />
              <div>
                <p className="text-xs text-purple-400 font-medium mb-0.5">
                  Iteration #{round.iteration} feedback · {round.at}
                </p>
                <p className="text-sm text-main">{round.feedback}</p>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* ── Main grid: pipeline + analysis ── */}
      <div className="grid grid-cols-2 gap-6 mb-6">
        {/* Pipeline — filtered to triage nodes only */}
        <LiveWorkflowView
          nodes={nodes}
          events={events}
          isConnected={isConnected}
          currentNode={currentNode}
          allowedNodes={TRIAGE_NODES}
          title="Triage Pipeline"
        />

        {/* Analysis details */}
        <div className="space-y-4">
          {/* Confidence */}
          <div className="card">
            <h2 className="font-semibold mb-3 text-sm">AI Confidence</h2>
            <ConfidenceBar confidence={triage.confidence} />
          </div>

          {/* Classification */}
          {classification && (
            <div className="card">
              <h2 className="font-semibold mb-3 text-sm">Classification</h2>
              <div className="grid grid-cols-2 gap-3">
                <Field label="Category" value={capitalize(String(classification.category || '—'))} />
                <Field label="Subcategory" value={capitalize(String(classification.subcategory || '—'))} />
                <div>
                  <p className="text-xs text-faint mb-1">Severity</p>
                  {severity ? (
                    <SeverityBadge severity={severity.toLowerCase()} />
                  ) : (
                    <span className="text-sm text-main">—</span>
                  )}
                </div>
                <Field
                  label="Components"
                  value={
                    Array.isArray(classification.affected_components)
                      ? (classification.affected_components as string[]).map(capitalize).join(', ')
                      : '—'
                  }
                />
              </div>
              {Boolean(classification.reasoning) && (
                <div className="mt-3 pt-3 border-t border-dim">
                  <p className="text-xs text-faint mb-1">Reasoning</p>
                  <p className="text-xs text-dim">{String(classification.reasoning)}</p>
                </div>
              )}
            </div>
          )}

          {/* Root cause */}
          {rootCause && (
            <div className="card">
              <h2 className="font-semibold mb-3 text-sm">Root Cause</h2>
              <p className="text-sm font-medium text-orange-300 mb-2">
                {String(rootCause.primary_cause || '—')}
              </p>
              <p className="text-xs text-dim">{String(rootCause.impact_assessment || '')}</p>
              {Array.isArray(rootCause.contributing_factors) && rootCause.contributing_factors.length > 0 && (
                <ul className="mt-2 space-y-1">
                  {(rootCause.contributing_factors as string[]).map((f, i) => (
                    <li key={i} className="text-xs text-dim flex items-start gap-2">
                      <span className="text-blue-400 mt-0.5">•</span>
                      {f}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {/* Similar incidents */}
          {triage.similar_incidents && triage.similar_incidents.length > 0 && (
            <div className="card">
              <h2 className="font-semibold mb-3 text-sm">Similar Past Incidents</h2>
              <div className="space-y-2">
                {(triage.similar_incidents as Record<string, unknown>[]).slice(0, 3).map((inc, i) => (
                  <div key={i} className="p-2.5 bg-elevated rounded-lg space-y-1.5">
                    <p className="text-xs font-medium">{String(inc.title || '—')}</p>
                    <div className="flex items-center justify-between">
                      <span className="text-xs text-faint">
                        {Math.round(Number(inc.similarity) * 100)}% similar
                      </span>
                      <div className="flex items-center gap-2">
                        {Boolean(inc.resolution) && (
                          <span className="text-xs text-green-400">Has resolution</span>
                        )}
                        {Boolean(inc.gitlab_issue_url) && (
                          <a
                            href={String(inc.gitlab_issue_url)}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-xs text-blue-400 hover:text-blue-300 flex items-center gap-1 transition-colors"
                          >
                            <ExternalLink size={10} />
                            #{inc.gitlab_issue_id != null ? String(inc.gitlab_issue_id) : 'View Issue'}
                          </a>
                        )}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* ── Draft issue preview ── */}
      {draft && (
        <div className="card mb-6">
          <div className="flex items-start justify-between mb-3">
            <h2 className="font-semibold">Issue Draft</h2>
            <div className="flex items-center gap-2">
              {Boolean(draft.priority) && (
                <span className="text-xs px-2 py-0.5 rounded bg-elevated text-dim capitalize">
                  {String(draft.priority)}
                </span>
              )}
              {Array.isArray(draft.labels) && (draft.labels as string[]).slice(0, 3).map((l: string) => (
                <span key={l} className="text-xs px-2 py-0.5 rounded bg-blue-500/20 text-blue-300">
                  {l}
                </span>
              ))}
            </div>
          </div>
          <p className="font-medium text-main mb-3">{String(draft.title || '—')}</p>
          {Boolean(draft.description) && (
            <>
              <div className={`text-xs text-dim whitespace-pre-wrap font-mono ${!showDraftDesc ? 'line-clamp-4' : ''}`}>
                {String(draft.description)}
              </div>
              <button
                onClick={() => setShowDraftDesc((v) => !v)}
                className="mt-2 flex items-center gap-1 text-xs text-blue-400 hover:text-blue-300"
              >
                {showDraftDesc ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
                {showDraftDesc ? 'Show less' : 'Show full description'}
              </button>
            </>
          )}
          {Boolean(draft.estimated_resolution_time) && (
            <p className="text-xs text-faint mt-3">
              Estimated resolution: {String(draft.estimated_resolution_time)}
            </p>
          )}
        </div>
      )}

      {/* ── Feedback panel (active review only) ── */}
      {!isReadOnly && mode === 'feedback' && (
        <div className="card mb-6 border border-purple-500/30">
          <h2 className="font-semibold mb-1">Send Feedback to AI</h2>
          <p className="text-xs text-faint mb-4">
            Describe what's wrong or what to change. The AI will re-analyse and generate a new draft.
          </p>
          <textarea
            rows={5}
            autoFocus
            className="input resize-none mb-4"
            placeholder="e.g. The root cause is incorrect — this is actually a database connection pool exhaustion issue, not a CPU problem…"
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
          />
          <div className="flex items-center justify-between">
            <button
              onClick={handleCancel}
              disabled={approveMutation.isPending}
              className="btn-secondary flex items-center gap-2 text-sm text-red-400 hover:text-red-300 border-red-900/50"
            >
              <X size={14} />
              Cancel Alert
            </button>
            <div className="flex gap-2">
              <button
                onClick={() => setMode('review')}
                className="btn-secondary text-sm"
              >
                Back
              </button>
              <button
                onClick={handleSendFeedback}
                disabled={approveMutation.isPending || !feedback.trim()}
                className="btn-primary flex items-center gap-2 text-sm"
              >
                <RotateCcw size={14} />
                {approveMutation.isPending ? 'Submitting…' : 'Submit Feedback'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── Reviewer notes + final actions (active review only) ── */}
      {!isReadOnly && mode === 'review' && (
        <div className="card">
          <div className="flex items-start justify-between gap-6">
            <div className="flex-1">
              <h2 className="font-semibold mb-2 text-sm">Reviewer Notes</h2>
              <textarea
                rows={2}
                className="input resize-none"
                placeholder="Optional notes for audit trail…"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
              />
            </div>
            <div className="flex flex-col gap-2 pt-6 flex-shrink-0">
              <button
                onClick={handleApprove}
                disabled={approveMutation.isPending}
                className="btn-primary flex items-center gap-2 bg-green-700 hover:bg-green-600 whitespace-nowrap"
              >
                <Check size={16} />
                Approve & Create Issue
              </button>
              <button
                onClick={() => setMode('feedback')}
                disabled={approveMutation.isPending}
                className="btn-secondary flex items-center gap-2 whitespace-nowrap"
              >
                <MessageSquare size={16} />
                Send Feedback
              </button>
              <button
                onClick={handleCancel}
                disabled={approveMutation.isPending}
                className="text-xs text-faint hover:text-red-400 transition-colors text-center py-1"
              >
                Cancel Alert
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="text-xs text-faint mb-1">{label}</p>
      <p className="text-sm text-main">{value || '—'}</p>
    </div>
  )
}
