/**
 * ProcessingPage
 * Shows real-time LangGraph triage pipeline progress via WebSocket.
 * Auto-redirects to ReviewPage when the USER_REVIEW_NODE checkpoint fires.
 */
import { useParams, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { alertsApi } from '../api/alerts'
import { useWorkflowStream } from '../hooks/useWorkflowStream'
import LiveWorkflowView from '../components/LiveWorkflowView'
import SeverityBadge from '../components/SeverityBadge'
import ConfidenceBar from '../components/ConfidenceBar'

export default function ProcessingPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()

  const { data: alert } = useQuery({
    queryKey: ['alert', id],
    queryFn: () => alertsApi.get(id!),
    enabled: !!id,
    refetchInterval: (query) => {
      const s = query.state.data?.status
      return !s || ['triaged', 'issue_created', 'resolved', 'failed'].includes(s)
        ? false
        : 4000
    },
  })

  const { events, nodes, isConnected, currentNode, latestCheckpoint } = useWorkflowStream(id ?? null)

  // Redirect to review page when the human-in-loop checkpoint fires
  useEffect(() => {
    if (
      latestCheckpoint?.node === 'USER_REVIEW_NODE' ||
      alert?.status === 'triaged'
    ) {
      navigate(`/alerts/${id}/review`)
    }
  }, [latestCheckpoint, alert?.status, id, navigate])

  // Also redirect if issue already created
  useEffect(() => {
    if (alert?.status === 'issue_created') {
      navigate(`/alerts/${id}/resolution`)
    }
  }, [alert?.status, id, navigate])

  const confidence = (() => {
    const rcaNode = nodes['ROOT_CAUSE_NODE']
    if (rcaNode?.data?.confidence !== undefined) return Number(rcaNode.data.confidence)
    return alert?.confidence ?? null
  })()

  const classification = (() => {
    const clsNode = nodes['CLASSIFICATION_NODE']
    if (clsNode?.data?.classification) return String(clsNode.data.classification)
    const c = alert?.classification as Record<string, string> | null
    return c ? `${c.category} / ${c.subcategory}` : null
  })()

  return (
    <div className="max-w-4xl mx-auto p-8">
      <div className="mb-8">
        <h1 className="text-2xl font-bold">Triage in Progress</h1>
        <p className="text-dim mt-1">
          The AI pipeline is analysing your alert in real time
        </p>
      </div>

      <div className="grid grid-cols-2 gap-6">
        {/* Live pipeline view */}
        <LiveWorkflowView
          nodes={nodes}
          events={events}
          isConnected={isConnected}
          currentNode={currentNode}
        />

        {/* Alert details (updated as nodes complete) */}
        <div className="space-y-4">
          <div className="card">
            <h2 className="font-semibold text-main mb-4">Alert Details</h2>
            <div className="space-y-3">
              <div>
                <p className="text-xs text-faint mb-1">Title</p>
                <p className="text-sm font-medium">
                  {(nodes['INGEST_NODE']?.data?.title as string) || alert?.title || '—'}
                </p>
              </div>
              <div className="flex gap-4">
                <div>
                  <p className="text-xs text-faint mb-1">Severity</p>
                  <SeverityBadge severity={alert?.severity ?? null} />
                </div>
                <div>
                  <p className="text-xs text-faint mb-1">Service</p>
                  <p className="text-sm">{alert?.affected_service || '—'}</p>
                </div>
              </div>
              {classification && (
                <div>
                  <p className="text-xs text-faint mb-1">Classification</p>
                  <p className="text-sm text-blue-400">{classification}</p>
                </div>
              )}
              {confidence !== null && (
                <div>
                  <p className="text-xs text-faint mb-2">AI Confidence</p>
                  <ConfidenceBar confidence={confidence} />
                </div>
              )}
            </div>
          </div>

          {/* Root cause card appears as soon as ROOT_CAUSE_NODE completes */}
          {nodes['ROOT_CAUSE_NODE']?.status === 'complete' && (
            <div className="card">
              <h2 className="font-semibold text-main mb-3">Root Cause</h2>
              <p className="text-sm text-orange-300">
                {String(nodes['ROOT_CAUSE_NODE'].data.root_cause || '—')}
              </p>
              {Array.isArray(nodes['ROOT_CAUSE_NODE'].data.contributing_factors) && (
                <ul className="mt-3 space-y-1">
                  {(nodes['ROOT_CAUSE_NODE'].data.contributing_factors as string[]).map(
                    (f, i) => (
                      <li key={i} className="text-xs text-dim flex gap-2">
                        <span className="text-blue-500">•</span>
                        {f}
                      </li>
                    ),
                  )}
                </ul>
              )}
            </div>
          )}

          {/* Similar incidents card */}
          {nodes['SIMILARITY_SEARCH_NODE']?.status === 'complete' && (
            <div className="card">
              <h2 className="font-semibold text-main mb-2">Similar Incidents</h2>
              <p className="text-sm text-dim">
                Found{' '}
                <span className="text-blue-400 font-medium">
                  {String(nodes['SIMILARITY_SEARCH_NODE'].data.found ?? 0)}
                </span>{' '}
                similar past incidents
                {nodes['SIMILARITY_SEARCH_NODE'].data.top_match
                  ? ` — closest: "${nodes['SIMILARITY_SEARCH_NODE'].data.top_match}"`
                  : ''}
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
