import React, { useEffect, useRef, useState } from 'react'
import { Switch } from 'antd'
import { t } from '../../i18n'
import { Btn, Row, Segmented } from '../../ui'
import { folderEditApi, type EditOptions, type LearnedSample } from './api'

export const DEFAULT_OPTIONS: EditOptions = {
  target_seconds: 45, style: 'bold', captions: 'auto', headline: true, cut_silence: true, cut_stumbles: true, pictures: true, zoom: true, music: 'calm', music_volume: 0, sounds: true, graphics: true, facts: true,
}

/** The options that go with a template. */
export const withTemplate = (options: EditOptions, sample: LearnedSample | null): EditOptions => ({
  ...options, sample,
  ...(sample?.graphics ? { target_seconds: 0, headline: !!sample.headline } : {}),
  ...(!sample ? { target_seconds: options.target_seconds || DEFAULT_OPTIONS.target_seconds, headline: true } : {}),
})

const LENGTHS = [0, 30, 45, 60, 90, 180]

/** Plays a built-in track so it can be chosen by ear. */
const TryMusic: React.FC<{ name: string }> = ({ name }) => {
  const audio = useRef<HTMLAudioElement>(null)
  const [playing, setPlaying] = useState(false)
  useEffect(() => setPlaying(false), [name])
  const toggle = () => { if (playing) audio.current?.pause(); else void audio.current?.play().catch(() => undefined) }
  return (
    <>
      <audio ref={audio} src={folderEditApi.soundUrl(name)} preload="none" onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} onEnded={() => setPlaying(false)} />
      <Btn size="sm" variant="text" onClick={toggle}>{t(playing ? 'folder_edit.stop' : 'folder_edit.music_try')}</Btn>
    </>
  )
}

interface Props {
  value: EditOptions
  onChange: (value: EditOptions) => void
  showLength?: boolean
  /** Name of the own music file, when one was picked. */
  musicName?: string
  onMusicFile: (file: File) => void
}

const OptionRows: React.FC<Props> = ({ value, onChange, showLength = true, musicName, onMusicFile }) => {
  const set = (change: Partial<EditOptions>) => onChange({ ...value, ...change })
  const directed = !!value.sample?.graphics
  const switches = [...(directed ? ['graphics', ...(value.sample?.facts ? ['facts'] : [])] : []), 'sounds', 'headline', ...(directed && value.graphics !== false ? [] : ['pictures']), 'cut_stumbles', 'cut_silence', 'zoom'] as ('graphics' | 'facts' | 'sounds' | 'headline' | 'pictures' | 'cut_stumbles' | 'cut_silence' | 'zoom')[]
  return (
    <div className="ac-rows">
      {showLength && (
        <Row label={t('folder_edit.length')}>
          <Segmented size="sm" ariaLabel={t('folder_edit.length')} value={String(value.target_seconds)}
            onChange={v => set({ target_seconds: Number(v) })}
            options={LENGTHS.map(n => ({ value: String(n), label: n ? t('folder_edit.seconds', { n }) : t('folder_edit.length_all') }))} />
        </Row>
      )}
      {!value.sample?.captions && value.sample?.layout !== 'bar' && <Row label={t('folder_edit.style')}>
        <Segmented size="sm" ariaLabel={t('folder_edit.style')} value={value.style} onChange={style => set({ style })}
          options={(['bold', 'clean', 'box'] as const).map(v => ({ value: v, label: t(`folder_edit.style_${v}`) }))} />
      </Row>}
      <Row label={t('folder_edit.captions')} hint={t('folder_edit.captions_hint')}>
        <Segmented size="sm" ariaLabel={t('folder_edit.captions')} value={value.captions} onChange={captions => set({ captions })}
          options={(['auto', 'on', 'off'] as const).map(v => ({ value: v, label: t(`folder_edit.captions_${v}`) }))} />
      </Row>
      <Row label={t('folder_edit.music')}>
        <div className="fe-music">
          {value.music === 'own' && (
            <>
              {musicName && <span>{musicName}</span>}
              <label className="ac-btn ac-btn--sm">{t('folder_edit.pick_music')}
                <input type="file" accept="audio/*" onChange={event => {
                  const file = event.target.files?.[0]
                  event.target.value = ''
                  if (file) onMusicFile(file)
                }} /></label>
            </>
          )}
          {value.music !== 'own' && value.music !== 'off' && <TryMusic key={value.music} name={value.music} />}
          <Segmented size="sm" ariaLabel={t('folder_edit.music')} value={value.music} onChange={music => set({ music })}
            options={(['off', 'calm', 'bright', 'drive', 'own'] as const).map(v => ({ value: v, label: t(v === 'off' ? 'folder_edit.captions_off' : `folder_edit.music_${v}`) }))} />
        </div>
      </Row>
      {value.music !== 'off' && (
        <Row label={t('folder_edit.music_volume')}>
          <Segmented size="sm" ariaLabel={t('folder_edit.music_volume')} value={String(value.music_volume ?? 0)} onChange={volume => set({ music_volume: Number(volume) })}
            options={([['-6', 'low'], ['0', 'mid'], ['6', 'high']] as const).map(([v, name]) => ({ value: v, label: t(`folder_edit.volume_${name}`) }))} />
        </Row>
      )}
      {switches.map(key => (
        <Row key={key} label={t(`folder_edit.${key}`)} hint={key === 'pictures' || key === 'cut_stumbles' || key === 'facts' ? t(`folder_edit.${key}_hint`) : undefined}>
          <Switch checked={value[key] ?? true} onChange={checked => set({ [key]: checked })} aria-label={t(`folder_edit.${key}`)} />
        </Row>
      ))}
    </div>
  )
}

export default OptionRows
