import clsx from 'clsx'

const STATUS_STYLES: Record<string, string> = {
  pending: 'bg-elevated text-dim',
  triaging: 'bg-blue-500/20 text-blue-400 animate-pulse',
  triaged: 'bg-purple-500/20 text-purple-400',
  issue_created: 'bg-indigo-500/20 text-indigo-400',
  resolving: 'bg-yellow-500/20 text-yellow-400 animate-pulse',
  resolved: 'bg-green-500/20 text-green-400',
  failed: 'bg-red-500/20 text-red-400',
}

const STATUS_LABELS: Record<string, string> = {
  pending: 'Pending',
  triaging: 'Triaging...',
  triaged: 'Awaiting Review',
  issue_created: 'Issue Created',
  resolving: 'Resolving...',
  resolved: 'Resolved',
  failed: 'Failed',
}

export default function StatusBadge({ status }: { status: string }) {
  return (
    <span className={clsx('badge', STATUS_STYLES[status] || 'bg-gray-800 text-gray-400')}>
      {STATUS_LABELS[status] || status}
    </span>
  )
}
