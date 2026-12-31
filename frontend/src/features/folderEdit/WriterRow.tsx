import React, { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { t } from '../../i18n'
import { Btn, Row } from '../../ui'
import { providerIcon } from '../settings/providerIcons'
import { folderEditApi, showError, type WriterId, type Writers } from './api'

/** Name, icon and settings card of each AI. Antigravity has no card: Google's own tool holds its sign-in. */
const AIS: Record<WriterId, { name: string; provider?: string }> = {
  chatgpt: { name: 'ChatGPT', provider: 'chatgpt_subscription' },
  claude: { name: 'Claude', provider: 'anthropic' },
  gemini: { name: 'Gemini', provider: 'gemini' },
  antigravity: { name: 'Antigravity' },
}
const INSTALL = /win/i.test(navigator.platform)
  ? 'irm https://antigravity.google/cli/install.ps1 | iex'
  : 'curl -fsSL https://antigravity.google/cli/install.sh | bash'

/** Pick the AI that writes the script. One that is not set up yet opens the place to connect it. */
const WriterRow: React.FC<{ disabled?: boolean; onChange?: (name: string | null) => void }> = ({ disabled, onChange }) => {
  const navigate = useNavigate()
  const [data, setData] = useState<Writers | null>(null)
  const [busy, setBusy] = useState(false)
  const [help, setHelp] = useState(false)
  const load = useCallback(() => folderEditApi.writers().then(setData), [])
  useEffect(() => { load().catch(() => undefined) }, [load])

  const run = async (work: () => Promise<void>) => {
    setBusy(true)
    try { await work() } catch (error) { showError(error) } finally { setBusy(false) }
  }
  const choose = (writer: Writers['writers'][number]) => {
    const { provider } = AIS[writer.id]
    setHelp(writer.id === 'antigravity' && writer.state !== 'ready')
    if (writer.state !== 'ready') {
      if (provider) navigate(`/settings?section=ai&provider=${provider}`)
      return
    }
    if (writer.id !== data?.active) void run(async () => {
      const next = await folderEditApi.chooseWriter(writer.id)
      setData(next)
      onChange?.(next.name)
    })
  }

  if (!data) return null
  const antigravity = data.writers.find(writer => writer.id === 'antigravity')?.state
  return (
    <>
      <Row label={t('folder_edit.writer')} hint={t('folder_edit.writer_hint')}>
        {!data.active && data.name ? <span className="ac-hint">{t('folder_edit.written_by', { model: data.name })}</span> : null}
      </Row>
      <div className="fe-samples fe-writers" role="radiogroup" aria-label={t('folder_edit.writer')}>
        {data.writers.map(writer => {
          const icon = providerIcon(AIS[writer.id].provider)
          return (
            <button type="button" role="radio" key={writer.id} data-writer={writer.id} aria-checked={data.active === writer.id}
              disabled={disabled || busy} onClick={() => choose(writer)}>
              <span className={`ac-provider-mark${icon ? ` has-icon is-${icon.tone}` : ''}`} aria-hidden>
                {icon ? <img src={icon.src} alt="" /> : AIS[writer.id].name[0]}
              </span>
              <span><b>{AIS[writer.id].name}</b>
                <small>{t(writer.state === 'ready' ? 'settings.providers.connected' : '未连接')}</small></span>
            </button>
          )
        })}
      </div>
      {help && antigravity !== 'ready' && (
        <div className="ac-note">
          <p>{t(antigravity === 'signed_out' ? 'folder_edit.error.antigravity_signed_out' : 'folder_edit.antigravity_install')}</p>
          {antigravity === 'missing' && <code className="fe-command">{INSTALL}</code>}
          <Btn size="sm" disabled={busy} onClick={() => void run(load)}>{t('重新检测')}</Btn>
        </div>
      )}
    </>
  )
}

export default WriterRow
