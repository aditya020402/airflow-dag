import client from './client'

export interface Alert {
  id: string
  external_id: string | null
  source: 'bigpanda' | 'manual' | 'webhook'
  status: 'pending' | 'triaging' | 'triaged' | 'issue_created' | 'resolving' | 'resolved' | 'failed'
  title: string | null
  severity: string | null
  affected_service: string | null
  affected_environment: string | null
  classification: Record<string, unknown> | null
  root_cause: Record<string, unknown> | null
  confidence: number | null
  gitlab_issue_id: number | null
  gitlab_issue_url: string | null
  created_at: string
  updated_at: string
}

export interface AlertListResponse {
  items: Alert[]
  total: number
  page: number
  page_size: number
}

export interface ManualAlertInput {
  title: string
  description: string
  severity: 'critical' | 'high' | 'medium' | 'low'
  affected_service?: string
  affected_environment?: string
  additional_context?: string
  raw_payload?: Record<string, unknown>
}

export interface TriageStatus {
  alert_id: string
  status: string
  classification: Record<string, unknown> | null
  root_cause: Record<string, unknown> | null
  confidence: number | null
  similar_incidents: unknown[] | null
  draft_issue: Record<string, unknown> | null
  gitlab_issue_id: number | null
  gitlab_issue_url: string | null
  re_analysis_count: number
}

export interface TriageApproval {
  approval_status: 'approved' | 'rejected' | 'edited'
  user_edits: Record<string, unknown>
  feedback?: string
  reviewer_notes?: string
}

export const alertsApi = {
  list: (page = 1, status?: string): Promise<AlertListResponse> =>
    client.get('/alerts', { params: { page, page_size: 20, status } }).then((r: { data: AlertListResponse }) => r.data),

  get: (id: string): Promise<Alert> =>
    client.get(`/alerts/${id}`).then((r: { data: Alert }) => r.data),

  createManual: (data: ManualAlertInput): Promise<Alert> =>
    client.post('/alerts/manual', data).then((r: { data: Alert }) => r.data),

  createBigPanda: (data: Record<string, unknown>): Promise<Alert> =>
    client.post('/alerts/bigpanda', data).then((r: { data: Alert }) => r.data),

  getTriageStatus: (id: string): Promise<TriageStatus> =>
    client.get(`/triage/${id}/status`).then((r: { data: TriageStatus }) => r.data),

  approveTriage: (id: string, approval: TriageApproval): Promise<{ status: string; alert_id: string }> =>
    client.post(`/triage/${id}/approve`, approval).then((r: { data: { status: string; alert_id: string } }) => r.data),
}
