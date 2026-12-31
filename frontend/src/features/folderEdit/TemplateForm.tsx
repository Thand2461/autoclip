import React, { useState } from 'react'
import { t } from '../../i18n'
import { Btn } from '../../ui'
import { acToast } from '../../ui/toast'
import { folderEditApi, GEO, showError, type EditJob, type GraphicKind, type LearnedSample } from './api'

const KINDS: GraphicKind[] = [...GEO, 'number', 'bars', 'compare', 'photo', 'people', 'list', 'steps', 'title']
const TRANSITIONS = ['cut', 'leak', 'white', 'black', 'dissolve', 'slide']
const COLOURS = { accent: '#F5AE1C', strong: '#B3163A', dark: '#121416', dark2: '#2C3036' }

interface Props {
  sample: LearnedSample
  title: string
  /** The edit the template is saved from: its picture and the feedback that was worked in. */
  job?: EditJob
  onSaved: (sample: LearnedSample) => void
  onClose: () => void
}

/** Everything a template tells the AI, open for changes. */
const TemplateForm: React.FC<Props> = ({ sample, title, job, onSaved, onClose }) => {
  const [draft, setDraft] = useState<LearnedSample>(() => ({
    ...sample, name: sample.builtin ? `${title} 2` : title,
    rules: [sample.rules, ...(job?.feedback ?? []).filter(line => !sample.rules?.includes(line))].filter(Boolean).join('\n').slice(0, 4000),
  }))
  const [busy, setBusy] = useState(false)
  const set = (change: Partial<LearnedSample>) => setDraft(current => ({ ...current, ...change }))
  const theme = draft.theme ?? COLOURS
  const plan = draft.graphics ?? { share: 0, kinds: [] }
  const save = async () => {
    setBusy(true)
    try {
      const graphics = plan.kinds.length && plan.share > 0 ? plan : null
      onSaved(await folderEditApi.saveSample({ ...draft, name: draft.name.trim(), graphics }, job?.rendered_at ? job.id : undefined))
      acToast.success(t('folder_edit.template_saved'))
    } catch (error) { showError(error); setBusy(false) }
  }
  const words = (key: 'summary' | 'outline' | 'rules', max: number, rows: number) => (
    <label><span>{t(`folder_edit.template_${key}`)}</span>
      <textarea className="ac-input ac-textarea" maxLength={max} rows={rows} value={draft[key] ?? ''} disabled={busy} onChange={event => set({ [key]: event.target.value })} /></label>
  )
  return (
    <div className="fe-template-form">
      <label><span>{t('folder_edit.template_name')}</span>
        <input className="ac-input" maxLength={120} value={draft.name} disabled={busy} onChange={event => set({ name: event.target.value })} /></label>
      {words('summary', 600, 2)}
      {words('outline', 2000, 4)}
      {words('rules', 4000, 9)}
      <fieldset disabled={busy}>
        <legend>{t('folder_edit.template_kinds')}</legend>
        {KINDS.map(kind => (
          <label key={kind} className="fe-check"><input type="checkbox" checked={plan.kinds.includes(kind)}
            onChange={event => set({ graphics: { share: plan.share || 0.5, kinds: event.target.checked ? [...plan.kinds, kind] : plan.kinds.filter(other => other !== kind) } })} /> {t(`folder_edit.graphic_${kind}`)}</label>
        ))}
      </fieldset>
      <div className="fe-graphic-fields">
        <label><span>{t('folder_edit.template_share')}</span>
          <input className="ac-input ac-input--mono" type="number" min={0} max={90} step={5} value={Math.round(plan.share * 100)} disabled={busy}
            onChange={event => set({ graphics: { ...plan, share: Math.min(0.9, Math.max(0, Number(event.target.value) / 100)) } })} /></label>
        <label><span>{t('folder_edit.template_transition')}</span>
          <select className="ac-input" value={draft.transition ?? 'cut'} disabled={busy} onChange={event => set({ transition: event.target.value })}>
            {TRANSITIONS.map(kind => <option key={kind} value={kind}>{t(`folder_edit.transition_${kind}`)}</option>)}
          </select></label>
        {(['accent', 'strong'] as const).map(key => (
          <label key={key}><span>{t(`folder_edit.template_${key}`)}</span>
            <input className="ac-input" type="color" value={theme[key]} disabled={busy} onChange={event => set({ theme: { ...theme, [key]: event.target.value.toUpperCase() } })} /></label>
        ))}
      </div>
      {sample.builtin && <p className="ac-hint">{t('folder_edit.template_copy_hint')}</p>}
      <div className="fe-learn">
        <Btn size="sm" disabled={busy || !draft.name.trim()} onClick={save}>{t('保存')}</Btn>
        <Btn size="sm" variant="text" disabled={busy} onClick={onClose}>{t('取消')}</Btn>
      </div>
    </div>
  )
}

export default TemplateForm
