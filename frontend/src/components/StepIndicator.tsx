import clsx from 'clsx'
import { Check, Loader, AlertCircle } from 'lucide-react'

export interface Step {
  id: string
  label: string
  status: 'pending' | 'running' | 'complete' | 'error'
}

export default function StepIndicator({ steps }: { steps: Step[] }) {
  return (
    <div className="space-y-3">
      {steps.map((step, i) => (
        <div key={step.id} className="flex items-center gap-3">
          <div
            className={clsx(
              'w-7 h-7 rounded-full flex items-center justify-center flex-shrink-0',
              step.status === 'complete' && 'bg-green-600',
              step.status === 'running' && 'bg-blue-600',
              step.status === 'error' && 'bg-red-600',
              step.status === 'pending' && 'bg-gray-800 border border-gray-700',
            )}
          >
            {step.status === 'complete' && <Check size={14} className="text-white" />}
            {step.status === 'running' && (
              <Loader size={14} className="text-white animate-spin" />
            )}
            {step.status === 'error' && <AlertCircle size={14} className="text-white" />}
            {step.status === 'pending' && (
              <span className="text-xs text-gray-500">{i + 1}</span>
            )}
          </div>
          <span
            className={clsx(
              'text-sm',
              step.status === 'complete' && 'text-gray-300',
              step.status === 'running' && 'text-blue-400 font-medium',
              step.status === 'error' && 'text-red-400',
              step.status === 'pending' && 'text-gray-500',
            )}
          >
            {step.label}
          </span>
        </div>
      ))}
    </div>
  )
}
