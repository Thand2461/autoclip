import React, { useEffect, useMemo, useRef, useState } from 'react'
import { t } from '../../i18n'
import { Btn } from '../../ui'
import { folderEditApi, type EditJob, type EditScene, type RenderedScene, type SceneSound } from './api'
import { asPlaced, follow, move, place, putSound, slide, soundsOf, split, toScene, totalOf, trim, type Part, type Placed } from './layout'

type Kind = 'scene' | 'headline' | 'picture' | 'graphic' | 'sound'
export interface Selected { kind: Kind; scene: string; index: number }
type Action = 'move' | 'start' | 'end'
interface Drag { selected: Selected; action: Action; from: number; by: number; scenes: EditScene[]; moved: boolean }

const SOUNDS: SceneSound['name'][] = ['whoosh', 'pop', 'hit']
const NO_RENDER: RenderedScene[] = []
const MOVE_AFTER = 4

const headlineRange = (scene: EditScene): Part =>
  scene.headline_start != null && scene.headline_end != null ? [scene.headline_start, scene.headline_end] : [scene.start, scene.end]
const clock = (at: number) => `${Math.floor(at / 60)}:${(at % 60).toFixed(1).padStart(4, '0')}`

/** The scenes after a drag of `by` seconds. */
function applyDrag(drag: Drag, rendered: RenderedScene[], clips: EditJob['clips']): EditScene[] {
  const { selected, action, by, scenes } = drag
  const index = scenes.findIndex(scene => scene.id === selected.scene)
  const scene = scenes[index]
  if (!scene || !by) return scenes
  const patch = (change: Partial<EditScene>) => scenes.map((item, i) => (i === index ? { ...item, ...change } : item))
  if (selected.kind === 'scene') {
    if (action === 'move') {
      const placed = place(scenes, rendered)
      const middle = placed[index].start + placed[index].length / 2 + by
      const others = placed.filter((_, i) => i !== index)
      return move(scenes, index, others.filter(item => item.start + item.length / 2 < middle).length)
    }
    const clip = clips.find(item => item.id === scene.clip)
    return scenes.map((item, i) => (i === index ? trim(item, action, item[action] + by, clip?.duration ?? item.end, clip?.lines ?? []) : item))
  }
  const bounds: Part = [scene.start, scene.end]
  if (selected.kind === 'picture' && scene.picture) {
    const [start, end] = slide([scene.picture.start, scene.picture.end], bounds, action, by)
    return patch({ picture: { ...scene.picture, start, end } })
  }
  if (selected.kind === 'graphic' && scene.graphic) {
    const [start, end] = slide([scene.graphic.start, scene.graphic.end], bounds, action, by)
    return patch({ graphic: { ...scene.graphic, start, end } })
  }
  if (selected.kind === 'headline') {
    const [headline_start, headline_end] = slide(headlineRange(scene), bounds, action, by)
    return patch({ headline_start, headline_end })
  }
  if (selected.kind === 'sound') {
    const placed = place(scenes, rendered)
    const sound = soundsOf(scene, rendered)[selected.index]
    const at = Math.min(totalOf(placed) - 0.05, Math.max(0, placed[index].start + sound.at + by))
    return putSound(placed, rendered, sound.name, at, { scene: scene.id, index: selected.index })
  }
  return scenes
}

interface Props {
  job: EditJob
  scenes: EditScene[]
  onChange: (scenes: EditScene[]) => void
  video: React.RefObject<HTMLVideoElement | null>
  disabled: boolean
  /** Which tracks the current options use. */
  shows: { headline: boolean; graphics: boolean; pictures: boolean; sounds: boolean; music: string }
  history: { undo?: () => void; redo?: () => void }
  changed: boolean
  onRender: () => void
  onOpen: (scene: string) => void
}

const Timeline: React.FC<Props> = ({ job, scenes, onChange, video, disabled, shows, history, changed, onRender, onOpen }) => {
  const rendered = job.timeline ?? NO_RENDER
  const [drag, setDrag] = useState<Drag | null>(null)
  const [selected, setSelected] = useState<Selected | null>(null)
  const [at, setAt] = useState(0)
  const [zoom, setZoom] = useState(1)
  const [width, setWidth] = useState(600)
  const scroller = useRef<HTMLDivElement>(null)

  const shown = useMemo(() => (drag ? applyDrag(drag, rendered, job.clips) : scenes), [drag, rendered, job.clips, scenes])
  const placed = useMemo(() => place(shown, rendered), [shown, rendered])
  const played = useMemo(() => asPlaced(rendered), [rendered])
  const total = totalOf(placed)
  // The scale stays put during a drag, so the block keeps up with the pointer.
  const settled = useMemo(() => totalOf(place(scenes, rendered)), [scenes, rendered])
  const scale = (width / Math.max(1, settled)) * zoom
  const step = [0.5, 1, 2, 5, 10, 15, 30, 60].find(seconds => seconds * scale >= 56) ?? 120

  useEffect(() => {
    const element = scroller.current
    if (!element) return
    const observer = new ResizeObserver(() => setWidth(Math.max(200, element.clientWidth - 2)))
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  // The playhead follows the player, which shows the last rendered video.
  useEffect(() => {
    const player = video.current
    if (!player || !played.length) return
    let frame = 0
    const show = () => { const next = follow(played, placed, player.currentTime); if (next !== null) setAt(next) }
    const run = () => { show(); if (!player.paused) frame = requestAnimationFrame(run) }
    const seeked = () => { if (!player.paused) show() }
    player.addEventListener('play', run)
    player.addEventListener('seeked', seeked)
    if (!player.paused) run()
    return () => { cancelAnimationFrame(frame); player.removeEventListener('play', run); player.removeEventListener('seeked', seeked) }
  }, [video, played, placed])

  const seek = (seconds: number) => {
    const next = Math.min(total, Math.max(0, seconds))
    setAt(next)
    const time = follow(placed, played, next)
    if (time !== null && video.current) video.current.currentTime = time
  }
  const scrub = (event: React.PointerEvent<HTMLElement>) => {
    if (event.type === 'pointerdown') event.currentTarget.setPointerCapture(event.pointerId)
    else if (!event.currentTarget.hasPointerCapture(event.pointerId)) return
    seek((event.clientX - event.currentTarget.getBoundingClientRect().left) / scale)
  }

  const remove = () => {
    if (!selected || disabled) return
    const { kind, scene: id, index } = selected
    if (kind === 'scene' && scenes.length === 1) return
    setSelected(null)
    onChange(kind === 'scene' ? scenes.filter(scene => scene.id !== id) : scenes.map(scene => {
      if (scene.id !== id) return scene
      if (kind === 'headline') return { ...scene, headline: '', headline_start: null, headline_end: null }
      if (kind === 'picture') return { ...scene, picture: null }
      if (kind === 'graphic') return { ...scene, graphic: null }
      return { ...scene, sounds: soundsOf(scene, rendered).filter((_, i) => i !== index) }
    }))
  }
  const newId = () => crypto.getRandomValues(new Uint32Array(1))[0].toString(16).padStart(8, '0')
  const canSplit = useMemo(() => split(placed, at, '').length > placed.length, [placed, at])
  const finish = (next: Drag) => {
    setDrag(null)
    if (!next.moved) return
    const result = applyDrag(next, rendered, job.clips)
    if (result === next.scenes) return
    if (next.selected.kind === 'sound') setSelected(null)  // its place in the list can change
    onChange(result)
  }

  /** Pointer and keyboard handling shared by everything that can be dragged. */
  const grab = (item: Selected, action: Action) => ({
    onPointerDown: (event: React.PointerEvent<HTMLElement>) => {
      if (disabled || event.button) return
      event.stopPropagation()
      event.currentTarget.setPointerCapture(event.pointerId)
      setSelected(item)
      setDrag({ selected: item, action, from: event.clientX, by: 0, scenes, moved: false })
    },
    onPointerMove: (event: React.PointerEvent<HTMLElement>) => {
      if (!drag || !event.currentTarget.hasPointerCapture(event.pointerId)) return
      event.stopPropagation()
      const pixels = event.clientX - drag.from
      if (drag.moved || Math.abs(pixels) >= MOVE_AFTER) setDrag({ ...drag, by: pixels / scale, moved: true })
    },
    onPointerUp: (event: React.PointerEvent<HTMLElement>) => {
      if (!drag) return
      event.stopPropagation()
      finish(drag)
    },
    onPointerCancel: () => setDrag(null),
  })
  const block = (item: Selected, label: string, left: number, size: number, className = '') => ({
    ...grab(item, 'move'),
    role: 'button',
    tabIndex: 0,
    'aria-label': label,
    'aria-pressed': selected?.kind === item.kind && selected.scene === item.scene && selected.index === item.index,
    title: label,
    className: `fe-tl-block ${className}`,
    style: { left: left * scale, width: Math.max(3, size * scale - 2) },
    onDoubleClick: () => onOpen(item.scene),
    onFocus: () => { if (!drag) setSelected(item) },
    onKeyDown: (event: React.KeyboardEvent) => {
      if (disabled) return
      if (event.key === 'Enter') onOpen(item.scene)
      const direction = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
      if (!direction) return
      event.preventDefault()
      const index = scenes.findIndex(scene => scene.id === item.scene)
      if (item.kind === 'scene') { if (scenes[index + direction]) onChange(move(scenes, index, index + direction)) }
      else onChange(applyDrag({ selected: item, action: 'move', from: 0, by: direction * 0.1, scenes, moved: true }, rendered, job.clips))
    },
  })
  const handles = (item: Selected) => !disabled && (
    <>
      <span className="fe-tl-handle" data-edge="start" {...grab(item, 'start')} />
      <span className="fe-tl-handle" data-edge="end" {...grab(item, 'end')} />
    </>
  )
  const span = ({ parts, start }: Placed, [a, b]: Part): Part => [start + toScene(parts, a), toScene(parts, b) - toScene(parts, a)]
  const trimming = drag?.moved && drag.selected.kind === 'scene' && drag.action !== 'move' ? placed.find(item => item.scene.id === drag.selected.scene) : undefined
  const lifted = drag?.moved && drag.selected.kind === 'scene' && drag.action === 'move' ? drag.selected.scene : undefined
  const tracks: [string, React.ReactNode, string?][] = [
    [t('folder_edit.track_scenes'), placed.map((item, index) => {
      const own: Selected = { kind: 'scene', scene: item.scene.id, index: 0 }
      return (
        <div key={item.scene.id} data-lifted={lifted === item.scene.id || undefined} {...block(own, t('folder_edit.scene', { n: index + 1 }), item.start, item.length, 'fe-tl-scene')}>
          <img src={folderEditApi.frameUrl(job.id, item.scene.clip, item.scene.start + 0.3)} alt="" draggable={false} />
          <span>{index + 1}</span>
          {handles(own)}
        </div>
      )
    }), 'scenes'],
    [t('folder_edit.captions'), placed.flatMap(item => item.scene.captions.map((caption, index) => {
      const [left, size] = span(item, [caption.start, caption.end])
      return size > 0.05 && caption.text ? (
        <button type="button" key={`${item.scene.id}-${index}`} className="fe-tl-block fe-tl-caption" title={caption.text} style={{ left: left * scale, width: Math.max(3, size * scale - 2) }}
          onClick={() => seek(left)} onDoubleClick={() => onOpen(item.scene.id)}>{caption.text}</button>
      ) : null
    }))],
    ...(shows.headline ? [[t('folder_edit.big_text'), placed.map(item => {
      if (!item.scene.headline) return null
      const own: Selected = { kind: 'headline', scene: item.scene.id, index: 0 }
      const [left, size] = span(item, headlineRange(item.scene))
      return <div key={item.scene.id} {...block(own, item.scene.headline, left, size)}>{item.scene.headline}{handles(own)}</div>
    })] as [string, React.ReactNode]] : []),
    ...(shows.graphics && placed.some(item => item.scene.graphic) ? [[t('folder_edit.graphic'), placed.map(item => {
      const { graphic } = item.scene
      if (!graphic) return null
      const own: Selected = { kind: 'graphic', scene: item.scene.id, index: 0 }
      const [left, size] = span(item, [graphic.start, graphic.end])
      const label = graphic.main || graphic.place || graphic.over || t(`folder_edit.graphic_${graphic.kind}`)
      return <div key={item.scene.id} {...block(own, label, left, size)}>{label}{handles(own)}</div>
    })] as [string, React.ReactNode]] : []),
    ...(shows.pictures ? [[t('folder_edit.picture'), placed.map(item => {
      const { picture } = item.scene
      if (!picture?.file) return null
      const own: Selected = { kind: 'picture', scene: item.scene.id, index: 0 }
      const [left, size] = span(item, [picture.start, picture.end])
      return (
        <div key={item.scene.id} {...block(own, picture.query || t('folder_edit.picture'), left, size, 'fe-tl-picture')}>
          <img src={folderEditApi.pictureUrl(job.id, picture.file)} alt="" draggable={false} />{picture.query}{handles(own)}
        </div>
      )
    })] as [string, React.ReactNode]] : []),
    ...(shows.sounds ? [[t('folder_edit.track_sounds'), placed.flatMap(item => soundsOf(item.scene, rendered).map((sound, index) => {
      const own: Selected = { kind: 'sound', scene: item.scene.id, index }
      const { style, ...rest } = block(own, t(`folder_edit.sound_${sound.name}`), Math.max(0, item.start + sound.at), 0, 'fe-tl-sound')
      return <div key={`${item.scene.id}-${index}`} {...rest} style={{ left: style.left }}>{t(`folder_edit.sound_${sound.name}`)}</div>
    }))] as [string, React.ReactNode]] : []),
    ...(shows.music ? [[t('folder_edit.music'), <div key="music" className="fe-tl-block fe-tl-music" style={{ left: 0, width: total * scale }}>{shows.music}</div>] as [string, React.ReactNode]] : []),
  ]

  return (
    <div className="fe-tl" onKeyDown={event => {
      if (event.key === 'Delete' || event.key === 'Backspace') { event.preventDefault(); remove() }
    }}>
      <div className="fe-tl-bar">
        <Btn size="sm" disabled={disabled || !history.undo} onClick={history.undo}>{t('folder_edit.undo')}</Btn>
        <Btn size="sm" disabled={disabled || !history.redo} onClick={history.redo}>{t('folder_edit.redo')}</Btn>
        <Btn size="sm" disabled={disabled || !canSplit} onClick={() => onChange(split(placed, at, newId()))}>{t('folder_edit.split')}</Btn>
        <Btn size="sm" disabled={disabled || !selected || (selected.kind === 'scene' && scenes.length === 1)} onClick={remove}>{t('删除')}</Btn>
        {shows.sounds && (
          <select className="ac-input" value="" disabled={disabled} aria-label={t('folder_edit.add_sound')}
            onChange={event => onChange(putSound(placed, rendered, event.target.value as SceneSound['name'], Math.min(at, total - 0.05)))}>
            <option value="" disabled>{t('folder_edit.add_sound')}</option>
            {SOUNDS.map(name => <option key={name} value={name}>{t(`folder_edit.sound_${name}`)}</option>)}
          </select>
        )}
        <span className="fe-tl-clock">{clock(at)} / {clock(total)}</span>
        <Btn size="sm" variant="text" aria-label={t('folder_edit.zoom_out')} title={t('folder_edit.zoom_out')} disabled={zoom <= 1} onClick={() => setZoom(value => Math.max(1, value / 1.6))}>−</Btn>
        <Btn size="sm" variant="text" aria-label={t('folder_edit.zoom_in')} title={t('folder_edit.zoom_in')} disabled={zoom >= 12} onClick={() => setZoom(value => value * 1.6)}>+</Btn>
        {changed && <Btn size="sm" variant="cta" disabled={disabled} onClick={onRender}>{t('folder_edit.render')}</Btn>}
      </div>
      <div className="fe-tl-body">
        <div className="fe-tl-names" aria-hidden>
          <span />{tracks.map(([name, , type]) => <span key={name} data-track={type}>{name}</span>)}
        </div>
        <div className="fe-tl-scroll" ref={scroller}>
          <div className="fe-tl-lanes" style={{ width: Math.max(width, total * scale) }}>
            <div className="fe-tl-ruler" onPointerDown={scrub} onPointerMove={scrub}>
              {Array.from({ length: Math.floor(total / step) + 1 }, (_, i) => <span key={i} style={{ left: i * step * scale }}>{step < 1 ? (i * step).toFixed(1) : i * step}</span>)}
            </div>
            {tracks.map(([name, content, type]) => <div key={name} className="fe-tl-track" data-track={type} role="group" aria-label={name}>{content}</div>)}
            <span className="fe-tl-head" style={{ left: at * scale }} />
            {trimming && drag && (
              <div className="fe-tl-frame" style={{ left: (trimming.start + (drag.action === 'end' ? trimming.length : 0)) * scale }}>
                <FrameAt job={job.id} clip={trimming.scene.clip} at={drag.action === 'end' ? trimming.scene.end - 0.1 : trimming.scene.start} />
              </div>
            )}
          </div>
        </div>
      </div>
      <p className="ac-hint">{t(changed ? 'folder_edit.changed' : 'folder_edit.timeline_hint')}</p>
    </div>
  )
}

/** The picture at a cut while it is dragged. Asks for a new one once the pointer rests for a moment. */
const FrameAt: React.FC<{ job: string; clip: string; at: number }> = ({ job, clip, at }) => {
  const [shown, setShown] = useState(at)
  useEffect(() => { const timer = setTimeout(() => setShown(at), 120); return () => clearTimeout(timer) }, [at])
  return <><img src={folderEditApi.frameUrl(job, clip, shown)} alt="" /><span>{clock(at)}</span></>
}

export default Timeline
