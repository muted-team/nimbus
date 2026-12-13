import { useEffect, useState } from "react"
import { CircleCheckIcon, CircleXIcon, CopyIcon, RefreshCwIcon } from "lucide-react"

import { errorText } from "@/api/client"
import { saveSettings, useChangelog, useServerCheck } from "@/api/misc"
import type { BrowserProfile, ServerCheck, Settings } from "@/api/types"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { useAutosave } from "@/hooks/use-autosave"
import { t, useLanguage } from "@/lib/i18n"
import { copyWithToast } from "@/lib/native"

import { BROWSER_LABEL, SERVER_LABEL } from "./labels"
import { serverReport } from "./server-report"
import { SettingRow, SettingsGroup } from "./settings-row"

interface Props {
  server: Settings["server"]
  active: BrowserProfile
  selected: BrowserProfile
}

export function ServerPanel({ server, active, selected }: Props) {
  useLanguage()
  const [draft, setDraft] = useState<string | null>(null)
  const [failure, setFailure] = useState<{ value: string; error: string } | null>(null)
  const check = useServerCheck(server.url)
  const client = useChangelog()

  // Проверка привязана к сохранённому адресу. Поздний ответ не сбрасывает новую правку.
  const { saving, flush, markSaved } = useAutosave(
    draft,
    async (value) => {
      if (value === null) return
      const next = value.trim()
      if (next !== server.url && (next || server.custom)) {
        await saveSettings({ server: next })
      }
      setDraft((current) => current === value ? null : current)
      setFailure(null)
    },
    {
      delay: 800,
      enabled: draft !== null,
      onError: (error) => {
        if (draft !== null) {
          const message = error instanceof Error ? t(error.message) : error
          setFailure({ value: draft, error: errorText(message) })
        }
      },
    }
  )

  useEffect(() => {
    if (draft === null) markSaved(null)
  }, [draft, markSaved])

  const editing = draft !== null
  const busy = saving || check.isFetching
  const result = !editing && !busy && !check.isError ? check.data : undefined
  const error = editing
    ? failure?.value === draft ? failure.error : null
    : check.isError ? errorText(check.error) : result && !result.ok ? t(result.error) : null

  return (
    <SettingsGroup title={SERVER_LABEL.title}>
      <SettingRow label={SERVER_LABEL.address} htmlFor="settings-server">
        <Input
          id="settings-server"
          value={draft ?? server.url}
          placeholder={server.default}
          onChange={(e) => {
            setDraft(e.target.value)
            setFailure(null)
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") void flush()
          }}
          autoComplete="off"
          spellCheck={false}
        />
        <div role="status" className="flex min-h-5 w-full flex-col gap-1 text-xs">
          {busy && (!editing || saving) ? (
            <span className="flex items-center gap-2 text-muted-foreground">
              <Spinner className="size-3.5" /> {SERVER_LABEL.checking}
            </span>
          ) : error ? (
            <span className="flex items-center gap-2 text-destructive">
              <CircleXIcon className="size-3.5 shrink-0" />
              {editing ? error : `${SERVER_LABEL.fail}: ${error}`}
            </span>
          ) : result?.ok ? (
            <ServerStatus result={result} active={active} selected={selected} />
          ) : null}
        </div>
        <Button
          type="button" size="sm" variant="outline"
          disabled={busy || (editing && !error)}
          onClick={() => editing ? void flush() : void check.refetch()}
        >
          <RefreshCwIcon /> {editing && error ? t("Повторить") : t("Проверить связь")}
        </Button>
        {result && (
          <Button
            type="button" size="sm" variant="ghost"
            title={t("Без адреса, ключа и данных аккаунтов")}
            onClick={() => void copyWithToast(serverReport(result, client.data?.version, active, selected))}
          >
            <CopyIcon /> {t("Скопировать отчёт")}
          </Button>
        )}
      </SettingRow>
    </SettingsGroup>
  )
}

function ServerStatus({ result, active, selected }: Omit<Props, "server"> & {
  result: Extract<ServerCheck, { ok: true }>
}) {
  const { profiles, version, ms } = result
  return (
    <>
      <span className="flex items-center gap-2">
        <CircleCheckIcon className="size-3.5 shrink-0 text-success" />
        {SERVER_LABEL.ok}
        <span className="text-muted-foreground tabular">
          {version && `v${version} `}· {ms} {SERVER_LABEL.ms}
        </span>
      </span>
      {!profiles ? (
        <span className="text-muted-foreground">{t("Сервер не сообщил, какие профили поддерживает.")}</span>
      ) : (
        <>
          {profiles.includes(active) ? (
            <span>{t("Активный профиль {0} поддерживается", [BROWSER_LABEL[active]])}</span>
          ) : (
            <span className="text-destructive">{t("Сервер не поддерживает активный профиль {0}", [BROWSER_LABEL[active]])}</span>
          )}
          {selected !== active && !profiles.includes(selected) && (
            <span className="text-destructive">{t("После перезапуска сервер не поддержит выбранный профиль {0}", [BROWSER_LABEL[selected]])}</span>
          )}
          {profiles.length > 0 && !profiles.includes(selected) && (
            <span className="text-muted-foreground">
              {t("Поддерживаемые профили")}: {profiles.map((p) => BROWSER_LABEL[p]).join(", ")}
            </span>
          )}
        </>
      )}
    </>
  )
}
