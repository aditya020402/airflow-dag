import { useState, useEffect, useRef, useCallback } from 'react'

export interface WorkflowEvent {
  id: number
  type: 'node_start' | 'node_complete' | 'node_error' | 'checkpoint' | 'workflow_complete' | 'user_input_required'
  node: string
  data: Record<string, unknown>
  timestamp: string
}

export type NodeStatus = 'pending' | 'running' | 'complete' | 'error' | 'checkpoint'

export interface NodeState {
  name: string
  status: NodeStatus
  data: Record<string, unknown>
  startedAt?: string
  completedAt?: string
}

const WS_BASE = typeof window !== 'undefined'
  ? `ws://${window.location.host}/ws/alerts`
  : 'ws://localhost:8000/ws/alerts'

// Phase 2 nodes run after human approval. On a rerun these nodes appear in the
// replay from the previous run — strip them so live events drive them fresh.
const PHASE2_NODES = new Set([
  'EXECUTION_NODE',
  'GITLAB_PIPELINE_NODE',
  'AIRFLOW_DEPLOY_NODE',
  'AIRFLOW_MONITOR_NODE',
  'FIX_NODE',
  'LOG_ANALYZER_NODE',
  'UPDATE_ISSUE_NODE',
  'ESCALATE_NODE',
])

// Resolution Phase 1 nodes. On a brand-new rerun (session_reset without phase=2)
// these are reset to pending so the entire pipeline looks fresh to the user.
const RESOLUTION_PHASE1_NODES = new Set([
  'ISSUE_FETCH_NODE',
  'PLANNER_NODE',
  'GENERATOR_NODE',
  'USER_INPUT_NODE',
  'COMPILER_NODE',
  'VALIDATOR_NODE',
  'APPROVAL_NODE',
])

// Nodes whose workflow_complete signals end of the current phase.
// Triage ends at ISSUE_CREATION_NODE; resolution ends at UPDATE_ISSUE_NODE / ESCALATE_NODE.
const DEFAULT_TERMINAL_NODES = new Set(['ISSUE_CREATION_NODE', 'USER_REVIEW_NODE'])

export function useWorkflowStream(
  alertId: string | null,
  options?: { terminalNodes?: Set<string> },
) {
  const [events, setEvents] = useState<WorkflowEvent[]>([])
  const [nodes, setNodes] = useState<Record<string, NodeState>>({})
  const [isConnected, setIsConnected] = useState(false)
  const [isDone, setIsDone] = useState(false)
  const wsRef = useRef<WebSocket | null>(null)
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  // Stable ref so the connect callback always sees the current set without
  // needing to be in its dependency array (avoids reconnect on every render).
  const terminalNodesRef = useRef(options?.terminalNodes ?? DEFAULT_TERMINAL_NODES)
  terminalNodesRef.current = options?.terminalNodes ?? DEFAULT_TERMINAL_NODES

  const isDoneRef = useRef(false)
  const unmountedRef = useRef(false)
  // True once the server sends the replay_complete sentinel.
  const replayCompleteRef = useRef(false)
  // True if the replayed history contained a terminal workflow_complete event
  // (from a node in terminalNodes) — means we're viewing a finished run after
  // a page refresh, not an active rerun.
  const replayHadWorkflowComplete = useRef(false)
  // True if a session_reset {phase: 2} was seen during replay — in this case
  // the Phase 2 events after that reset belong to the CURRENT run and must NOT
  // be stripped by the replay_complete handler.
  const replayHadPhase2Reset = useRef(false)

  const connect = useCallback(() => {
    if (!alertId || isDoneRef.current) return
    if (wsRef.current?.readyState === WebSocket.OPEN) return

    replayCompleteRef.current = false
    replayHadWorkflowComplete.current = false
    replayHadPhase2Reset.current = false

    const ws = new WebSocket(`${WS_BASE}/${alertId}`)
    wsRef.current = ws

    ws.onopen = () => setIsConnected(true)

    ws.onclose = () => {
      setIsConnected(false)
      if (!isDoneRef.current && !unmountedRef.current) {
        reconnectTimer.current = setTimeout(connect, 2000)
      }
    }

    ws.onerror = () => ws.close()

    ws.onmessage = (e: MessageEvent) => {
      try {
        const raw = JSON.parse(e.data) as { type: string; [key: string]: unknown }

        // ── session_reset: a new execution started — ignore prior terminal events ──
        // This arrives in the replay AFTER a previous run's ESCALATE_NODE/UPDATE_ISSUE_NODE
        // workflow_complete, so it resets the "done" latch before replay_complete fires.
        if (raw.type === 'session_reset') {
          replayHadWorkflowComplete.current = false
          isDoneRef.current = false
          setIsDone(false)
          const isPhase2Start = raw.phase === 2
          // Track that a Phase 2 reset was seen during replay so replay_complete
          // knows not to strip Phase 2 events that came AFTER this reset.
          if (isPhase2Start && !replayCompleteRef.current) {
            replayHadPhase2Reset.current = true
          }
          if (isPhase2Start) {
            // Phase 2 starting after approval — keep Phase 1 nodes (they represent real
            // completed work), only strip Phase 2 so live events drive them fresh.
            setNodes((prev: Record<string, NodeState>) => {
              const patched: Record<string, NodeState> = {}
              for (const [k, n] of Object.entries(prev)) {
                if (PHASE2_NODES.has(k)) continue
                patched[k] = n.status === 'running' ? { ...n, status: 'complete' as NodeStatus } : n
              }
              return patched
            })
            setEvents((prev: WorkflowEvent[]) => prev.filter((ev: WorkflowEvent) => !PHASE2_NODES.has(ev.node)))
          } else {
            // Brand-new Phase 1 rerun — reset resolution Phase 1 nodes to pending so the
            // entire pipeline looks like it's starting fresh, and strip Phase 2 too.
            setNodes((prev: Record<string, NodeState>) => {
              const patched: Record<string, NodeState> = {}
              for (const [k, n] of Object.entries(prev)) {
                if (PHASE2_NODES.has(k)) continue
                if (RESOLUTION_PHASE1_NODES.has(k)) {
                  patched[k] = { ...n, status: 'pending' as NodeStatus, data: {} }
                } else {
                  patched[k] = n.status === 'running' ? { ...n, status: 'complete' as NodeStatus } : n
                }
              }
              return patched
            })
            setEvents((prev: WorkflowEvent[]) =>
              prev.filter(
                (ev: WorkflowEvent) => !PHASE2_NODES.has(ev.node) && !RESOLUTION_PHASE1_NODES.has(ev.node),
              ),
            )
          }
          return
        }

        // ── Replay complete sentinel ─────────────────────────────────────────
        if (raw.type === 'replay_complete') {
          replayCompleteRef.current = true

          if (replayHadWorkflowComplete.current) {
            // Completed run viewed after a page refresh (no session_reset after it).
            // Collapse any stale running nodes and mark as done — but keep socket
            // open so a new execution on this alert can still push live events.
            setNodes((prev: Record<string, NodeState>) => {
              const patched: Record<string, NodeState> = {}
              for (const [k, n] of Object.entries(prev)) {
                patched[k] = n.status === 'running' ? { ...n, status: 'complete' as NodeStatus } : n
              }
              return patched
            })
            setIsDone(true)
            // Do NOT set isDoneRef.current = true — keep socket alive for the next run.
          } else if (replayHadPhase2Reset.current) {
            // The replay contained a session_reset {phase:2} — Phase 2 events after that
            // reset belong to the CURRENT run. Collapse stale 'running' nodes but keep
            // Phase 2 nodes so the user sees Phase 2 progress immediately without waiting
            // for the next WebSocket poll.
            setNodes((prev: Record<string, NodeState>) => {
              const patched: Record<string, NodeState> = {}
              for (const [k, n] of Object.entries(prev)) {
                patched[k] = n.status === 'running' ? { ...n, status: 'complete' as NodeStatus } : n
              }
              return patched
            })
          } else {
            // Active rerun: Phase 2 nodes in the replayed history belong to the
            // previous run.  Strip them out so the new run's live events drive them.
            setNodes((prev: Record<string, NodeState>) => {
              const patched: Record<string, NodeState> = {}
              for (const [k, n] of Object.entries(prev)) {
                if (PHASE2_NODES.has(k)) continue
                patched[k] = n.status === 'running'
                  ? { ...n, status: 'complete' as NodeStatus }
                  : n
              }
              return patched
            })
            setEvents((prev: WorkflowEvent[]) => prev.filter((ev: WorkflowEvent) => !PHASE2_NODES.has(ev.node)))
          }
          return
        }

        const event = raw as unknown as WorkflowEvent

        // Track whether a *terminal* workflow_complete arrived during the replay
        // window.  Only nodes in terminalNodes count — this prevents the triage
        // ISSUE_CREATION_NODE workflow_complete from closing the ResolutionPage
        // socket before any resolution events have been received.
        if (
          event.type === 'workflow_complete' &&
          !replayCompleteRef.current &&
          terminalNodesRef.current.has(event.node)
        ) {
          replayHadWorkflowComplete.current = true
        }

        setEvents((prev: WorkflowEvent[]) => {
          if (prev.some((p: WorkflowEvent) => p.id === event.id)) return prev
          return [...prev, event]
        })

        setNodes((prev: Record<string, NodeState>) => {
          const existing = prev[event.node] || { name: event.node, status: 'pending', data: {} }
          let status: NodeStatus = existing.status

          if (event.type === 'node_start') status = 'running'
          else if (event.type === 'node_complete') status = 'complete'
          else if (event.type === 'node_error') status = 'error'
          else if (event.type === 'checkpoint') status = 'checkpoint'
          else if (event.type === 'user_input_required') status = 'checkpoint'
          else if (event.type === 'workflow_complete') status = 'complete'

          return {
            ...prev,
            [event.node]: {
              name: event.node,
              status,
              data: { ...existing.data, ...event.data },
              startedAt: event.type === 'node_start' ? event.timestamp : existing.startedAt,
              completedAt:
                event.type === 'node_complete' || event.type === 'workflow_complete'
                  ? event.timestamp
                  : existing.completedAt,
            },
          }
        })

        // Mark done when a terminal workflow_complete arrives as a LIVE event.
        // Keep the socket open — a rerun on the same alert will emit session_reset
        // which clears isDone and lets new events flow through.
        if (
          event.type === 'workflow_complete' &&
          replayCompleteRef.current &&
          terminalNodesRef.current.has(event.node)
        ) {
          setIsDone(true)
          // Do NOT close the socket or set isDoneRef.current — next run needs it open.
        }
      } catch {
        // ignore parse errors
      }
    }
  }, [alertId])

  useEffect(() => {
    unmountedRef.current = false
    connect()
    return () => {
      unmountedRef.current = true
      if (reconnectTimer.current) clearTimeout(reconnectTimer.current)
      wsRef.current?.close()
    }
  }, [connect])

  const latestCheckpoint = events.findLast((e: WorkflowEvent) => e.type === 'checkpoint')
  const currentNode = events.findLast((e: WorkflowEvent) => e.type === 'node_start')?.node ?? null
  const completedNodes = (Object.values(nodes) as NodeState[]).filter((n) => n.status === 'complete').length
  const totalNodes = Object.keys(nodes).length

  return {
    events,
    nodes,
    isConnected,
    isDone,
    currentNode,
    latestCheckpoint,
    completedNodes,
    totalNodes,
  }
}
