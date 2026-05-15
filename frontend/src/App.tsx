import { Routes, Route, Navigate } from 'react-router-dom'
import { AuthProvider } from './contexts/AuthContext'
import { ThemeProvider } from './contexts/ThemeContext'
import Layout from './components/Layout'
import ProtectedRoute from './components/ProtectedRoute'
import LoginPage from './pages/LoginPage'
import AuthCallbackPage from './pages/AuthCallbackPage'
import AlertInputPage from './pages/AlertInputPage'
import ProcessingPage from './pages/ProcessingPage'
import ReviewPage from './pages/ReviewPage'
import AlertsListPage from './pages/AlertsListPage'
import ResolutionPage from './pages/ResolutionPage'
import OperatorsPage from './pages/OperatorsPage'

export default function App() {
  return (
    <ThemeProvider>
    <AuthProvider>
      <Routes>
        {/* Public routes */}
        <Route path="/login" element={<LoginPage />} />
        <Route path="/auth/callback" element={<AuthCallbackPage />} />

        {/* Protected routes */}
        <Route
          path="/"
          element={
            <ProtectedRoute>
              <Layout />
            </ProtectedRoute>
          }
        >
          <Route index element={<Navigate to="/alerts" replace />} />
          <Route path="alerts" element={<AlertsListPage />} />
          <Route path="alerts/new" element={<AlertInputPage />} />
          <Route path="alerts/:id/processing" element={<ProcessingPage />} />
          <Route path="alerts/:id/review" element={<ReviewPage />} />
          <Route path="alerts/:id/resolution" element={<ResolutionPage />} />
          <Route path="operators" element={<OperatorsPage />} />
        </Route>
      </Routes>
    </AuthProvider>
    </ThemeProvider>
  )
}
