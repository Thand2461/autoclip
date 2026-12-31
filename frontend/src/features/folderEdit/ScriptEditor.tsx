import React from 'react'
import { t } from '../../i18n'
import { Btn } from '../../ui'
import GraphicField from './GraphicField'
import PictureField from './PictureField'
import type { EditJob, EditScene } from './api'

const ScriptEditor: React.FC<{ job: EditJob; scenes: EditScene[]; onChange: (scenes: EditScene[]) => void; disabled: boolean }> = ({ job, scenes, onChange, disabled }) => {
  const clips = new Map(job.clips.map(clip => [clip.id, clip]))
  const patch = (index: number, change: Partial<EditScene>) => onChange(scenes.map((scene, i) => (i === index ? { ...scene, ...change } : scene)))
  const move = (index: number, by: number) => {
    const next = [...scenes]
    const [scene] = next.splice(index, 1)
    next.splice(index + by, 0, scene)
    onChange(next)
  }
  return (
    <ol className="fe-scenes">
      {scenes.map((scene, index) => {
        const clip = clips.get(scene.clip)
        const number = (key: 'start' | 'end') => (
          <label className="fe-time">
            <span>{t(`folder_edit.${key}`)}</span>
            <input className="ac-input ac-input--mono" type="number" step={0.1} min={0} max={clip?.duration} disabled={disabled}
              defaultValue={scene[key].toFixed(2)} key={`${scene.id}-${key}-${scene[key]}`}
              onBlur={event => {
                const value = Math.min(clip?.duration ?? Infinity, Math.max(0, Number(event.target.value)))
                const valid = key === 'start' ? scene.end - value >= 0.3 : value - scene.start >= 0.3
                if (event.target.value !== '' && valid) patch(index, { [key]: value })
                else event.target.value = scene[key].toFixed(2)
              }} />
          </label>
        )
        return (
          <li key={scene.id} id={`fe-scene-${scene.id}`} className="fe-scene">
            <div className="fe-scene-head">
              <span className="fe-scene-name"><b>{t('folder_edit.scene', { n: index + 1 })}</b> {clip?.name}</span>
              <Btn variant="text" size="sm" disabled={disabled || index === 0} onClick={() => move(index, -1)}>{t('folder_edit.move_up')}</Btn>
              <Btn variant="text" size="sm" disabled={disabled || index === scenes.length - 1} onClick={() => move(index, 1)}>{t('folder_edit.move_down')}</Btn>
              <Btn variant="danger" size="sm" disabled={disabled || scenes.length === 1} onClick={() => onChange(scenes.filter((_, i) => i !== index))}>{t('删除')}</Btn>
            </div>
            <div className="fe-scene-fields">
              <label className="fe-headline">
                <span>{t('folder_edit.big_text')}</span>
                <input className="ac-input" maxLength={40} value={scene.headline} disabled={disabled} onChange={event => patch(index, { headline: event.target.value })} />
              </label>
              {number('start')}
              {number('end')}
            </div>
            {scene.captions.map((caption, i) => (
              <React.Fragment key={i}>
              <div className="fe-line">
              <input className="ac-input" maxLength={300} value={caption.text} disabled={disabled} aria-label={t('folder_edit.captions')}
                onChange={event => patch(index, { captions: scene.captions.map((c, k) => (k === i ? { ...c, text: event.target.value } : c)) })} />
              {!scene.graphic && <label className="fe-check"><input type="checkbox" checked={!!caption.punch} disabled={disabled}
                onChange={event => patch(index, { captions: scene.captions.map((c, k) => (k === i ? { ...c, punch: event.target.checked } : c)) })} /> {t('folder_edit.punch')}</label>}
              </div>
              {!!caption.cuts?.length && (
                <p className="fe-cut">{t('folder_edit.removed', { text: caption.cuts.map(cut => `“${cut.text}”`).join(', ') })}
                  <Btn variant="text" size="sm" disabled={disabled} onClick={() => patch(index, {
                    captions: scene.captions.map((c, k) => (k === i ? { ...c, text: c.full || c.text, words: null, cuts: null } : c)),
                  })}>{t('folder_edit.keep')}</Btn></p>
              )}
              </React.Fragment>
            ))}
            <GraphicField key={`graphic-${scene.id}`} jobId={job.id} scene={scene} disabled={disabled} onChange={graphic => patch(index, { graphic })} />
            {!scene.graphic && <PictureField jobId={job.id} scene={scene} disabled={disabled} onChange={picture => patch(index, { picture })} />}
          </li>
        )
      })}
    </ol>
  )
}

export default ScriptEditor
