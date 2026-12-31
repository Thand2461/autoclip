import type { EditCaption, EditScene, RenderedScene, SceneSound, SourceLine } from './api'

/** A stretch of a source clip that is kept, in seconds of that clip. */
export type Part = [number, number]
export interface Placed { scene: EditScene; parts: Part[]; start: number; length: number }

const MIN_SCENE = 0.3
const MIN_ITEM = 0.5

const clamp = (value: number, low: number, high: number) => Math.min(Math.max(value, low), Math.max(low, high))
const round = (value: number) => Math.round(value * 1000) / 1000
export const lengthOf = (parts: Part[]) => parts.reduce((sum, [a, b]) => sum + b - a, 0)

/** The kept stretches of a scene. The last render knows which silences it removed; ground it has not seen counts in full. */
export function partsOf(scene: EditScene, rendered: RenderedScene[]): Part[] {
  const same = rendered.filter(item => item.clip === scene.clip && item.parts.length > 0 && item.start < scene.end && item.end > scene.start)
  const known = same.find(item => item.id === scene.id) ?? same[0]
  if (!known) return [[scene.start, scene.end]]
  const from = scene.start > known.start ? scene.start : -Infinity
  const to = scene.end < known.end ? scene.end : Infinity
  const parts = known.parts.map(([a, b]): Part => [Math.max(a, from), Math.min(b, to)]).filter(([a, b]) => b - a > 0.01)
  if (scene.start < known.start) parts.unshift([scene.start, known.start])
  if (scene.end > known.end) parts.push([known.end, scene.end])
  return parts.length ? parts : [[scene.start, scene.end]]
}

/** Clip time to seconds after the start of the scene. */
export function toScene(parts: Part[], at: number): number {
  let done = 0
  for (const [a, b] of parts) {
    if (at < a) return done
    if (at <= b) return done + at - a
    done += b - a
  }
  return done
}

/** Seconds after the start of the scene to clip time. */
export function toSource(parts: Part[], at: number): number {
  let left = Math.max(0, at)
  for (const [a, b] of parts) {
    if (left <= b - a) return a + left
    left -= b - a
  }
  return parts[parts.length - 1][1]
}

export function place(scenes: EditScene[], rendered: RenderedScene[]): Placed[] {
  let start = 0
  return scenes.map(scene => {
    const parts = partsOf(scene, rendered)
    const item = { scene, parts, start, length: lengthOf(parts) }
    start += item.length
    return item
  })
}

export const totalOf = (placed: Placed[]) => (placed.length ? placed[placed.length - 1].start + placed[placed.length - 1].length : 0)
export const indexAt = (placed: Placed[], at: number) => {
  const index = placed.findIndex(item => at < item.start + item.length)
  return index < 0 ? placed.length - 1 : index
}

/** Where a moment of one arrangement is in another one, matched by clip and clip time. Null when that moment is gone. */
export function follow(from: Placed[], to: Placed[], at: number): number | null {
  if (!from.length) return null
  const item = from[indexAt(from, at)]
  const source = toSource(item.parts, at - item.start)
  const holds = (other: Placed) => other.scene.clip === item.scene.clip && source >= other.parts[0][0] - 0.02 && source <= other.parts[other.parts.length - 1][1] + 0.02
  const match = to.find(other => other.scene.id === item.scene.id && holds(other)) ?? to.find(holds)
  return match ? match.start + toScene(match.parts, source) : null
}

/** The arrangement of the last rendered video. */
export const asPlaced = (rendered: RenderedScene[]) =>
  place(rendered.map(({ id, clip, start, end }) => ({ id, clip, start, end, headline: '', captions: [] })), rendered)

/** Keep what a scene shows inside its new range. */
function fit(scene: EditScene, lines: SourceLine[]): EditScene {
  const { start, end } = scene
  const captions = scene.captions.filter(caption => caption.end > start + 0.05 && caption.start < end - 0.05)
  // Speech that a longer scene uncovers gets its captions too.
  const covered = (line: SourceLine) => scene.captions.some(caption => caption.start < line.end - 0.05 && caption.end > line.start + 0.05)
  const added: EditCaption[] = lines
    .filter(line => line.start >= start - 0.05 && line.end <= end + 0.15 && !covered(line))
    .map(line => ({ start: line.start, end: line.end, text: line.text, words: line.words?.map((word): [number, number] => [word.start, word.end]) ?? null }))
  const next: EditScene = { ...scene, captions: [...captions, ...added].sort((a, b) => a.start - b.start) }
  if (scene.picture) {
    const from = clamp(scene.picture.start, start, end)
    const to = clamp(scene.picture.end, start, end)
    next.picture = to - from >= MIN_ITEM ? { ...scene.picture, start: from, end: to } : null
  }
  if (scene.headline_start != null && scene.headline_end != null) {
    const from = clamp(scene.headline_start, start, end)
    const to = clamp(scene.headline_end, start, end)
    const kept = to - from >= MIN_ITEM
    next.headline_start = kept ? from : null
    next.headline_end = kept ? to : null
  }
  return next
}

export function trim(scene: EditScene, edge: 'start' | 'end', value: number, duration: number, lines: SourceLine[]): EditScene {
  const at = round(edge === 'start' ? clamp(value, 0, scene.end - MIN_SCENE) : clamp(value, scene.start + MIN_SCENE, duration))
  return at === scene[edge] ? scene : fit({ ...scene, [edge]: at }, lines)
}

export function move<T>(list: T[], from: number, to: number): T[] {
  const next = [...list]
  const [item] = next.splice(from, 1)
  next.splice(to, 0, item)
  return next
}

/** Move or resize something with a start and an end, inside its scene. */
export function slide(range: Part, scene: Part, kind: 'move' | 'start' | 'end', by: number): Part {
  const [a, b] = range
  if (kind === 'start') return [round(clamp(a + by, scene[0], b - MIN_ITEM)), b]
  if (kind === 'end') return [a, round(clamp(b + by, a + MIN_ITEM, scene[1]))]
  const start = clamp(a + by, scene[0], scene[1] - (b - a))
  return [round(start), round(start + b - a)]
}

function splitCaption(caption: EditCaption, at: number): [EditCaption | null, EditCaption | null] {
  if (caption.end <= at + 0.05) return [caption, null]
  if (caption.start >= at - 0.05) return [null, caption]
  const texts = caption.text.split(/\s+/).filter(Boolean)
  const timed = caption.words?.length === texts.length ? caption.words : null
  const share = (at - caption.start) / (caption.end - caption.start)
  const count = timed ? timed.filter(([a, b]) => (a + b) / 2 < at).length : Math.round(texts.length * share)
  const cuts = (left: boolean) => caption.cuts?.filter(cut => (cut.start < at) === left) ?? null
  const half = (left: boolean): EditCaption | null => {
    const text = (left ? texts.slice(0, count) : texts.slice(count)).join(' ')
    return text ? {
      start: left ? caption.start : at, end: left ? at : caption.end, text, full: cuts(left)?.length ? caption.full : null,
      words: timed ? (left ? timed.slice(0, count) : timed.slice(count)) : null, cuts: cuts(left),
    } : null
  }
  return [half(true), half(false)]
}

/** Cut the scene under `at` in two. Returns the same list when a half would be too short. */
export function split(placed: Placed[], at: number, id: string): EditScene[] {
  const scenes = placed.map(item => item.scene)
  if (!placed.length) return scenes
  const index = indexAt(placed, at)
  const { scene, parts, start } = placed[index]
  const cut = round(toSource(parts, at - start))
  if (cut - scene.start < MIN_SCENE || scene.end - cut < MIN_SCENE) return scenes
  const halves = scene.captions.map(caption => splitCaption(caption, cut))
  const middle = at - start
  const shown = scene.headline_start != null && scene.headline_end != null ? [scene.headline_start, scene.headline_end] as Part : null
  // The large text stays with the half that shows more of it.
  const textLeft = !shown || (shown[0] + shown[1]) / 2 < cut
  const picture = scene.picture
  const left = picture ? Math.min(picture.end, cut) - picture.start >= Math.max(MIN_ITEM, picture.end - Math.max(picture.start, cut)) : false
  const first = fit({
    ...scene, end: cut, captions: halves.flatMap(([a]) => a ?? []), headline: textLeft ? scene.headline : '', picture: left ? picture : null,
    sounds: scene.sounds?.filter(sound => sound.at < middle) ?? null,
  }, [])
  const second = fit({
    ...scene, id, start: cut, captions: halves.flatMap(([, b]) => b ?? []), headline: textLeft ? '' : scene.headline, picture: left ? null : picture,
    // Nothing changes in the picture here, so the new scene starts without an automatic effect.
    sounds: scene.sounds?.filter(sound => sound.at >= middle).map(sound => ({ ...sound, at: round(sound.at - middle) })) ?? [],
  }, [])
  return [...scenes.slice(0, index), first, second, ...scenes.slice(index + 1)]
}

/** The effects of a scene: the user's own, or those the last render placed. */
export const soundsOf = (scene: EditScene, rendered: RenderedScene[]): SceneSound[] =>
  scene.sounds ?? rendered.find(item => item.id === scene.id)?.sounds ?? []

/** Put an effect at a moment of the video. `from` names the one that moves; without it a new one is added. */
export function putSound(placed: Placed[], rendered: RenderedScene[], name: SceneSound['name'], at: number, from?: { scene: string; index: number }): EditScene[] {
  const target = placed[indexAt(placed, at)]
  return placed.map(({ scene }) => {
    const moves = from?.scene === scene.id
    if (!moves && scene !== target.scene) return scene
    const kept = soundsOf(scene, rendered).filter((_, index) => !(moves && index === from?.index))
    return { ...scene, sounds: scene === target.scene ? [...kept, { name, at: round(at - target.start) }].sort((a, b) => a.at - b.at) : kept }
  })
}
