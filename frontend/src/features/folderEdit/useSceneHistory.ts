import { useCallback, useEffect, useState } from 'react'
import type { EditScene } from './api'

interface History { past: EditScene[][]; now: EditScene[]; future: EditScene[][]; at: number }
const LIMIT = 100
/** Changes that follow each other this quickly, such as typing, are undone together. */
const TOGETHER_MS = 700

/** The scenes being edited, with undo and redo (also Ctrl or Cmd with Z and Y). */
export function useSceneHistory() {
  const [history, setHistory] = useState<History>({ past: [], now: [], future: [], at: 0 })
  const reset = useCallback((now: EditScene[]) => setHistory({ past: [], now, future: [], at: 0 }), [])
  const setScenes = useCallback((now: EditScene[]) => {
    const at = Date.now()
    setHistory(value => {
      if (now === value.now) return value
      const same = at - value.at < TOGETHER_MS && value.past.length > 0 && now.length === value.now.length
      return { past: same ? value.past : [...value.past, value.now].slice(-LIMIT), now, future: [], at }
    })
  }, [])
  const undo = useCallback(() => setHistory(({ past, now, future, ...rest }) => (past.length
    ? { past: past.slice(0, -1), now: past[past.length - 1], future: [now, ...future], at: 0 } : { past, now, future, ...rest })), [])
  const redo = useCallback(() => setHistory(({ past, now, future, ...rest }) => (future.length
    ? { past: [...past, now], now: future[0], future: future.slice(1), at: 0 } : { past, now, future, ...rest })), [])

  useEffect(() => {
    const press = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey || (event.target as HTMLElement).closest?.('input, textarea, select')) return
      const key = event.key.toLowerCase()
      if (key !== 'z' && key !== 'y') return
      event.preventDefault()
      if (key === 'y' || event.shiftKey) redo()
      else undo()
    }
    window.addEventListener('keydown', press)
    return () => window.removeEventListener('keydown', press)
  }, [undo, redo])

  return { scenes: history.now, setScenes, reset, undo: history.past.length ? undo : undefined, redo: history.future.length ? redo : undefined }
}
