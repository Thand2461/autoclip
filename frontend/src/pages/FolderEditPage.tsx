import React, { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { t } from '../i18n'
import { Btn, Icon, ProgressLine, Row, Section, StatusDot } from '../ui'
import { isDrawable } from '../features/folderEdit/GraphicField'
import OptionRows, { DEFAULT_OPTIONS, withTemplate } from '../features/folderEdit/OptionRows'
import ScriptEditor from '../features/folderEdit/ScriptEditor'
import TemplateRow from '../features/folderEdit/TemplateRow'
import Timeline from '../features/folderEdit/Timeline'
import WriterRow from '../features/folderEdit/WriterRow'
import { useSceneHistory } from '../features/folderEdit/useSceneHistory'
import {
  errorText, folderEditApi, GEO, isActive, showError,
  type EditJob, type EditOptions, type EditSummary, type Readiness,
} from '../features/folderEdit/api'
import './FolderEditPage.css'

const jobName = (job: EditSummary) => job.name || `${t('folder_edit.untitled')} ${new Date(job.created_at * 1000).toLocaleString()}`

const JobStatus: React.FC<{ job: EditSummary }> = ({ job }) => {
  if (isActive(job)) return <StatusDot tone="accent" label={t(`folder_edit.stage.${job.stage || 'queued'}`)} />
  if (job.status === 'done') return <StatusDot tone="ok" label={t('folder_edit.done')} />
  if (job.status === 'cancelled') return <StatusDot tone="muted" label={t('folder_edit.cancelled')} />
  return <StatusDot tone="error" label={t('folder_edit.failed')} />
}

/** Poll every two seconds while something is running. */
function usePolling(load: () => Promise<boolean>) {
  useEffect(() => {
    let stopped = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const tick = async () => {
      const again = await load().catch(() => true)
      if (!stopped && again) timer = setTimeout(tick, 2000)
    }
    void tick()
    return () => { stopped = true; clearTimeout(timer) }
  }, [load])
}

const NewEdit: React.FC = () => {
  const navigate = useNavigate()
  const [ready, setReady] = useState<Readiness | null>(null)
  const [jobs, setJobs] = useState<EditSummary[]>([])
  const [files, setFiles] = useState<File[]>([])
  const [link, setLink] = useState('')
  const [music, setMusic] = useState<File | null>(null)
  const [note, setNote] = useState('')
  const [options, setOptions] = useState<EditOptions>(DEFAULT_OPTIONS)
  const [pictureKey, setPictureKey] = useState('')
  const [over, setOver] = useState(false)
  const [upload, setUpload] = useState<number | null>(null)

  useEffect(() => { folderEditApi.readiness().then(setReady).catch(() => undefined) }, [])
  usePolling(useCallback(async () => {
    const list = await folderEditApi.list()
    setJobs(list)
    return list.some(isActive)
  }, []))

  const choose = (list: FileList | null) => {
    if (!list?.length) return
    setFiles(Array.from(list))
    setLink('')
  }
  const saveKey = async () => {
    try {
      const { pictures } = await folderEditApi.savePictureKey(pictureKey.trim())
      setReady(value => value && { ...value, pictures })
      setPictureKey('')
    } catch (error) { showError(error) }
  }
  const start = async () => {
    const form = new FormData()
    files.forEach(file => form.append('files', file, file.webkitRelativePath || file.name))
    if (link.trim()) form.append('link', link.trim())
    if (music && options.music === 'own') form.append('music', music)
    form.append('name', files[0]?.webkitRelativePath.split('/')[0] || '')
    form.append('note', note.trim())
    form.append('options', JSON.stringify(options))
    setUpload(0)
    try {
      const job = await folderEditApi.create(form, setUpload)
      navigate(`/auto-edit/${job.id}`)
    } catch (error) {
      showError(error)
      setUpload(null)
    }
  }

  return (
    <div className="ac-page ac-page--narrow">
      <h1 className="ac-title">{t('folder_edit.title')}</h1>
      <p className="ac-sub">{t('folder_edit.subtitle')}</p>
      {ready && !ready.writer && (
        <p className="ac-note ac-note--warn">{t('folder_edit.need_writer')}</p>
      )}
      {ready && !ready.listening && (
        <p className="ac-note ac-note--warn">{t('folder_edit.need_listening')}{' '}
          <Btn size="sm" onClick={() => navigate('/settings?section=speech')}>{t('folder_edit.open_settings')}</Btn></p>
      )}

      {ready?.weak_model && (
        <p className="ac-note ac-note--warn">{t('folder_edit.weak_listening', { model: ready.weak_model })}{' '}
          <Btn size="sm" onClick={() => navigate('/settings?section=speech')}>{t('folder_edit.open_settings')}</Btn></p>
      )}

      <div className="fe-field">
        <div className="fe-drop" data-over={over}
          onDragOver={event => { event.preventDefault(); setOver(true) }}
          onDragLeave={() => setOver(false)}
          onDrop={event => { event.preventDefault(); setOver(false); choose(event.dataTransfer.files) }}>
          <b>{files.length ? t('folder_edit.selected', { n: files.length }) : t('folder_edit.drop')}</b>
          <div className="fe-drop-actions">
            <label className="ac-btn">{t('folder_edit.pick_files')}
              <input type="file" multiple accept="video/*,.srt" data-testid="fe-files" onChange={event => choose(event.target.files)} /></label>
            <label className="ac-btn">{t('folder_edit.pick_folder')}
              <input type="file" multiple {...{ webkitdirectory: '' }} onChange={event => choose(event.target.files)} /></label>
          </div>
        </div>
        <input className="ac-input fe-field" placeholder={t('folder_edit.drive')} aria-label={t('folder_edit.drive')} value={link}
          onChange={event => { setLink(event.target.value); if (event.target.value) setFiles([]) }} />
      </div>

      <TemplateRow preselect value={options.sample ?? null} onChange={sample => setOptions(current => withTemplate(current, sample))} />

      <div className="fe-field">
        <textarea className="ac-input ac-textarea" style={{ minHeight: 72 }} maxLength={1000} placeholder={t('folder_edit.note')}
          aria-label={t('folder_edit.note')} value={note} onChange={event => setNote(event.target.value)} />
        <WriterRow onChange={writer => setReady(value => value && { ...value, writer })} />
        <OptionRows value={options} onChange={setOptions} musicName={music?.name} onMusicFile={setMusic} />
        {options.pictures && ready && (
          <Row label={t('folder_edit.picture_source')} hint={t('folder_edit.picture_source_hint')}>
            <div className="fe-music">
              <span>{ready.pictures === 'pexels' ? 'Pexels' : 'Openverse'}</span>
              {ready.pictures === 'pexels'
                ? <Btn size="sm" variant="text" onClick={saveKey}>{t('删除')}</Btn>
                : <>
                  <input className="ac-input" type="password" autoComplete="off" maxLength={200} placeholder={t('folder_edit.picture_key')}
                    aria-label={t('folder_edit.picture_key')} value={pictureKey} onChange={event => setPictureKey(event.target.value)} />
                  <Btn size="sm" disabled={!pictureKey.trim()} onClick={saveKey}>{t('保存')}</Btn>
                </>}
            </div>
          </Row>
        )}
      </div>
      <div className="fe-actions">
        <Btn variant="cta" disabled={upload !== null || !ready?.writer || (!files.length && !link.trim()) || (options.music === 'own' && !music)} onClick={start}>
          {upload === null ? t('folder_edit.create') : t('folder_edit.uploading', { n: upload })}
        </Btn>
      </div>

      {jobs.length > 0 && (
        <Section title={t('folder_edit.recent')} count={jobs.length}>
          <div className="fe-list">
            {jobs.map(job => (
              <button type="button" key={job.id} className="fe-item" onClick={() => navigate(`/auto-edit/${job.id}`)}>
                {job.rendered_at ? <img className="fe-item-thumb" src={folderEditApi.posterUrl(job)} alt="" /> : <span className="fe-item-thumb" />}
                <span className="fe-item-body"><b>{jobName(job)}</b><JobStatus job={job} /></span>
              </button>
            ))}
          </div>
        </Section>
      )}
    </div>
  )
}

const EditResult: React.FC<{ id: string }> = ({ id }) => {
  const navigate = useNavigate()
  const [job, setJob] = useState<EditJob | null>(null)
  const { scenes, setScenes, reset, undo, redo } = useSceneHistory()
  const video = useRef<HTMLVideoElement>(null)
  const [options, setOptions] = useState<EditOptions>(DEFAULT_OPTIONS)
  const [note, setNote] = useState('')
  const [feedback, setFeedback] = useState('')
  const [musicName, setMusicName] = useState('')
  const [run, setRun] = useState(0)
  const [sending, setSending] = useState(false)

  // A new run (`run`) restarts polling; the finished job then refreshes the editable copy.
  usePolling(useCallback(async () => {
    void run
    try {
      const next = await folderEditApi.get(id)
      setJob(next)
      if (isActive(next)) return true
      reset(next.script?.scenes ?? [])
      // Edits from before the built-in music only know an own file.
      setOptions({ ...DEFAULT_OPTIONS, ...next.options, music: next.options.music ?? 'own' })
      setNote(next.note ?? '')
      if (next.status === 'done') setFeedback('')
      return false
    } catch (error) {
      if ((error as { response?: { status?: number } }).response?.status === 404) { navigate('/auto-edit'); return false }
      throw error
    }
  }, [id, run, navigate, reset]))

  if (!job) return <div className="ac-page" />
  const busy = isActive(job) || sending
  const drawable = scenes.every(scene => !scene.graphic || isDrawable(scene.graphic))
  const act = async (action: () => Promise<EditJob>) => {
    setSending(true)
    try {
      setJob(await action())
      setRun(value => value + 1)
    } catch (error) { showError(error) } finally { setSending(false) }
  }
  const render = () => act(() => folderEditApi.render(job.id, { scenes, options }))
  const pickMusic = async (file: File) => {
    setSending(true)
    try { await folderEditApi.uploadMusic(job.id, file); setMusicName(file.name) } catch (error) { showError(error) } finally { setSending(false) }
  }
  const remove = async () => {
    try { await folderEditApi.remove(job.id); navigate('/auto-edit') } catch (error) { showError(error) }
  }

  return (
    <div className="ac-page">
      <button type="button" className="ac-back" onClick={() => navigate('/auto-edit')}><Icon.Back /> {t('folder_edit.title')}</button>
      <h1 className="ac-title">{job.script?.title || jobName(job)}</h1>
      <JobStatus job={job} />
      {isActive(job) && (
        <div className="fe-progress">
          <p><span>{t(`folder_edit.stage.${job.stage || 'queued'}`)}</span><span>{job.progress}%</span></p>
          <ProgressLine percent={job.progress} busy={job.stage === 'writing' || job.stage === 'researching' || job.stage === 'queued'} />
          <div className="fe-actions"><Btn size="sm" onClick={() => { void folderEditApi.cancel(job.id).catch(showError) }}>{t('folder_edit.stop')}</Btn></div>
        </div>
      )}
      {job.error && (
        <div className="fe-progress">
          <p className="ac-note ac-note--error">{errorText(job.error.code)}</p>
          {job.error.detail && <p className="ac-hint">{job.error.detail}</p>}
        </div>
      )}
      {!busy && job.status !== 'done' && (
        <div className="fe-actions">
          <Btn variant="cta" onClick={() => act(() => folderEditApi.render(job.id, {}))}>{t('folder_edit.retry')}</Btn>
          {!job.rendered_at && <Btn variant="danger" onClick={remove}>{t('删除')}</Btn>}
        </div>
      )}

      <div className="fe-result">
        <div className="fe-player">
          {job.rendered_at
            ? <video ref={video} controls playsInline poster={folderEditApi.posterUrl(job)} src={folderEditApi.videoUrl(job)} />
            : <div className="fe-player-empty" />}
          {job.rendered_at && (
            <div className="fe-actions">
              <a className="ac-btn ac-btn--cta" href={folderEditApi.downloadUrl(job)}>{t('folder_edit.download')}</a>
              <Btn variant="danger" disabled={busy} onClick={remove}>{t('删除')}</Btn>
            </div>
          )}
        </div>
        <div>
          {job.script && scenes.length > 0 && (
            <Section title={t('folder_edit.script')} count={scenes.length} description={job.script.idea || t('folder_edit.script_hint')}>
              {job.script.picture_problem && scenes.some(scene => (scene.picture && !scene.picture.file) || (scene.graphic && (scene.graphic.kind === 'photo' || GEO.includes(scene.graphic.kind)) && !scene.graphic.file)) && (
                <p className="ac-note ac-note--warn">{errorText(job.script.picture_problem)}</p>
              )}
              {job.script.facts_problem && <p className="ac-note ac-note--warn">{errorText(job.script.facts_problem)}</p>}
              <div className="fe-revise">
                <b>{t('folder_edit.revise')}</b>
                <p className="ac-hint">{t('folder_edit.revise_hint')}</p>
                <textarea className="ac-input ac-textarea" maxLength={2000} rows={3} aria-label={t('folder_edit.revise')} value={feedback} disabled={busy} onChange={event => setFeedback(event.target.value)} />
                <Btn disabled={busy || !drawable || !feedback.trim()} onClick={() => act(() => folderEditApi.rewrite(job.id, { note: feedback.trim(), options, revise: true, scenes }))}>{t('folder_edit.revise_do')}</Btn>
              </div>
              <Timeline job={job} scenes={scenes} onChange={setScenes} video={video} disabled={busy} history={{ undo, redo }}
                changed={scenes !== job.script.scenes} onRender={() => { if (drawable) void render() }}
                shows={{ headline: options.headline, graphics: options.graphics !== false, pictures: options.pictures, sounds: options.sounds, music: options.music === 'off' ? '' : options.music === 'own' ? musicName || t('folder_edit.music_own') : t(`folder_edit.music_${options.music}`) }}
                onOpen={scene => document.getElementById(`fe-scene-${scene}`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })} />
              <ScriptEditor job={job} scenes={scenes} onChange={setScenes} disabled={busy} />
              <p className="ac-hint">{t('folder_edit.script_hint')} {t('folder_edit.written_by', { model: job.script.model })}</p>
              <OptionRows value={options} onChange={setOptions} showLength={false} musicName={musicName} onMusicFile={pickMusic} />
              <div className="fe-actions">
                <Btn variant="cta" disabled={busy || !drawable} onClick={render}>{t('folder_edit.render')}</Btn>
              </div>
              <WriterRow disabled={busy} />
              <TemplateRow job={job} disabled={busy} value={options.sample ?? null} onChange={sample => setOptions(current => withTemplate(current, sample))} />
              <textarea className="ac-input ac-textarea fe-field" style={{ minHeight: 72 }} maxLength={1000} placeholder={t('folder_edit.note')}
                aria-label={t('folder_edit.note')} value={note} disabled={busy} onChange={event => setNote(event.target.value)} />
              <div className="fe-actions">
                <Btn disabled={busy} onClick={() => act(() => folderEditApi.rewrite(job.id, { note: note.trim(), options }))}>{t('folder_edit.rewrite')}</Btn>
              </div>
            </Section>
          )}
          {!!job.script?.facts?.length && (
            <Section title={t('folder_edit.facts_found')} count={job.script.facts.length} description={t('folder_edit.facts_check')}>
              <ul className="fe-facts">
                {job.script.facts.map(fact => <li key={fact.id}>{fact.text} <a href={fact.url} target="_blank" rel="noreferrer">{fact.source}</a></li>)}
              </ul>
            </Section>
          )}
          {job.clips.length > 0 && (
            <Section title={t('folder_edit.clips')} count={job.clips.length}>
              <ul className="fe-clips">
                {job.clips.map(clip => (
                  <li key={clip.id}><span>{clip.name}</span>
                    <span>{clip.skipped ? t(`folder_edit.skipped.${clip.skipped}`) : `${Math.round(clip.duration)}s`}</span></li>
                ))}
              </ul>
            </Section>
          )}
        </div>
      </div>
    </div>
  )
}

const FolderEditPage: React.FC = () => {
  useTranslation()
  const { id } = useParams()
  return id ? <EditResult key={id} id={id} /> : <NewEdit />
}

export default FolderEditPage
