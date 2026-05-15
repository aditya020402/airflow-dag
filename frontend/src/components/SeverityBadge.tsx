import clsx from 'clsx'

const SEVERITY_STYLES: Record<string, string> = {
  critical: 'bg-red-500/20 text-red-400 border border-red-500/30',
  high: 'bg-orange-500/20 text-orange-400 border border-orange-500/30',
  medium: 'bg-yellow-500/20 text-yellow-400 border border-yellow-500/30',
  low: 'bg-green-500/20 text-green-400 border border-green-500/30',
}

export default function SeverityBadge({ severity }: { severity: string | null }) {
  if (!severity) return null
  return (
    <span
      className={clsx(
        'badge',
        SEVERITY_STYLES[severity] || 'bg-elevated text-dim',
      )}
    >
      {severity.charAt(0).toUpperCase() + severity.slice(1)}
    </span>
  )
}
