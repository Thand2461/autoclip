import axios from 'axios'
import { apiTokenHeaders } from '../../services/apiToken'
import { buildApiUrl } from '../../utils/apiConfig'

export interface EditOptions {
  target_seconds: number
  style: 'bold' | 'clean' | 'box'
  captions: 'auto' | 'on' | 'off'
  headline: boolean
  cut_silence: boolean
  zoom: boolean
}
export interface EditScene {
  id: string
  clip: string
  start: number
  end: number
  headline: string
  captions: { start: number; end: number; text: string }[]
}
export interface EditSummary {
  id: string
  name: string
  created_at: number
  status: 'draft' | 'queued' | 'running' | 'done' | 'failed' | 'cancelled'
  stage: string
  progress: number
  error: { code: string; detail: string } | null
  rendered_at: number | null
  duration?: number | null
}
export interface EditJob extends EditSummary {
  options: EditOptions
  note?: string
  clips: { id: string; name: string; duration: number; skipped: string | null; lines: unknown[] | null }[]
  script: { title: string; idea: string; model: string; scenes: EditScene[] } | null
}
export interface Readiness { writer: string | null; listening: boolean }

const url = (path = '') => buildApiUrl(`/folder-edits${path}`)
const headers = () => ({ headers: apiTokenHeaders() })

export const folderEditApi = {
  readiness: async () => (await axios.get<Readiness>(url('/readiness'), headers())).data,
  list: async () => (await axios.get<EditSummary[]>(url(), headers())).data,
  get: async (id: string) => (await axios.get<EditJob>(url(`/${id}`), headers())).data,
  create: async (form: FormData, onProgress: (percent: number) => void) =>
    (await axios.post<EditJob>(url(), form, {
      ...headers(),
      onUploadProgress: event => onProgress(event.total ? Math.round((event.loaded / event.total) * 100) : 0),
    })).data,
  render: async (id: string, body: { scenes?: EditScene[]; options?: EditOptions }) =>
    (await axios.post<EditJob>(url(`/${id}/render`), body, headers())).data,
  rewrite: async (id: string, body: { note: string; options: EditOptions }) =>
    (await axios.post<EditJob>(url(`/${id}/rewrite`), body, headers())).data,
  cancel: async (id: string) => { await axios.post(url(`/${id}/cancel`), {}, headers()) },
  remove: async (id: string) => { await axios.delete(url(`/${id}`), headers()) },
  videoUrl: (job: EditSummary) => url(`/${job.id}/video?v=${job.rendered_at ?? 0}`),
  downloadUrl: (job: EditSummary) => url(`/${job.id}/video?download=true`),
  posterUrl: (job: EditSummary) => url(`/${job.id}/poster?v=${job.rendered_at ?? 0}`),
}

/** Code of a failure the page has its own sentence for. */
export function errorCode(error: unknown): string {
  const detail = axios.isAxiosError(error) ? error.response?.data?.detail : null
  return detail && typeof detail === 'object' && typeof detail.code === 'string' ? detail.code : 'unexpected'
}
export const isActive = (job: Pick<EditSummary, 'status'>) => job.status === 'queued' || job.status === 'running'
