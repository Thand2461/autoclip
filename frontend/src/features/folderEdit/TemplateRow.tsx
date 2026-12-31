import React, { useEffect, useRef, useState } from 'react'
import { t } from '../../i18n'
import { Btn, Section } from '../../ui'
import TemplateForm from './TemplateForm'
import { folderEditApi, showError, type EditJob, type LearnedSample } from './api'

const MOST = 6

const NUMBERS = '5011e1157a11'
const builtIn = (sample: LearnedSample) => (sample.id === NUMBERS ? 'folder_edit.template_numbers' : 'folder_edit.template_estate')
const title = (sample: LearnedSample) => (sample.builtin ? t(builtIn(sample)) : sample.name)
const describe = (sample: LearnedSample) => {
  if (sample.builtin) return t(`${builtIn(sample)}_about`)
  if (sample.summary) return sample.summary
  return [
    sample.shot && t('folder_edit.sample_shot', { n: sample.shot.toLocaleString() }),
    sample.captions ? t('folder_edit.sample_words', { n: sample.captions.words }) : t('folder_edit.sample_no_captions'),
  ].filter(Boolean).join(' · ')
}

interface Props {
  value: LearnedSample | null
  onChange: (sample: LearnedSample | null) => void
  /** Start with the template that comes with the app. */
  preselect?: boolean
  /** The finished edit this row belongs to. Its style can be saved as a template. */
  job?: EditJob
  disabled?: boolean
}

/** Choose the editing style of this video, or learn a new one from sample videos. */
const TemplateRow: React.FC<Props> = ({ value, onChange, preselect, job, disabled }) => {
  const [list, setList] = useState<LearnedSample[]>([])
  const [files, setFiles] = useState<File[]>([])
  const [name, setName] = useState('')
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const choose = useRef(onChange)
  choose.current = onChange
  useEffect(() => {
    let gone = false
    folderEditApi.samples().then(samples => {
      if (gone) return
      setList(samples)
      const ready = samples.find(sample => sample.builtin)
      if (preselect && ready) choose.current(ready)
    }).catch(() => undefined)
    return () => { gone = true }
  }, [preselect])
  // An edit keeps what it learned even after the template is deleted.
  const shown = value && !list.some(sample => sample.id === value.id) ? [value, ...list] : list

  const learn = async () => {
    setBusy(true)
    try {
      const sample = await folderEditApi.addSample(files, name.trim())
      setList(current => [sample, ...current])
      setFiles([])
      setName('')
      onChange(sample)
    } catch (error) { showError(error) } finally { setBusy(false) }
  }
  const remove = async (id: string) => {
    try {
      await folderEditApi.removeSample(id)
      setList(current => current.filter(sample => sample.id !== id))
      onChange(null)
    } catch (error) { showError(error) }
  }

  return (
    <Section title={t('folder_edit.template')} description={t('folder_edit.template_hint')}>
      <div className="fe-samples fe-templates" role="radiogroup" aria-label={t('folder_edit.template')}>
        {shown.map(sample => (
          <button type="button" role="radio" key={sample.id} disabled={disabled} aria-checked={value?.id === sample.id} onClick={() => { setEditing(false); onChange(sample) }}>
            <img src={folderEditApi.sampleUrl(sample.id)} alt="" onError={event => { event.currentTarget.style.visibility = 'hidden' }} />
            <span><b>{title(sample)}</b><small>{describe(sample)}</small></span>
          </button>
        ))}
        <button type="button" role="radio" disabled={disabled} aria-checked={!value} onClick={() => { setEditing(false); onChange(null) }}><span><b>{t('folder_edit.sample_none')}</b><small>{t('folder_edit.template_none_about')}</small></span></button>
      </div>
      {value?.problem && <p className="ac-note ac-note--warn">{t('folder_edit.template_unseen')}</p>}
      {value && editing && (
        <TemplateForm key={value.id} sample={value} title={title(value)} job={job} onClose={() => setEditing(false)} onSaved={saved => {
          setList(current => (current.some(sample => sample.id === saved.id) ? current.map(sample => (sample.id === saved.id ? saved : sample)) : [saved, ...current]))
          setEditing(false)
          onChange(saved)
        }} />
      )}
      {value && !editing && (value.rules || value.outline) && (
        <details className="fe-details">
          <summary>{t('folder_edit.template_details')}</summary>
          {value.outline && <p>{value.outline}</p>}
          {value.rules && <ul>{value.rules.split('\n').filter(Boolean).map((rule, i) => <li key={i}>{rule}</li>)}</ul>}
        </details>
      )}
      <div className="fe-learn">
        <label className="ac-btn ac-btn--sm" aria-disabled={busy || disabled}>{files.length ? t('folder_edit.selected', { n: files.length }) : t('folder_edit.template_learn')}
          <input type="file" multiple accept="video/*" disabled={busy || disabled} data-testid="fe-sample" onChange={event => {
            const picked = Array.from(event.target.files ?? []).slice(0, MOST)
            event.target.value = ''
            if (picked.length) { setFiles(picked); setName(current => current || picked[0].name.replace(/\.[^.]+$/, '').slice(0, 60)) }
          }} /></label>
        {files.length > 0 && (
          <>
            <input className="ac-input" maxLength={120} value={name} disabled={busy} placeholder={t('folder_edit.template_name')} aria-label={t('folder_edit.template_name')} onChange={event => setName(event.target.value)} />
            <Btn size="sm" disabled={busy} onClick={learn}>{t(busy ? 'folder_edit.sample_busy' : 'folder_edit.template_start')}</Btn>
            {!busy && <Btn size="sm" variant="text" onClick={() => setFiles([])}>{t('取消')}</Btn>}
          </>
        )}
        {!files.length && value && !editing && <Btn size="sm" disabled={disabled} onClick={() => setEditing(true)}>{t(job ? 'folder_edit.template_save_edit' : 'folder_edit.template_edit')}</Btn>}
        {!files.length && value && !value.builtin && list.some(sample => sample.id === value.id) && <Btn size="sm" variant="text" disabled={disabled} onClick={() => remove(value.id)}>{t('folder_edit.template_delete')}</Btn>}
      </div>
    </Section>
  )
}

export default TemplateRow
