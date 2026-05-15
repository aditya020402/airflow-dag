/**
 * DagEditor — drag-and-drop resolution plan editor.
 *
 * Displays the AI-generated DAG config as an interactive flowchart.
 * Users can add, remove, reorder, and configure steps before submitting
 * to the resolution pipeline.
 *
 * Layout: operator palette on the left, React Flow canvas on the right.
 * Steps flow top-to-bottom; edges represent depends_on relationships.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import ReactFlow, {
  addEdge,
  Background,
  Controls,
  MiniMap,
  useEdgesState,
  useNodesState,
  type Node,
  type Edge,
  type Connection,
  type NodeProps,
  Handle,
  Position,
  MarkerType,
} from 'reactflow'
import 'reactflow/dist/style.css'
import { Trash2, Settings, GripVertical, Plus, Save, X } from 'lucide-react'
import clsx from 'clsx'

// ─────────────────────────────────────────────────────────────────────────────
// Operator palette definitions
// ─────────────────────────────────────────────────────────────────────────────

interface PaletteOperator {
  operator_id: string
  name: string
  description: string
  category: string
  defaultParams: Record<string, unknown>
}

const PALETTE_OPERATORS: PaletteOperator[] = [
  // Diagnostic
  {
    operator_id: 'service.health_check',
    name: 'HTTP Health Check',
    description: 'Poll a health endpoint until 2xx',
    category: 'diagnostic',
    defaultParams: { url: '', method: 'GET', timeout_seconds: 30 },
  },
  {
    operator_id: 'http.call_endpoint',
    name: 'HTTP Call Endpoint',
    description: 'Make HTTP request to internal API',
    category: 'diagnostic',
    defaultParams: { url: '', method: 'GET' },
  },
  {
    operator_id: 'database.run_query',
    name: 'Database Query',
    description: 'Read-only SQL diagnostic query',
    category: 'diagnostic',
    defaultParams: { connection_id: 'postgres_prod', sql: '' },
  },
  // Remediation
  {
    operator_id: 'ssh.restart_service',
    name: 'Restart Service',
    description: 'systemctl restart via SSH',
    category: 'remediation',
    defaultParams: { host: null, service_name: '' },
  },
  {
    operator_id: 'log.cleanup',
    name: 'Log Cleanup',
    description: 'Delete old log files via SSH',
    category: 'remediation',
    defaultParams: { host: null, log_path: '/var/log', older_than_days: 7 },
  },
  {
    operator_id: 'disk.cleanup_disk',
    name: 'Disk Cleanup',
    description: 'Free disk space via SSH',
    category: 'remediation',
    defaultParams: { host: null, path: '/var/log', older_than_days: 7, dry_run: true },
  },
  {
    operator_id: 'cache.flush_redis',
    name: 'Flush Redis Cache',
    description: 'Pattern-based Redis key deletion',
    category: 'remediation',
    defaultParams: { host: null, key_pattern: '*', dry_run: true },
  },
  // Kubernetes
  {
    operator_id: 'kubernetes.restart_deployment',
    name: 'Restart K8s Deployment',
    description: 'kubectl rollout restart',
    category: 'kubernetes',
    defaultParams: { namespace: 'default', deployment_name: '' },
  },
  {
    operator_id: 'kubernetes.scale_deployment',
    name: 'Scale K8s Deployment',
    description: 'Set replica count',
    category: 'kubernetes',
    defaultParams: { namespace: 'default', deployment_name: '', replicas: 2 },
  },
  {
    operator_id: 'kubernetes.delete_pod',
    name: 'Delete K8s Pod',
    description: 'Force fresh pod reschedule',
    category: 'kubernetes',
    defaultParams: { namespace: 'default', label_selector: '' },
  },
  // Notification
  {
    operator_id: 'notification.send_slack',
    name: 'Send Slack Message',
    description: 'Post to a Slack channel',
    category: 'notification',
    defaultParams: { channel: '#incidents', message: '' },
  },
  {
    operator_id: 'monitoring.silence_alert',
    name: 'Silence Alert',
    description: 'Suppress alert during fix',
    category: 'notification',
    defaultParams: { alert_name: '', platform: 'alertmanager', duration_minutes: 60 },
  },
]

const CATEGORY_META: Record<string, { label: string; color: string; border: string; dot: string }> = {
  diagnostic:   { label: 'Diagnostic',   color: 'text-blue-300',   border: 'border-blue-700/40',   dot: 'bg-blue-400' },
  remediation:  { label: 'Remediation',  color: 'text-orange-300', border: 'border-orange-700/40', dot: 'bg-orange-400' },
  kubernetes:   { label: 'Kubernetes',   color: 'text-purple-300', border: 'border-purple-700/40', dot: 'bg-purple-400' },
  notification: { label: 'Notification', color: 'text-green-300',  border: 'border-green-700/40',  dot: 'bg-green-400' },
}

function categoryFromId(operator_id: string): string {
  if (operator_id.startsWith('service.') || operator_id.startsWith('http.') || operator_id.startsWith('database.')) return 'diagnostic'
  if (operator_id.startsWith('ssh.') || operator_id.startsWith('log.') || operator_id.startsWith('disk.') || operator_id.startsWith('cache.')) return 'remediation'
  if (operator_id.startsWith('kubernetes.') || operator_id.startsWith('k8s.')) return 'kubernetes'
  if (operator_id.startsWith('notification.') || operator_id.startsWith('monitoring.')) return 'notification'
  return 'diagnostic'
}

// ─────────────────────────────────────────────────────────────────────────────
// Step data types
// ─────────────────────────────────────────────────────────────────────────────

export interface DagStep {
  step_id: string
  operator_id: string
  description?: string
  parameters: Record<string, unknown>
  depends_on: string[]
  timeout_seconds?: number
  retry_count?: number
}

export interface DagConfigShape {
  dag_id: string
  description: string
  steps: DagStep[]
  operator_whitelist: string[]
  rationale?: string
}

// ─────────────────────────────────────────────────────────────────────────────
// Custom node
// ─────────────────────────────────────────────────────────────────────────────

interface StepNodeData {
  step: DagStep
  onDelete: (stepId: string) => void
  onEdit: (step: DagStep) => void
}

function StepNode({ data }: NodeProps<StepNodeData>) {
  const { step, onDelete, onEdit } = data
  const category = categoryFromId(step.operator_id)
  const meta = CATEGORY_META[category] ?? CATEGORY_META.diagnostic
  const opName = PALETTE_OPERATORS.find(o => o.operator_id === step.operator_id)?.name ?? step.operator_id

  const keyParams = Object.entries(step.parameters || {})
    .filter(([, v]) => v !== null && v !== '' && v !== undefined)
    .slice(0, 3)

  return (
    <div className={clsx('bg-card border rounded-xl shadow-lg min-w-[220px] max-w-[260px] overflow-hidden', meta.border)}>
      <Handle type="target" position={Position.Top} className="!bg-dim !w-3 !h-3 !border-2 !border-card" />

      {/* Header */}
      <div className="flex items-center gap-2 px-3 py-2 bg-elevated border-b border-dim/30">
        <GripVertical size={13} className="text-faint flex-shrink-0 cursor-grab" />
        <span className={clsx('flex-1 text-xs font-semibold truncate', meta.color)}>{opName}</span>
        <button
          onClick={() => onEdit(step)}
          className="p-0.5 rounded hover:bg-dim/20 text-dim hover:text-main transition-colors"
        >
          <Settings size={12} />
        </button>
        <button
          onClick={() => onDelete(step.step_id)}
          className="p-0.5 rounded hover:bg-red-900/30 text-dim hover:text-red-400 transition-colors"
        >
          <Trash2 size={12} />
        </button>
      </div>

      {/* Body */}
      <div className="px-3 py-2">
        <p className="text-xs text-faint font-mono mb-1.5">{step.step_id}</p>
        {keyParams.map(([k, v]) => (
          <div key={k} className="flex gap-1 text-xs mb-0.5">
            <span className="text-faint truncate max-w-[80px]">{k}:</span>
            <span className="text-main truncate font-mono">{String(v)}</span>
          </div>
        ))}
        {Object.keys(step.parameters || {}).filter(k => step.parameters[k] === null).length > 0 && (
          <p className="text-xs text-yellow-400 mt-1">⚠ needs human input</p>
        )}
      </div>

      <Handle type="source" position={Position.Bottom} className="!bg-dim !w-3 !h-3 !border-2 !border-card" />
    </div>
  )
}

const nodeTypes = { stepNode: StepNode }

// ─────────────────────────────────────────────────────────────────────────────
// Param editor modal
// ─────────────────────────────────────────────────────────────────────────────

function ParamEditor({
  step,
  onSave,
  onClose,
}: {
  step: DagStep
  onSave: (updated: DagStep) => void
  onClose: () => void
}) {
  const [params, setParams] = useState<Record<string, string>>(
    Object.fromEntries(
      Object.entries(step.parameters || {}).map(([k, v]) => [k, v === null ? '' : String(v)])
    )
  )
  const [description, setDescription] = useState(step.description ?? '')

  function save() {
    const parsed: Record<string, unknown> = {}
    for (const [k, v] of Object.entries(params)) {
      if (v === '') {
        parsed[k] = null
      } else if (v === 'true') {
        parsed[k] = true
      } else if (v === 'false') {
        parsed[k] = false
      } else if (!isNaN(Number(v)) && v !== '') {
        parsed[k] = Number(v)
      } else {
        parsed[k] = v
      }
    }
    onSave({ ...step, description, parameters: parsed })
  }

  return (
    <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50" onClick={onClose}>
      <div
        className="bg-card border border-dim rounded-2xl shadow-2xl w-full max-w-md p-6"
        onClick={e => e.stopPropagation()}
      >
        <div className="flex items-center justify-between mb-4">
          <h3 className="font-semibold text-main">Edit Step: {step.step_id}</h3>
          <button onClick={onClose} className="text-faint hover:text-main"><X size={18} /></button>
        </div>

        <div className="mb-3">
          <label className="block text-xs text-faint mb-1">Description</label>
          <input
            className="w-full px-3 py-1.5 bg-elevated border border-dim rounded-lg text-sm text-main focus:outline-none focus:border-blue-500"
            value={description}
            onChange={e => setDescription(e.target.value)}
          />
        </div>

        <div className="space-y-2 max-h-72 overflow-y-auto">
          {Object.keys(params).map(k => (
            <div key={k}>
              <label className="block text-xs text-faint mb-0.5">{k}</label>
              <input
                className={clsx(
                  'w-full px-3 py-1.5 bg-elevated border rounded-lg text-sm font-mono focus:outline-none focus:border-blue-500',
                  params[k] === '' ? 'border-yellow-600/50 text-yellow-400' : 'border-dim text-main',
                )}
                placeholder={params[k] === '' ? 'null — will ask operator' : ''}
                value={params[k]}
                onChange={e => setParams(prev => ({ ...prev, [k]: e.target.value }))}
              />
            </div>
          ))}
        </div>

        <div className="flex gap-3 mt-4">
          <button onClick={onClose} className="btn-secondary flex-1">Cancel</button>
          <button onClick={save} className="btn-primary flex-1 flex items-center justify-center gap-2">
            <Save size={14} />Save
          </button>
        </div>
      </div>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// Main editor
// ─────────────────────────────────────────────────────────────────────────────

interface DagEditorProps {
  initialConfig: DagConfigShape
  onSave: (config: DagConfigShape) => void
  onCancel: () => void
  isSaving?: boolean
}

function stepsToFlow(steps: DagStep[]): { nodes: Node[]; edges: Edge[] } {
  const nodes: Node[] = steps.map((step, idx) => ({
    id: step.step_id,
    type: 'stepNode',
    position: { x: 100 + (idx % 2) * 320, y: idx * 160 },
    data: { step, onDelete: () => {}, onEdit: () => {} },
  }))

  const edges: Edge[] = []
  for (const step of steps) {
    for (const dep of step.depends_on ?? []) {
      edges.push({
        id: `${dep}->${step.step_id}`,
        source: dep,
        target: step.step_id,
        markerEnd: { type: MarkerType.ArrowClosed, color: '#6b7280' },
        style: { stroke: '#4b5563', strokeWidth: 1.5 },
        animated: false,
      })
    }
  }

  return { nodes, edges }
}

function flowToSteps(nodes: Node[], edges: Edge[]): DagStep[] {
  return nodes.map(n => {
    const step: DagStep = n.data.step as DagStep
    const deps = edges.filter(e => e.target === n.id).map(e => e.source)
    return { ...step, depends_on: deps }
  })
}

export default function DagEditor({ initialConfig, onSave, onCancel, isSaving }: DagEditorProps) {
  const { nodes: initNodes, edges: initEdges } = stepsToFlow(initialConfig.steps)
  const [nodes, setNodes, onNodesChange] = useNodesState(initNodes)
  const [edges, setEdges, onEdgesChange] = useEdgesState(initEdges)
  const [editingStep, setEditingStep] = useState<DagStep | null>(null)
  const [dagDescription, setDagDescription] = useState(initialConfig.description)
  const nodeIdRef = useRef(nodes.length)

  const onConnect = useCallback(
    (conn: Connection) =>
      setEdges(eds =>
        addEdge(
          {
            ...conn,
            markerEnd: { type: MarkerType.ArrowClosed, color: '#6b7280' },
            style: { stroke: '#4b5563', strokeWidth: 1.5 },
          },
          eds,
        ),
      ),
    [setEdges],
  )

  // Wire node callbacks
  useEffect(() => {
    setNodes(nds =>
      nds.map(n => ({
        ...n,
        data: {
          ...n.data,
          onDelete: (sid: string) => {
            setNodes(prev => prev.filter(p => p.id !== sid))
            setEdges(prev => prev.filter(e => e.source !== sid && e.target !== sid))
          },
          onEdit: (step: DagStep) => setEditingStep(step),
        },
      })),
    )
  }, [setNodes, setEdges])

  function addOperator(op: PaletteOperator) {
    nodeIdRef.current += 1
    const stepId = `${op.operator_id.replace('.', '_')}_${nodeIdRef.current}`
    const newStep: DagStep = {
      step_id: stepId,
      operator_id: op.operator_id,
      parameters: { ...op.defaultParams },
      depends_on: [],
    }
    const newNode: Node = {
      id: stepId,
      type: 'stepNode',
      position: { x: 100, y: nodes.length * 160 },
      data: {
        step: newStep,
        onDelete: (sid: string) => {
          setNodes(prev => prev.filter(p => p.id !== sid))
          setEdges(prev => prev.filter(e => e.source !== sid && e.target !== sid))
        },
        onEdit: (step: DagStep) => setEditingStep(step),
      },
    }
    setNodes(prev => [...prev, newNode])
  }

  function saveEditedStep(updated: DagStep) {
    setNodes(prev =>
      prev.map(n =>
        n.id === updated.step_id
          ? {
              ...n,
              data: {
                ...n.data,
                step: updated,
                onDelete: n.data.onDelete,
                onEdit: n.data.onEdit,
              },
            }
          : n,
      ),
    )
    setEditingStep(null)
  }

  function handleSave() {
    const steps = flowToSteps(nodes, edges)
    const updatedConfig: DagConfigShape = {
      ...initialConfig,
      description: dagDescription,
      steps,
      operator_whitelist: [...new Set(steps.map(s => s.operator_id))],
    }
    onSave(updatedConfig)
  }

  const categories = [...new Set(PALETTE_OPERATORS.map(o => o.category))]

  return (
    <div className="flex flex-col gap-3">
      {/* Description bar */}
      <div className="flex items-center gap-3">
        <input
          className="flex-1 px-3 py-2 bg-elevated border border-dim rounded-lg text-sm text-main focus:outline-none focus:border-blue-500"
          value={dagDescription}
          onChange={e => setDagDescription(e.target.value)}
          placeholder="Plan description…"
        />
        <div className="flex gap-2">
          <button onClick={onCancel} className="btn-secondary flex items-center gap-1.5 text-sm">
            <X size={14} />Use AI Config
          </button>
          <button
            onClick={handleSave}
            disabled={isSaving || nodes.length === 0}
            className="btn-primary flex items-center gap-1.5 text-sm bg-blue-700 hover:bg-blue-600 disabled:opacity-50"
          >
            <Save size={14} />
            {isSaving ? 'Saving…' : 'Save & Recompile'}
          </button>
        </div>
      </div>

      <div className="flex gap-3" style={{ height: '520px' }}>
        {/* Operator palette */}
        <div className="w-52 flex-shrink-0 overflow-y-auto space-y-3">
          {categories.map(cat => {
            const meta = CATEGORY_META[cat] ?? CATEGORY_META.diagnostic
            const ops = PALETTE_OPERATORS.filter(o => o.category === cat)
            return (
              <div key={cat}>
                <p className={clsx('text-xs font-semibold uppercase tracking-wide mb-1.5', meta.color)}>
                  {meta.label}
                </p>
                <div className="space-y-1">
                  {ops.map(op => (
                    <button
                      key={op.operator_id}
                      onClick={() => addOperator(op)}
                      className={clsx(
                        'w-full text-left px-2.5 py-2 rounded-lg border bg-elevated hover:bg-card transition-colors group',
                        meta.border,
                      )}
                      title={op.description}
                    >
                      <div className="flex items-center gap-1.5">
                        <span className={clsx('w-1.5 h-1.5 rounded-full flex-shrink-0', meta.dot)} />
                        <span className="text-xs text-main font-medium truncate">{op.name}</span>
                        <Plus size={11} className="ml-auto text-faint group-hover:text-main flex-shrink-0" />
                      </div>
                      <p className="text-xs text-faint mt-0.5 truncate pl-3">{op.description}</p>
                    </button>
                  ))}
                </div>
              </div>
            )
          })}
        </div>

        {/* Flow canvas */}
        <div className="flex-1 border border-dim rounded-xl overflow-hidden bg-[#0d1117]">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onConnect={onConnect}
            nodeTypes={nodeTypes}
            fitView
            fitViewOptions={{ padding: 0.3 }}
            defaultEdgeOptions={{
              markerEnd: { type: MarkerType.ArrowClosed, color: '#6b7280' },
              style: { stroke: '#4b5563', strokeWidth: 1.5 },
            }}
          >
            <Background color="#1f2937" gap={20} />
            <Controls className="!bg-card !border !border-dim !rounded-lg !shadow-lg" />
            <MiniMap
              className="!bg-elevated !border !border-dim !rounded-lg"
              nodeColor={() => '#374151'}
            />
          </ReactFlow>
        </div>
      </div>

      <p className="text-xs text-faint">
        Drag operators from the palette to add steps • Connect nodes by dragging from the bottom handle to the top handle of another step • Click <Settings size={10} className="inline" /> to edit parameters
      </p>

      {editingStep && (
        <ParamEditor
          step={editingStep}
          onSave={saveEditedStep}
          onClose={() => setEditingStep(null)}
        />
      )}
    </div>
  )
}
