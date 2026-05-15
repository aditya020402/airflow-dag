import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Plus, RefreshCw } from 'lucide-react'
import { alertsApi, Alert } from '../api/alerts'
import SeverityBadge from '../components/SeverityBadge'
import StatusBadge from '../components/StatusBadge'

const STATUS_FILTERS = ['', 'pending', 'triaging', 'triaged', 'issue_created', 'resolving', 'resolved', 'failed']

const STATUS_FILTER_LABELS: Record<string, string> = {
  '': 'All',
  pending: 'Pending',
  triaging: 'Triaging',
  triaged: 'Awaiting Review',
  issue_created: 'Issue Created',
  resolving: 'Resolving',
  resolved: 'Resolved',
  failed: 'Failed',
}

export default function AlertsListPage() {
  const [page, setPage] = useState(1)
  const [statusFilter, setStatusFilter] = useState('')

  const { data, isLoading, refetch, isFetching } = useQuery({
    queryKey: ['alerts', page, statusFilter],
    queryFn: () => alertsApi.list(page, statusFilter || undefined),
    refetchInterval: 10_000,
  })

  const totalPages = data ? Math.ceil(data.total / data.page_size) : 1

  return (
    <div className="p-8">
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="text-2xl font-bold text-main">Alerts</h1>
          <p className="text-dim mt-1">
            {data ? `${data.total} total alerts` : 'Loading...'}
          </p>
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={() => refetch()}
            disabled={isFetching}
            className="btn-secondary flex items-center gap-2"
          >
            <RefreshCw size={16} className={isFetching ? 'animate-spin' : ''} />
            Refresh
          </button>
          <Link to="/alerts/new" className="btn-primary flex items-center gap-2">
            <Plus size={16} />
            New Alert
          </Link>
        </div>
      </div>

      {/* Status filters */}
      <div className="flex gap-2 mb-6 flex-wrap">
        {STATUS_FILTERS.map((s) => (
          <button
            key={s}
            onClick={() => {
              setStatusFilter(s)
              setPage(1)
            }}
            className={`px-3 py-1.5 rounded-full text-xs font-medium transition-colors ${
              statusFilter === s
                ? 'bg-blue-600 text-white'
                : 'bg-elevated text-dim hover:bg-dim-border hover:text-main'
            }`}
          >
            {STATUS_FILTER_LABELS[s]}
          </button>
        ))}
      </div>

      {isLoading ? (
        <div className="text-dim">Loading...</div>
      ) : data?.items.length === 0 ? (
        <div className="card text-center py-12">
          <p className="text-dim mb-4">No alerts found</p>
          <Link to="/alerts/new" className="btn-primary inline-flex items-center gap-2">
            <Plus size={16} />
            Submit your first alert
          </Link>
        </div>
      ) : (
        <div className="space-y-3">
          {data?.items.map((alert) => (
            <AlertRow key={alert.id} alert={alert} />
          ))}
        </div>
      )}

      {data && data.total > data.page_size && (
        <div className="flex justify-center gap-3 mt-8">
          <button
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            disabled={page === 1}
            className="btn-secondary"
          >
            Previous
          </button>
          <span className="px-4 py-2 text-sm text-dim">
            Page {page} of {totalPages}
          </span>
          <button
            onClick={() => setPage((p) => p + 1)}
            disabled={page >= totalPages}
            className="btn-secondary"
          >
            Next
          </button>
        </div>
      )}
    </div>
  )
}

function AlertRow({ alert }: { alert: Alert }) {
  const detailPath =
    alert.status === 'triaged'
      ? `/alerts/${alert.id}/review`
      : alert.status === 'issue_created' || alert.status === 'resolving' || alert.status === 'resolved'
      ? `/alerts/${alert.id}/resolution`
      : `/alerts/${alert.id}/processing`

  return (
    <Link
      to={detailPath}
      className="card flex items-center gap-4 hover:border-blue-500/40 transition-colors"
    >
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-3 mb-1">
          <p className="font-medium text-sm text-main truncate">{alert.title || 'Untitled Alert'}</p>
          <SeverityBadge severity={alert.severity} />
        </div>
        <div className="flex items-center gap-3 text-xs text-faint">
          <span>{alert.source}</span>
          {alert.affected_service && <span>• {alert.affected_service}</span>}
          {alert.affected_environment && <span>• {alert.affected_environment}</span>}
          <span>• {new Date(alert.created_at).toLocaleString()}</span>
        </div>
      </div>
      <div className="flex items-center gap-3 flex-shrink-0">
        {alert.confidence !== null && (
          <span className="text-xs text-faint">
            {Math.round(alert.confidence * 100)}% confidence
          </span>
        )}
        <StatusBadge status={alert.status} />
      </div>
    </Link>
  )
}
