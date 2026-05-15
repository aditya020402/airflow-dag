import client from './client'

export interface ExecutionLog {
  pipeline_id: number
  status: string
  analysis: {
    status: string
    failure_reason: string | null
    failed_step: string | null
    is_retryable: boolean
    retry_suggestion: string | null
    resolution_confirmed: boolean
    summary: string
  }
}

export interface HumanInputNeeded {
  step_id: string
  operator_id: string
  param: string
  prompt: string
  current_value?: string
}

export interface ExecutionStatus {
  execution_id: string
  status: 'pending' | 'awaiting_input' | 'validating' | 'compiling' | 'running' | 'success' | 'failed' | 'cancelled'
  pipeline_id: number | null
  validation_errors: string[]
  execution_logs: ExecutionLog[]
  retry_count: number
  branch_name: string | null
  mr_url: string | null
  mr_iid: number | null
  human_inputs_needed: HumanInputNeeded[]
  dag_config: Record<string, unknown>
}

export interface ExecutionSummary {
  execution_id: string
  status: string
  pipeline_id: number | null
  branch_name: string | null
  mr_url: string | null
  mr_iid: number | null
  retry_count: number
  created_at: string | null
}

export const resolutionApi = {
  trigger: (issueId: string): Promise<{ job_id: string; execution_id: string; issue_id: string; status: string }> =>
    client.post(`/resolution/trigger/${issueId}`).then((r: { data: { job_id: string; execution_id: string; issue_id: string; status: string } }) => r.data),

  approve: (executionId: string): Promise<{ status: string; execution_id: string }> =>
    client.post(`/resolution/${executionId}/approve`).then((r: { data: { status: string; execution_id: string } }) => r.data),

  getStatus: (executionId: string): Promise<ExecutionStatus> =>
    client.get(`/resolution/${executionId}/status`).then((r: { data: ExecutionStatus }) => r.data),

  listForAlert: (alertId: string): Promise<ExecutionSummary[]> =>
    client.get(`/resolution/alert/${alertId}`).then((r: { data: ExecutionSummary[] }) => r.data),

  submitUserInputs: (executionId: string, inputs: Record<string, string>): Promise<{ status: string; execution_id: string }> =>
    client.post(`/resolution/${executionId}/user-inputs`, { inputs }).then((r: { data: { status: string; execution_id: string } }) => r.data),

  updateConfig: (executionId: string, dagConfig: Record<string, unknown>): Promise<{ status: string; execution_id: string }> =>
    client.patch(`/resolution/${executionId}/config`, { dag_config: dagConfig }).then((r: { data: { status: string; execution_id: string } }) => r.data),
}
