import axios from 'axios'
import { t } from '../../i18n'
import { apiTokenHeaders } from '../../services/apiToken'
import { acToast } from '../../ui/toast'
import { buildApiUrl } from '../../utils/apiConfig'

export interface LearnedSample {
  id: string
  name: string
  duration?: number
  shot: number | null
  captions: {
    base: number | null
    letters: number | null
    upper: boolean
    narrow?: boolean
    words: number
    color: string
    accent: string | null
    accent_plate: boolean
    plate: string | null
  } | null
  /** Ready-made templates come with the app and cannot be deleted. */
  builtin?: boolean
  summary?: string
  outline?: string
  rules?: string
  layout?: 'center' | 'bar'
  theme?: { accent: string; strong: string; dark: string; dark2: string } | null
  graphics?: { share: number; kinds: GraphicKind[] } | null
  transition?: string
  headline?: boolean
  facts?: boolean
  videos?: number
  /** Why no AI could look at the sample videos. */
  problem?: string
}
export type GraphicKind = 'number' | 'title' | 'bars' | 'compare' | 'list' | 'steps' | 'people' | 'photo' | GeoKind
/** Kinds that the app looks up and draws on a satellite map. */
export type GeoKind = 'map' | 'nearby' | 'route' | 'road'
export const GEO: GraphicKind[] = ['map', 'nearby', 'route', 'road']
/** A full-screen graphic that replaces the speaker for a while. */
export interface SceneGraphic {
  kind: GraphicKind
  start: number
  end: number
  over?: string
  main?: string
  under?: string
  icon?: string
  light?: boolean
  items?: { label: string; value?: string; icon?: string; place?: string; at?: number | null }[]
  mark?: number
  share?: number | null
  total?: number | null
  place?: string
  road?: string
  query?: string
  source?: string
  source_url?: string
  fact?: string
  file?: string | null
  credit?: string | null
  link?: string | null
  tried?: boolean
}
export interface Fact { id: string; at: string; text: string; source: string; url: string }
export interface EditOptions {
  target_seconds: number
  style: 'bold' | 'clean' | 'box'
  captions: 'auto' | 'on' | 'off'
  headline: boolean
  cut_silence: boolean
  cut_stumbles: boolean
  pictures: boolean
  music: 'off' | 'calm' | 'bright' | 'drive' | 'own'
  music_volume?: number
  sounds: boolean
  zoom: boolean
  sample?: LearnedSample | null
  graphics?: boolean
  facts?: boolean
}
export interface EditCaption {
  start: number
  end: number
  text: string
  full?: string | null
  words?: [number, number][] | null
  cuts?: { start: number; end: number; text: string }[] | null
  /** Phrases shown in the highlight colour. */
  marks?: string[] | null
  /** The picture moves closer to the speaker during this line. */
  punch?: boolean
}
export interface ScenePicture {
  start: number
  end: number
  query: string
  file?: string | null
  kind?: string | null
  credit?: string | null
  link?: string | null
  tried?: boolean
}
export interface PictureCandidate { id: string; kind: 'image' | 'video'; title: string; thumb: string; credit: string; link: string }
type PictureFile = Pick<ScenePicture, 'file' | 'kind' | 'credit' | 'link'>
export interface SceneSound { name: 'whoosh' | 'pop' | 'hit'; at: number }
/** What the last render used: the kept stretches of each scene and its effects. */
export interface RenderedScene { id: string; clip: string; start: number; end: number; parts: [number, number][]; sounds: SceneSound[] }
export interface SourceLine { start: number; end: number; text: string; words?: { start: number; end: number; text: string }[] }
export interface EditScene {
  id: string
  clip: string
  start: number
  end: number
  headline: string
  captions: EditCaption[]
  picture?: ScenePicture | null
  graphic?: SceneGraphic | null
  /** When the large text shows, in seconds of the clip. Without it: the whole scene. */
  headline_start?: number | null
  headline_end?: number | null
  /** Own choice of effects, in seconds after the start of the scene. Without it they are placed automatically. */
  sounds?: SceneSound[] | null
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
  /** What was changed on request since the first version. */
  feedback?: string[]
  clips: { id: string; name: string; duration: number; skipped: string | null; lines: SourceLine[] | null }[]
  timeline?: RenderedScene[]
  script: { title: string; idea: string; model: string; picture_problem?: string; facts?: Fact[]; facts_problem?: string; scenes: EditScene[] } | null
}
export interface Readiness { writer: string | null; listening: boolean; weak_model: string | null; pictures: 'pexels' | 'openverse' }

export type WriterId = 'chatgpt' | 'claude' | 'gemini' | 'antigravity'
export interface Writers {
  active: WriterId | null
  name: string | null
  writers: { id: WriterId; state: 'ready' | 'missing' | 'signed_out' }[]
}

const url = (path = '') => buildApiUrl(`/folder-edits${path}`)
const headers = () => ({ headers: apiTokenHeaders() })

export const folderEditApi = {
  readiness: async () => (await axios.get<Readiness>(url('/readiness'), headers())).data,
  writers: async () => (await axios.get<Writers>(url('/writers'), headers())).data,
  chooseWriter: async (writer: WriterId) => (await axios.put<Writers>(url('/writer'), { writer }, headers())).data,
  list: async () => (await axios.get<EditSummary[]>(url(), headers())).data,
  get: async (id: string) => (await axios.get<EditJob>(url(`/${id}`), headers())).data,
  create: async (form: FormData, onProgress: (percent: number) => void) =>
    (await axios.post<EditJob>(url(), form, {
      ...headers(),
      onUploadProgress: event => onProgress(event.total ? Math.round((event.loaded / event.total) * 100) : 0),
    })).data,
  render: async (id: string, body: { scenes?: EditScene[]; options?: EditOptions }) =>
    (await axios.post<EditJob>(url(`/${id}/render`), body, headers())).data,
  rewrite: async (id: string, body: { note: string; options: EditOptions; revise?: boolean; scenes?: EditScene[] }) =>
    (await axios.post<EditJob>(url(`/${id}/rewrite`), body, headers())).data,
  cancel: async (id: string) => { await axios.post(url(`/${id}/cancel`), {}, headers()) },
  remove: async (id: string) => { await axios.delete(url(`/${id}`), headers()) },
  savePictureKey: async (key: string) => (await axios.put<Pick<Readiness, 'pictures'>>(url('/picture-source'), { key }, headers())).data,
  searchPictures: async (q: string) => (await axios.get<PictureCandidate[]>(url('/picture-search'), { ...headers(), params: { q } })).data,
  choosePicture: async (id: string, candidate: string) => (await axios.post<PictureFile>(url(`/${id}/pictures`), { id: candidate }, headers())).data,
  uploadPicture: async (id: string, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return (await axios.post<PictureFile>(url(`/${id}/pictures/upload`), form, headers())).data
  },
  uploadMusic: async (id: string, file: File) => {
    const form = new FormData()
    form.append('file', file)
    await axios.post(url(`/${id}/music`), form, headers())
  },
  samples: async () => (await axios.get<LearnedSample[]>(url('/samples'), headers())).data,
  addSample: async (files: File[], name: string) => {
    const form = new FormData()
    files.forEach(file => form.append('file', file))
    form.append('name', name)
    return (await axios.post<LearnedSample>(url('/samples'), form, headers())).data
  },
  /** A ready-made template is kept as it is; the change becomes a new one. `job` gives the picture. */
  saveSample: async (sample: LearnedSample, job?: string) => (await axios.post<LearnedSample>(url('/samples/save'), { sample, job }, headers())).data,
  removeSample: async (id: string) => { await axios.delete(url(`/samples/${id}`), headers()) },
  sampleUrl: (id: string) => url(`/samples/${id}/picture`),
  soundUrl: (name: string) => url(`/sounds/${name}`),
  pictureUrl: (id: string, file: string) => url(`/${id}/pictures/${file}`),
  /** A small picture of a source clip; `at` is rounded to a tenth of a second. */
  frameUrl: (id: string, clip: string, at: number) => url(`/${id}/frames/${clip}/${Math.max(0, Math.round(at * 10))}`),
  videoUrl: (job: EditSummary) => url(`/${job.id}/video?v=${job.rendered_at ?? 0}`),
  downloadUrl: (job: EditSummary) => url(`/${job.id}/video?download=true`),
  posterUrl: (job: EditSummary) => url(`/${job.id}/poster?v=${job.rendered_at ?? 0}`),
}

const ERRORS = [
  'drive_link_invalid', 'drive_unreachable', 'drive_not_public', 'drive_empty', 'no_usable_clip', 'listen_failed',
  'no_model', 'no_speech', 'too_long', 'model_failed', 'script_invalid', 'interrupted', 'choose_source',
  'picture_key_invalid', 'picture_limit', 'picture_unreachable', 'picture_unusable', 'picture_expired',
  'music_unusable', 'sample_unusable', 'sample_empty', 'sample_too_many', 'graphics_missing', 'map_unreachable', 'map_not_found', 'facts_none', 'facts_unreachable',
]
export const errorText = (code: string) => t(`folder_edit.error.${ERRORS.includes(code) ? code : 'unexpected'}`)
export const showError = (error: unknown) => { acToast.error(errorText(errorCode(error))) }

/** Code of a failure the page has its own sentence for. */
export function errorCode(error: unknown): string {
  const detail = axios.isAxiosError(error) ? error.response?.data?.detail : null
  return detail && typeof detail === 'object' && typeof detail.code === 'string' ? detail.code : 'unexpected'
}
export const isActive = (job: Pick<EditSummary, 'status'>) => job.status === 'queued' || job.status === 'running'
