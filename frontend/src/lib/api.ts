import { useEffect, useState } from 'react'
import type { Row } from './utils'

/** Sessão da API: token HMAC emitido por `POST /api/auth/login`. O perfil escolhido define o ator no servidor. */
const TOKEN_KEY = 'lexgraph.token'
const PROFILE_KEY = 'lexgraph.profile'
const DEFAULT_PROFILE = 'mariana'
/** Evento disparado quando uma consulta de dados falha; o aplicativo mostra o motivo e oferece nova tentativa. */
export const LOAD_FAILED = 'lexgraph:load-failed'

let token = sessionStorage.getItem(TOKEN_KEY) || ''
let profile = sessionStorage.getItem(PROFILE_KEY) || DEFAULT_PROFILE
let pending: Promise<string> | null = null

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

export function currentProfile() {
  return profile
}

async function reason(response: Response) {
  const value = await response.json().catch(() => ({}))
  if (typeof value.detail === 'string') return value.detail
  return value.detail?.[0]?.msg || 'Não foi possível concluir a operação.'
}

/** Entra com um perfil simulado. Troca a sessão inteira: as próximas requisições usam o novo ator. */
export async function login(name: string) {
  const response = await fetch('/api/auth/login', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({profile: name}),
  })
  if (!response.ok) throw new ApiError(await reason(response), response.status)
  const data = await response.json()
  token = data.token
  profile = name
  sessionStorage.setItem(TOKEN_KEY, token)
  sessionStorage.setItem(PROFILE_KEY, profile)
  return data as Row
}

function session(): Promise<string> {
  if (token) return Promise.resolve(token)
  pending ??= login(profile).then(data => data.token as string).finally(() => {pending = null})
  return pending
}

/** Requisição autenticada. Com sessão expirada (401), entra de novo com o mesmo perfil e tenta uma vez. */
export async function fetchApi(path: string, init: RequestInit = {}): Promise<Response> {
  const attempt = async () => {
    const headers = new Headers(init.headers)
    headers.set('Authorization', 'Bearer ' + await session())
    return fetch('/api' + path, {...init, headers})
  }
  const first = await attempt()
  if (first.status !== 401) return first
  token = ''
  sessionStorage.removeItem(TOKEN_KEY)
  return attempt()
}

export async function api(path: string, payload?: object | FormData, method?: 'DELETE' | 'PATCH' | 'PUT'): Promise<any> {
  const init: RequestInit = {method: method ?? (payload === undefined ? 'GET' : 'POST')}
  if (method !== 'DELETE' && payload !== undefined) {
    if (payload instanceof FormData) init.body = payload
    else {
      init.body = JSON.stringify(payload)
      init.headers = {'Content-Type': 'application/json'}
    }
  }
  const response = await fetchApi(path, init)
  if (!response.ok) throw new ApiError(await reason(response), response.status)
  return response.json()
}

/** Baixa um arquivo protegido (DOCX, CSV) com a sessão atual. Um link simples não enviaria o token. */
export async function download(path: string, filename: string) {
  const response = await fetchApi(path)
  if (!response.ok) throw new ApiError(await reason(response), response.status)
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/** Acompanha uma tarefa em segundo plano até concluir. Falha da tarefa vira erro com o motivo registrado. */
export async function waitForJob(id: string, onStage?: (stage: string) => void, interval = 1000): Promise<Row> {
  const started = Date.now()
  for (;;) {
    const job = await api('/jobs/' + encodeURIComponent(id))
    onStage?.(job.stage)
    if (job.status === 'concluída') return job
    if (job.status === 'erro') throw new ApiError(job.error || 'A tarefa falhou.', 500)
    if (Date.now() - started > 600_000) throw new ApiError('A tarefa não terminou no tempo previsto.', 504)
    await new Promise(resolve => window.setTimeout(resolve, interval))
  }
}

/** Carrega um recurso da API. `ready` indica que a resposta chegou (com dado ou com falha), para não mostrar
 * esqueleto para sempre. `error` traz o motivo da falha; `current` indica que a resposta é da revisão atual. */
export function useDataState<T>(path: string, fallback: T, revision: number):
  {data: T; ready: boolean; current: boolean; error?: string} {
  const [result, setResult] = useState<{path: string; revision: number; data?: T; error?: string}>()
  useEffect(() => {
    let alive = true
    if (path) {
      api(path)
        .then(data => {if (alive) setResult({path, revision, data})})
        .catch((error: Error) => {
          if (!alive) return
          setResult({path, revision, error: error.message})
          window.dispatchEvent(new CustomEvent(LOAD_FAILED, {detail: {path, message: error.message}}))
        })
    }
    return () => {alive = false}
  }, [path, revision])
  const loaded = result?.path === path ? result : undefined
  return {
    data: loaded?.data ?? fallback,
    ready: Boolean(loaded),
    current: loaded?.revision === revision,
    error: loaded?.error,
  }
}

export function useData<T>(path: string, fallback: T, revision: number): T {
  return useDataState(path, fallback, revision).data
}
