import { ReactNode } from 'react'
import { Outlet, NavLink } from 'react-router-dom'
import { AlertTriangle, Zap, Settings, List, LogOut, Sun, Moon } from 'lucide-react'
import clsx from 'clsx'
import { useAuth } from '../contexts/AuthContext'
import { useTheme } from '../contexts/ThemeContext'

export default function Layout() {
  const { user, logout } = useAuth()
  const { theme, toggleTheme } = useTheme()

  return (
    <div className="min-h-screen flex bg-canvas">
      <aside className="w-64 bg-surface border-r border-dim flex flex-col">
        <div className="p-6 border-b border-dim">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="w-8 h-8 bg-blue-600 rounded-lg flex items-center justify-center">
                <Zap size={18} className="text-white" />
              </div>
              <div>
                <p className="font-semibold text-sm text-main">Alert Triage AI</p>
                <p className="text-xs text-faint">v1.0.0</p>
              </div>
            </div>
            <button
              onClick={toggleTheme}
              className="w-7 h-7 flex items-center justify-center rounded-md text-dim hover:text-main hover:bg-elevated transition-colors"
              title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            >
              {theme === 'dark' ? <Sun size={15} /> : <Moon size={15} />}
            </button>
          </div>
        </div>

        <nav className="flex-1 p-4 space-y-1">
          <NavItem to="/alerts" icon={<List size={18} />} label="All Alerts" end />
          <NavItem to="/alerts/new" icon={<AlertTriangle size={18} />} label="New Alert" />
          <NavItem to="/operators" icon={<Settings size={18} />} label="Operators" />
        </nav>

        {/* User profile + logout */}
        {user && (
          <div className="p-4 border-t border-dim">
            <div className="flex items-center gap-3 mb-3">
              {user.avatar_url ? (
                <img
                  src={user.avatar_url}
                  alt={user.display_name}
                  className="w-8 h-8 rounded-full object-cover"
                />
              ) : (
                <div className="w-8 h-8 rounded-full bg-blue-600/30 flex items-center justify-center text-blue-400 text-sm font-semibold">
                  {user.display_name[0]?.toUpperCase()}
                </div>
              )}
              <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-main truncate">{user.display_name}</p>
                <p className="text-xs text-faint truncate">@{user.username}</p>
              </div>
            </div>
            <button
              onClick={logout}
              className="w-full flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs text-dim hover:bg-elevated hover:text-main transition-colors"
            >
              <LogOut size={13} />
              Sign out
            </button>
          </div>
        )}
      </aside>

      <main className="flex-1 overflow-auto bg-canvas">
        <Outlet />
      </main>
    </div>
  )
}

function NavItem({ to, icon, label, end }: { to: string; icon: ReactNode; label: string; end?: boolean }) {
  return (
    <NavLink
      to={to}
      end={end}
      className={({ isActive }) =>
        clsx(
          'flex items-center gap-3 px-3 py-2 rounded-lg text-sm transition-colors',
          isActive
            ? 'bg-blue-600/20 text-blue-500 dark:text-blue-400 font-medium'
            : 'text-dim hover:bg-elevated hover:text-main',
        )
      }
    >
      {icon}
      {label}
    </NavLink>
  )
}
