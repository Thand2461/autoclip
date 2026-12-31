import React, { useState } from 'react'
import { t } from '../../i18n'
import { Btn } from '../../ui'
import { folderEditApi, GEO, type EditScene, type GraphicKind, type SceneGraphic } from './api'

const KINDS: GraphicKind[] = ['number', 'title', 'bars', 'compare', 'list', 'steps', 'people', 'photo', ...GEO]
const LISTED: GraphicKind[] = ['bars', 'compare', 'list', 'steps']

const toText = (items: SceneGraphic['items'], places: boolean) => (items ?? []).map(item => ((places ? item.place : item.value) ? `${item.label} = ${places ? item.place : item.value}` : item.label)).join('\n')
/** One item a line, `label = value`. An item that keeps its place keeps its icon and its moment. */
export function readItems(text: string, before: SceneGraphic['items'] = [], places = false): NonNullable<SceneGraphic['items']> {
  return text.split('\n').map(line => line.trim()).filter(Boolean).slice(0, 6).map((line, i) => {
    const at = line.lastIndexOf('=')
    const label = (at > 0 ? line.slice(0, at) : line).trim().slice(0, 60)
    const rest = at > 0 ? line.slice(at + 1).trim() : ''
    return { ...before[i], label, ...(places ? { value: '', place: rest.slice(0, 80) } : { value: rest.slice(0, 24) }) }
  })
}

/** Whether the app can draw the graphic as it is written now. */
export function isDrawable(graphic: SceneGraphic): boolean {
  const items = graphic.items ?? []
  if (LISTED.includes(graphic.kind)) return items.length >= 2 && (graphic.kind !== 'bars' || items.every(item => /\d/.test(item.value ?? '')))
  if (graphic.kind === 'road') return !!graphic.road?.trim()
  if (graphic.kind === 'nearby' || graphic.kind === 'route') return !!graphic.place?.trim() && items.length > 0
  if (graphic.kind === 'map') return !!graphic.place?.trim()
  if (graphic.kind === 'photo') return !!graphic.query?.trim()
  if (graphic.kind === 'people') return !!graphic.main?.trim() && !!graphic.share
  return !!graphic.main?.trim()
}

/** The graphic shown instead of the speaker: its kind and its words. */
const GraphicField: React.FC<{ jobId: string; scene: EditScene; onChange: (graphic: SceneGraphic | null) => void; disabled: boolean }> = ({ jobId, scene, onChange, disabled }) => {
  const graphic = scene.graphic
  const [items, setItems] = useState(() => toText(graphic?.items, !!graphic && GEO.includes(graphic.kind)))
  if (!graphic) {
    return (
      <Btn variant="text" size="sm" disabled={disabled}
        onClick={() => onChange({ kind: 'title', start: scene.start, end: scene.end, main: scene.headline || scene.captions[0]?.text.split(' ').slice(0, 5).join(' ') || '' })}>{t('folder_edit.graphic_add')}</Btn>
    )
  }
  const geo = GEO.includes(graphic.kind)
  const set = (change: Partial<SceneGraphic>) => onChange({ ...graphic, ...change })
  // Another place or name needs a new search, and the old credit no longer fits.
  const lookUp = (change: Partial<SceneGraphic>) => set({ ...change, file: null, credit: null, link: null, tried: false, ...(graphic.file && !graphic.fact ? { source: '' } : {}) })
  const field = (key: 'over' | 'main' | 'under' | 'source', max: number) => (
    <label key={key}><span>{t(`folder_edit.graphic_${key}`)}</span>
      <input className="ac-input" maxLength={max} value={graphic[key] ?? ''} disabled={disabled} onChange={event => set({ [key]: event.target.value })} /></label>
  )
  return (
    <div className="fe-graphic">
      <div className="fe-graphic-head">
        <select className="ac-input" value={graphic.kind} disabled={disabled} aria-label={t('folder_edit.graphic')} onChange={event => {
          const kind = event.target.value as GraphicKind
          setItems(toText(graphic.items, GEO.includes(kind)))
          lookUp({ kind, ...(kind === 'people' && !graphic.share ? { share: 0.7, total: 10 } : {}) })
        }}>{KINDS.map(kind => <option key={kind} value={kind}>{t(`folder_edit.graphic_${kind}`)}</option>)}</select>
        <label className="fe-check"><input type="checkbox" checked={!!graphic.light} disabled={disabled || geo || graphic.kind === 'photo'} onChange={event => set({ light: event.target.checked })} /> {t('folder_edit.graphic_light')}</label>
        <Btn variant="text" size="sm" disabled={disabled} onClick={() => { setItems(''); onChange(null) }}>{t('folder_edit.graphic_remove')}</Btn>
      </div>
      <div className="fe-graphic-fields">
        {field('over', 70)}{field('main', 80)}{field('under', 80)}
        {graphic.kind === 'road' && <label><span>{t('folder_edit.graphic_road_name')}</span>
          <input className="ac-input" maxLength={80} value={graphic.road ?? ''} disabled={disabled} onChange={event => lookUp({ road: event.target.value })} /></label>}
        {geo && <label><span>{t('folder_edit.graphic_place')}</span>
          <input className="ac-input" maxLength={80} value={graphic.place ?? ''} disabled={disabled} onChange={event => lookUp({ place: event.target.value })} /></label>}
        {graphic.kind === 'photo' && <label><span>{t('folder_edit.graphic_query')}</span>
          <input className="ac-input" maxLength={80} value={graphic.query ?? ''} disabled={disabled} onChange={event => lookUp({ query: event.target.value })} /></label>}
        {graphic.kind === 'people' && <label><span>{t('folder_edit.graphic_share')}</span>
          <input className="ac-input ac-input--mono" type="number" min={1} max={100} value={Math.round((graphic.share ?? 0) * 100)} disabled={disabled}
            onChange={event => set({ share: Math.min(1, Math.max(0.01, Number(event.target.value) / 100)) })} /></label>}
        {field('source', 160)}
      </div>
      {(LISTED.includes(graphic.kind) || graphic.kind === 'photo' || geo) && (
        <label className="fe-graphic-items"><span>{t(geo ? 'folder_edit.graphic_items_map' : graphic.kind === 'photo' ? 'folder_edit.graphic_label' : 'folder_edit.graphic_items')}</span>
          <textarea className="ac-input ac-textarea" rows={graphic.kind === 'photo' ? 1 : 4} value={items} disabled={disabled}
            onChange={event => { setItems(event.target.value); (geo ? lookUp : set)({ items: readItems(event.target.value, graphic.items, geo) }) }} /></label>
      )}
      {!isDrawable(graphic) && <p className="fe-credit">{t('folder_edit.graphic_incomplete')}</p>}
      {graphic.kind === 'photo' && graphic.file && <img className="fe-picture-thumb" src={folderEditApi.pictureUrl(jobId, graphic.file)} alt="" />}
      {(graphic.kind === 'photo' || geo) && graphic.tried && !graphic.file && <p className="fe-credit">{t('folder_edit.picture_none')}</p>}
      {graphic.source_url && <p className="fe-credit"><a href={graphic.source_url} target="_blank" rel="noreferrer">{t('folder_edit.open_source')}</a></p>}
    </div>
  )
}

export default GraphicField
