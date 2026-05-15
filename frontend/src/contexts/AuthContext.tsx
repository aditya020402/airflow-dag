import { createContext, useContext, useState, useEffect, ReactNode } from 'react'
import { authApi, AuthUser } from '../api/auth'

interface AuthContextValue {
  user: AuthUser | null
  isLoading: boolean
  logout: () => void
}

const AuthContext = createContext<AuthContextValue>({
  user: null,
  isLoading: true,
  logout: () => {},
})

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null)
  const [isLoading, setIsLoading] = useState(true)

  useEffect(() => {
    const token = localStorage.getItem('gh_token')
    if (!token) {
      setIsLoading(false)
      return
    }
    authApi
      .me()
      .then((u) => setUser(u))
      .catch(() => localStorage.removeItem('gh_token'))
      .finally(() => setIsLoading(false))
  }, [])

  const logout = () => {
    localStorage.removeItem('gh_token')
    setUser(null)
  }

  return (
    <AuthContext.Provider value={{ user, isLoading, logout }}>
      {children}
    </AuthContext.Provider>
  )
}

export const useAuth = () => useContext(AuthContext)
