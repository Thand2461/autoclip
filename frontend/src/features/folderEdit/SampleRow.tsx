import React, { useEffect, useState } from 'react'
import { t } from '../../i18n'
import { Btn, Row } from '../../ui'
import { folderEditApi, showError, type LearnedSample } from './api'

const describe = ({ shot, captions }: LearnedSample) => [
  shot && t('folder_edit.sample_shot', { n: shot.toLocaleString() }),
  captions ? t('folder_edit.sample_words', { n: captions.words }) : t('folder_edit.sample_no_captions'),
].filter(Boolean).join(' · ')

/** Two words drawn the way the sample draws its captions. */
const Look: React.FC<{ captions: NonNullable<LearnedSample['captions']> }> = ({ captions }) => {
  const { color, accent, accent_plate: plate } = captions
  const text = captions.upper ? ['AA', 'BB'] : ['Aa', 'bb']
  return (
    <span className="fe-look" aria-hidden style={{ color, background: captions.plate ?? undefined }}>
      {text[0]} <b style={plate ? { background: accent ?? undefined } : { color: accent ?? undefined }}>{text[1]}</b>
    </span>
  )
}

/** Choose the sample video whose pace and captions this edit follows, or measure a new one. */
const SampleRow: React.FC<{ value: LearnedSample | null; onChange: (sample: LearnedSample | null) => void }> = ({ value, onChange }) => {
  const [list, setList] = useState<LearnedSample[]>([])
  const [busy, setBusy] = useState(false)
  useEffect(() => { folderEditApi.samples().then(setList).catch(() => undefined) }, [])
  // An edit keeps what it learned even after the sample is deleted.
  const shown = value && !list.some(sample => sample.id === value.id) ? [value, ...list] : list

  const add = async (file: File) => {
    setBusy(true)
    try {
      const sample = await folderEditApi.addSample(file)
      setList(current => [sample, ...current])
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
    <>
      <Row label={t('folder_edit.sample')} hint={t('folder_edit.sample_hint')}>
        <div className="fe-music">
          <label className="ac-btn ac-btn--sm" aria-disabled={busy}>{t(busy ? 'folder_edit.sample_busy' : 'folder_edit.sample_add')}
            <input type="file" accept="video/*" disabled={busy} data-testid="fe-sample" onChange={event => {
              const file = event.target.files?.[0]
              event.target.value = ''
              if (file) void add(file)
            }} /></label>
        </div>
      </Row>
      {shown.length > 0 && (
        <div className="fe-samples" role="radiogroup" aria-label={t('folder_edit.sample')}>
          <button type="button" role="radio" aria-checked={!value} onClick={() => onChange(null)}><b>{t('folder_edit.sample_none')}</b></button>
          {shown.map(sample => (
            <button type="button" role="radio" key={sample.id} aria-checked={value?.id === sample.id} onClick={() => onChange(sample)}>
              <img src={folderEditApi.sampleUrl(sample.id)} alt="" onError={event => { event.currentTarget.style.visibility = 'hidden' }} />
              <span><b>{sample.name}</b><small>{describe(sample)}</small>{sample.captions && <Look captions={sample.captions} />}</span>
            </button>
          ))}
          {value && list.some(sample => sample.id === value.id) && <Btn size="sm" variant="text" onClick={() => remove(value.id)}>{t('删除')}</Btn>}
        </div>
      )}
    </>
  )
}

export default SampleRow
