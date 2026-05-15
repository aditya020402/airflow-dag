import axios, { InternalAxiosRequestConfig, AxiosResponse } from 'axios'
import toast from 'react-hot-toast'

const client = axios.create({
  baseURL: '/api/v1',
  headers: { 'Content-Type': 'application/json' },
  timeout: 30_000,
})

// Attach stored JWT to every request
client.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const token = localStorage.getItem('gh_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

client.interceptors.response.use(
  (res: AxiosResponse) => res,
  (error: unknown) => {
    const err = error as { response?: { status?: number; data?: { detail?: string } }; message?: string }
    const message = err.response?.data?.detail || err.message || 'Request failed'
    // Don't toast 401 errors — AuthContext handles those silently
    if (err.response?.status !== 401) {
      toast.error(message)
    }
    return Promise.reject(error)
  },
)

export default client
