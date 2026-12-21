export type Language = 'te-IN' | 'hi-IN' | 'en-IN'
export const languageNames: Record<Language, string> = {
  'te-IN': 'Telugu', 'hi-IN': 'Hindi', 'en-IN': 'English',
}
export type Account = { organization: string; role: 'admin' | 'operator' | 'viewer' }
export type Agent = { id: string; name: string; language: Language }
export type DashboardData = {
  agents: number; contacts: number; call_sessions: number; appointments: number;
  recent_agents: Agent[]; providers: Record<string, string>; live_calling_enabled: boolean;
}
export type Readiness = { status: string; checks: { postgres: boolean; redis: boolean } }

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message) }
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, { credentials: 'same-origin', ...init })
  } catch (error) {
    if (init?.signal?.aborted) throw error
    throw new ApiError(0, 'Could not reach the backend. Try again.')
  }
  if (!response.ok && !(path === '/health/ready' && response.status === 503)) {
    const body = await response.json().catch(() => null)
    throw new ApiError(response.status, typeof body?.detail === 'string'
      ? body.detail : 'The backend could not complete the request. Try again.')
  }
  if (response.status === 204) return undefined as T
  try {
    return await response.json() as T
  } catch {
    throw new ApiError(response.status, 'The backend returned an invalid response.')
  }
}

export function post<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

export const errorMessage = (error: unknown) => error instanceof Error ? error.message : 'Something went wrong.'
