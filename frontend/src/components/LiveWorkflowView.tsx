/**
 * LiveWorkflowView
 * Renders real-time LangGraph node progress streamed over WebSocket.
 * Shows: node status + key payload data for each node as it completes.
 */
import clsx from 'clsx'
import { Check, Loader, AlertCircle, Pause, ChevronDown, ChevronRight } from 'lucide-react'
import { useState } from 'react'
import { NodeState, WorkflowEvent } from '../hooks/useWorkflowStream'

const NODE_LABELS: Record<string, string> = {
  // Triage
  INGEST_NODE: 'Alert Ingested',
  CONTEXT_AGGREGATION_NODE: 'Context Aggregated',
  CLASSIFICATION_NODE: 'Alert Classified',
  SIMILARITY_SEARCH_NODE: 'Similar Incidents Found',
  ROOT_CAUSE_NODE: 'Root Cause Identified',
  DRAFT_GENERATION_NODE: 'Issue Draft Generated',
  USER_REVIEW_NODE: 'Awaiting Your Review',
  ISSUE_CREATION_NODE: 'GitLab Issue Created',
  // Resolution — Phase 1
  ISSUE_FETCH_NODE: 'Issue Fetched',
  PLANNER_NODE: 'Resolution Plan Created',
  GENERATOR_NODE: 'DAG Config Generated',
  USER_INPUT_NODE: 'Human Input Required',
  COMPILER_NODE: 'DAG Compiled',
  VALIDATOR_NODE: 'Config Validated',
  FIX_NODE: 'Errors Fixed',
  APPROVAL_NODE: 'Awaiting Approval',
  // Resolution — Phase 2
  EXECUTION_NODE: 'Pushing to GitLab',
  GITLAB_PIPELINE_NODE: 'CI Pipeline',
  AIRFLOW_DEPLOY_NODE: 'Deploying to Airflow',
  AIRFLOW_MONITOR_NODE: 'Airflow DAG Running',
  LOG_ANALYZER_NODE: 'Logs Analysed',
  UPDATE_ISSUE_NODE: 'Issue Updated',
  ESCALATE_NODE: 'Escalated to Human',
}

interface Props {
  nodes: Record<string, NodeState>
  events: WorkflowEvent[]
  isConnected: boolean
  currentNode: string | null
  /** When provided, only nodes in this set are rendered. */
  allowedNodes?: Set<string>
  title?: string
}

// Recovery nodes that run as part of the fix loop — kept green even when workflow fails
const RECOVERY_NODES = new Set(['FIX_NODE', 'COMPILER_NODE', 'VALIDATOR_NODE'])

export default function LiveWorkflowView({ nodes, events, isConnected, currentNode: _currentNode, allowedNodes, title = 'Live Pipeline' }: Props) {
  const [expandedNode, setExpandedNode] = useState<string | null>(null)

  // Ordered list from events stream (maintains execution order)
  const orderedNodeNames = events
    .filter((e) => e.type === 'node_start' || e.type === 'checkpoint' || e.type === 'user_input_required')
    .map((e) => e.node)
    .filter((name, i, arr) => arr.indexOf(name) === i)

  // Include nodes seen in any event type, filtered by allowedNodes if provided
  const allNodeNames = [
    ...orderedNodeNames,
    ...Object.keys(nodes).filter((n) => !orderedNodeNames.includes(n)),
  ].filter((n) => !allowedNodes || allowedNodes.has(n))

  // ESCALATE_NODE appearing means the workflow ended in failure
  const workflowEscalated = !!nodes['ESCALATE_NODE']
  const firstErrorIdx = allNodeNames.findIndex((n) => nodes[n]?.status === 'error')

  // Derive display status with failure propagation rules:
  //   1. ESCALATE_NODE always shows as error (it represents failure, not success)
  //   2. When the workflow escalated, nodes after the first error show as error too
  //      — except fix-loop recovery nodes (FIX, COMPILER, VALIDATOR) which did real work
  const displayStatus = (nodeName: string, idx: number): import('../hooks/useWorkflowStream').NodeStatus => {
    const raw = nodes[nodeName]?.status ?? 'pending'
    if (nodeName === 'ESCALATE_NODE') return 'error'
    if (
      workflowEscalated &&
      firstErrorIdx >= 0 &&
      idx > firstErrorIdx &&
      raw === 'complete' &&
      !RECOVERY_NODES.has(nodeName)
    ) {
      return 'error'
    }
    return raw
  }

  return (
    <div className="card">
      <div className="flex items-center justify-between mb-5">
        <h2 className="font-semibold">{title}</h2>
        <div className="flex items-center gap-2">
          <div
            className={clsx(
              'w-2 h-2 rounded-full',
              isConnected ? 'bg-green-400 animate-pulse' : 'bg-gray-600',
            )}
          />
          <span className="text-xs text-faint">{isConnected ? 'Connected' : 'Reconnecting…'}</span>
        </div>
      </div>

      {allNodeNames.length === 0 ? (
        <div className="text-center py-8">
          <Loader size={24} className="text-blue-500 animate-spin mx-auto mb-3" />
          <p className="text-sm text-gray-400">Waiting for pipeline to start…</p>
        </div>
      ) : (
        <div className="space-y-1">
          {allNodeNames.map((nodeName, idx) => {
            const nodeState = nodes[nodeName]
            const status = displayStatus(nodeName, idx)
            const label = NODE_LABELS[nodeName] || nodeName
            const isExpanded = expandedNode === nodeName
            const data = nodeState?.data || {}
            const hasData = Object.keys(data).filter((k) => k !== 'msg').length > 0

            return (
              <div key={nodeName}>
                <button
                  className={clsx(
                    'w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-left transition-colors',
                    status === 'running' && 'bg-blue-600/10',
                    status === 'complete' && 'hover:bg-elevated/60',
                    status === 'error' && 'bg-red-600/10',
                    status === 'checkpoint' && 'bg-purple-600/10',
                  )}
                  onClick={() => hasData && setExpandedNode(isExpanded ? null : nodeName)}
                >
                  {/* Icon */}
                  <div
                    className={clsx(
                      'w-6 h-6 rounded-full flex items-center justify-center flex-shrink-0',
                      status === 'complete' && 'bg-green-600',
                      status === 'running' && 'bg-blue-600',
                      status === 'error' && 'bg-red-600',
                      status === 'checkpoint' && 'bg-purple-600',
                      status === 'pending' && 'bg-elevated border border-dim',
                    )}
                  >
                    {status === 'complete' && <Check size={12} className="text-white" />}
                    {status === 'running' && <Loader size={12} className="text-white animate-spin" />}
                    {status === 'error' && <AlertCircle size={12} className="text-white" />}
                    {status === 'checkpoint' && <Pause size={12} className="text-white" />}
                  </div>

                  {/* Label + message */}
                  <div className="flex-1 min-w-0">
                    <p
                      className={clsx(
                        'text-sm font-medium truncate',
                        status === 'running' && 'text-blue-400',
                        status === 'complete' && 'text-gray-200',
                        status === 'error' && 'text-red-400',
                        status === 'checkpoint' && 'text-purple-300',
                        status === 'pending' && 'text-faint',
                      )}
                    >
                      {label}
                    </p>
                    {Boolean(data.msg) && (
                      <p className="text-xs text-faint truncate">{String(data.msg)}</p>
                    )}
                  </div>

                  {/* Expand toggle */}
                  {hasData && (
                    <div className="flex-shrink-0 text-faint">
                      {isExpanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                    </div>
                  )}
                </button>

                {/* Expanded node detail */}
                {isExpanded && hasData && (
                  <div className="ml-9 mb-2 p-3 bg-elevated/60 rounded-lg text-xs space-y-1.5 border border-dim/50">
                    {Object.entries(data)
                      .filter(([k]) => k !== 'msg')
                      .map(([k, v]) => (
                        <div key={k} className="flex gap-2">
                          <span className="text-faint flex-shrink-0 w-32 truncate">{k}:</span>
                          <span className="text-main break-all">
                            {typeof v === 'object' ? JSON.stringify(v) : String(v ?? '—')}
                          </span>
                        </div>
                      ))}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
