import { useSearchParams } from 'react-router-dom'
import { Zap, Github, AlertCircle } from 'lucide-react'

export default function LoginPage() {
  const [searchParams] = useSearchParams()
  const error = searchParams.get('error')

  return (
    <div className="min-h-screen bg-canvas flex items-center justify-center p-4">
      <div className="w-full max-w-sm">
        {/* Logo */}
        <div className="flex items-center justify-center gap-3 mb-8">
          <div className="w-10 h-10 bg-blue-600 rounded-xl flex items-center justify-center shadow-lg shadow-blue-600/30">
            <Zap size={22} className="text-white" />
          </div>
          <div>
            <p className="font-bold text-lg leading-tight">Alert Triage AI</p>
            <p className="text-xs text-faint">Automated Resolution Platform</p>
          </div>
        </div>

        <div className="card p-8 text-center space-y-6">
          <div>
            <h1 className="text-xl font-semibold mb-1">Sign in to continue</h1>
            <p className="text-sm text-dim">
              Use your GitHub account to access the platform.
            </p>
          </div>

          {error && (
            <div className="flex items-center gap-2 text-sm text-red-400 bg-red-500/10 border border-red-500/20 rounded-lg px-3 py-2">
              <AlertCircle size={15} className="flex-shrink-0" />
              Authentication failed — please try again.
            </div>
          )}

          <a
            href="/api/v1/auth/github"
            className="btn-primary flex items-center justify-center gap-3 w-full py-3 text-sm font-medium"
          >
            <Github size={18} />
            Sign in with GitHub
          </a>

          <p className="text-xs text-faint">
            We only read your public profile (name and avatar).
            <br />
            No repository access is requested.
          </p>
        </div>
      </div>
    </div>
  )
}
