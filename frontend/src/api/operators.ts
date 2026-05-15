import client from './client'

export interface Operator {
  id: string
  operator_id: string
  version: string
  name: string
  description: string
  parameters_schema: Record<string, unknown>
  output_schema: Record<string, unknown>
  constraints: Record<string, unknown>
  safety_rules: Record<string, unknown>
  adapter_type: string
  adapter_config: Record<string, unknown>
  allowed_environments: string[]
  airflow_operator_class: string | null
  code_template: string | null
  is_active: boolean
  requires_approval: boolean
  human_required_params: string[]
  human_param_prompts: Record<string, string>
  created_at: string
}

export interface OperatorUpdate {
  name?: string
  description?: string
  parameters_schema?: Record<string, unknown>
  output_schema?: Record<string, unknown>
  constraints?: Record<string, unknown>
  safety_rules?: Record<string, unknown>
  adapter_type?: string
  adapter_config?: Record<string, unknown>
  allowed_environments?: string[]
  airflow_operator_class?: string | null
  code_template?: string | null
  is_active?: boolean
  requires_approval?: boolean
  human_required_params?: string[]
  human_param_prompts?: Record<string, string>
}

export interface OperatorRequestCreate {
  name: string
  operator_id: string
  description: string
  justification: string
  adapter_type: string
  airflow_operator_class?: string | null
  allowed_environments?: string[]
  requires_approval?: boolean
  code_template?: string | null
  parameters_schema?: Record<string, unknown>
  output_schema?: Record<string, unknown>
  safety_rules?: Record<string, unknown>
  constraints?: Record<string, unknown>
  human_required_params?: string[]
  human_param_prompts?: Record<string, string>
}

export interface OperatorRequest {
  iid: number
  title: string
  state: string
  labels: string[]
  web_url: string
  created_at: string
  author: string
  is_approved: boolean
  is_rejected: boolean
  is_pending: boolean
}

export const operatorsApi = {
  list: (): Promise<Operator[]> =>
    client.get('/operators').then((r: { data: Operator[] }) => r.data),

  get: (operatorId: string, version = '1.0.0'): Promise<Operator> =>
    client.get(`/operators/${operatorId}`, { params: { version } }).then((r: { data: Operator }) => r.data),

  create: (data: Omit<Operator, 'id' | 'created_at' | 'is_active'>): Promise<Operator> =>
    client.post('/operators', data).then((r: { data: Operator }) => r.data),

  update: (operatorId: string, data: OperatorUpdate, version = '1.0.0'): Promise<Operator> =>
    client.put(`/operators/${operatorId}`, data, { params: { version } }).then((r: { data: Operator }) => r.data),

  submitRequest: (data: OperatorRequestCreate): Promise<{ iid: number; web_url: string; title: string }> =>
    client.post('/operators/requests', data).then((r: { data: { iid: number; web_url: string; title: string } }) => r.data),

  listRequests: (): Promise<OperatorRequest[]> =>
    client.get('/operators/requests').then((r: { data: OperatorRequest[] }) => r.data),

  getRequestData: (iid: number): Promise<OperatorRequestCreate & { version?: string; adapter_config?: Record<string, unknown> }> =>
    client.get(`/operators/requests/${iid}`).then((r: { data: OperatorRequestCreate & { version?: string; adapter_config?: Record<string, unknown> } }) => r.data),

  resubmitRequest: (iid: number, data: OperatorRequestCreate): Promise<{ iid: number; web_url: string; title: string }> =>
    client.post(`/operators/requests/${iid}/resubmit`, data).then((r: { data: { iid: number; web_url: string; title: string } }) => r.data),

  importRequest: (iid: number): Promise<Operator> =>
    client.post(`/operators/requests/${iid}/import`).then((r: { data: Operator }) => r.data),
}
