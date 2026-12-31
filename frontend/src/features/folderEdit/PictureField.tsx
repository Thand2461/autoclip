import React, { useState } from 'react'
import { t } from '../../i18n'
import { Btn } from '../../ui'
import { folderEditApi, showError, type EditScene, type PictureCandidate, type ScenePicture } from './api'

/** The picture shown over one scene: search again, use an own file, set when it appears, or remove it. */
const PictureField: React.FC<{ jobId: string; scene: EditScene; onChange: (picture: ScenePicture | null) => void; disabled: boolean }> = ({ jobId, scene, onChange, disabled }) => {
  const [found, setFound] = useState<PictureCandidate[] | null>(null)
  const [busy, setBusy] = useState(false)
  const picture = scene.picture
  const off = disabled || busy
  if (!picture) {
    return (
      <Btn variant="text" size="sm" disabled={off}
        onClick={() => onChange({ start: scene.start, end: Math.min(scene.end, scene.start + 3), query: '', tried: true })}>{t('folder_edit.picture_add')}</Btn>
    )
  }
  const act = async (action: () => Promise<void>) => {
    setBusy(true)
    try { await action() } catch (error) { showError(error) } finally { setBusy(false) }
  }
  const use = (file: Partial<ScenePicture>) => { onChange({ ...picture, ...file, tried: true }); setFound(null) }
  const search = () => act(async () => setFound(await folderEditApi.searchPictures(picture.query.trim())))
  const time = (key: 'start' | 'end') => (
    <label className="fe-time">
      <span>{t(`folder_edit.${key}`)}</span>
      <input className="ac-input ac-input--mono" type="number" step={0.1} disabled={off} defaultValue={picture[key].toFixed(2)} key={`${key}-${picture[key]}`}
        onBlur={event => {
          const value = Math.min(scene.end, Math.max(scene.start, Number(event.target.value)))
          const valid = key === 'start' ? picture.end - value >= 0.5 : value - picture.start >= 0.5
          if (event.target.value !== '' && valid) onChange({ ...picture, [key]: value })
          else event.target.value = picture[key].toFixed(2)
        }} />
    </label>
  )
  return (
    <div className="fe-picture">
      {picture.file ? <img className="fe-picture-thumb" src={folderEditApi.pictureUrl(jobId, picture.file)} alt="" /> : <span className="fe-picture-thumb" />}
      <div className="fe-picture-body">
        <div className="fe-scene-fields">
          <label>
            <span>{t('folder_edit.picture')}</span>
            <input className="ac-input" maxLength={80} value={picture.query} placeholder={t('folder_edit.picture_query')} disabled={off}
              onChange={event => onChange({ ...picture, query: event.target.value })}
              onKeyDown={event => { if (event.key === 'Enter' && picture.query.trim()) void search() }} />
          </label>
          {time('start')}
          {time('end')}
        </div>
        <div className="fe-picture-actions">
          <Btn size="sm" disabled={off || !picture.query.trim()} onClick={search}>{t('folder_edit.picture_find')}</Btn>
          <label className="ac-btn ac-btn--sm">{t('folder_edit.picture_upload')}
            <input type="file" accept="image/*,video/*" disabled={off} onChange={event => {
              const file = event.target.files?.[0]
              event.target.value = ''
              if (file) void act(async () => use(await folderEditApi.uploadPicture(jobId, file)))
            }} /></label>
          <Btn variant="text" size="sm" disabled={off} onClick={() => { setFound(null); onChange(null) }}>{t('folder_edit.picture_remove')}</Btn>
        </div>
        {picture.file && picture.credit && (
          <p className="fe-credit">{picture.link ? <a href={picture.link} target="_blank" rel="noreferrer">{picture.credit}</a> : picture.credit}</p>
        )}
        {(found ? found.length === 0 : !picture.file && picture.query && picture.tried) && <p className="fe-credit">{t('folder_edit.picture_none')}</p>}
        {!!found?.length && (
          <div className="fe-found">
            {found.map(item => (
              <button type="button" key={item.id} title={`${item.title} · ${item.credit}`} disabled={off}
                onClick={() => act(async () => use(await folderEditApi.choosePicture(jobId, item.id)))}>
                <img src={item.thumb} alt={item.title} loading="lazy" referrerPolicy="no-referrer" />
                {item.kind === 'video' && <span>▶</span>}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

export default PictureField
