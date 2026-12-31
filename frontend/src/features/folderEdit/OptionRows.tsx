import React from 'react'
import { Switch } from 'antd'
import { t } from '../../i18n'
import { Row, Segmented } from '../../ui'
import type { EditOptions } from './api'

export const DEFAULT_OPTIONS: EditOptions = {
  target_seconds: 45, style: 'bold', captions: 'auto', headline: true, cut_silence: true, cut_stumbles: true, pictures: true, zoom: true,
}

const LENGTHS = [30, 45, 60, 90]

const OptionRows: React.FC<{ value: EditOptions; onChange: (value: EditOptions) => void; showLength?: boolean }> = ({ value, onChange, showLength = true }) => {
  const set = (change: Partial<EditOptions>) => onChange({ ...value, ...change })
  return (
    <div className="ac-rows">
      {showLength && (
        <Row label={t('folder_edit.length')}>
          <Segmented size="sm" ariaLabel={t('folder_edit.length')} value={String(value.target_seconds)}
            onChange={v => set({ target_seconds: Number(v) })}
            options={LENGTHS.map(n => ({ value: String(n), label: t('folder_edit.seconds', { n }) }))} />
        </Row>
      )}
      <Row label={t('folder_edit.style')}>
        <Segmented size="sm" ariaLabel={t('folder_edit.style')} value={value.style} onChange={style => set({ style })}
          options={(['bold', 'clean', 'box'] as const).map(v => ({ value: v, label: t(`folder_edit.style_${v}`) }))} />
      </Row>
      <Row label={t('folder_edit.captions')} hint={t('folder_edit.captions_hint')}>
        <Segmented size="sm" ariaLabel={t('folder_edit.captions')} value={value.captions} onChange={captions => set({ captions })}
          options={(['auto', 'on', 'off'] as const).map(v => ({ value: v, label: t(`folder_edit.captions_${v}`) }))} />
      </Row>
      {(['headline', 'pictures', 'cut_stumbles', 'cut_silence', 'zoom'] as const).map(key => (
        <Row key={key} label={t(`folder_edit.${key}`)} hint={key === 'pictures' || key === 'cut_stumbles' ? t(`folder_edit.${key}_hint`) : undefined}>
          <Switch checked={value[key]} onChange={checked => set({ [key]: checked })} aria-label={t(`folder_edit.${key}`)} />
        </Row>
      ))}
    </div>
  )
}

export default OptionRows
