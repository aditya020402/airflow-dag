import client from './client'

export interface AuthUser {
  id: string
  username: string
  display_name: string
  avatar_url: string
  email: string | null
}

export const authApi = {
  me: (): Promise<AuthUser> =>
    client.get('/auth/me').then((r: { data: AuthUser }) => r.data),

  logout: (): Promise<void> =>
    client.post('/auth/logout').then(() => undefined),
}
