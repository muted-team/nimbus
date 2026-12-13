import type { BrowserProfile, ServerCheck } from "@/api/types"
import { BROWSER_LABEL } from "./labels"

const version = (value?: string | null) =>
  value && /^\d{1,6}(?:\.\d{1,6}){2}$/.test(value) ? value : "?"

const profile = (name: BrowserProfile) =>
  Object.hasOwn(BROWSER_LABEL, name) ? BROWSER_LABEL[name] : "?"

// В буфер идут только известные поля. Текст ответа и ошибки может содержать адрес или ключ.
export function serverReport(
  result: ServerCheck,
  client: string | null | undefined,
  active: BrowserProfile,
  selected: BrowserProfile
) {
  const lines = [`Nimbus ${version(client)}`, `Active: ${profile(active)}`]
  if (selected !== active) lines.push(`After restart: ${profile(selected)}`)
  if (result.ok) {
    lines.push(`Server: ${version(result.version)}`)
    if (Number.isSafeInteger(result.ms) && result.ms >= 0) lines.push(`Latency: ${result.ms} ms`)
    lines.push(`Supported: ${result.profiles ? result.profiles.map(profile).join(", ") || "none" : "?"}`)
  } else {
    const reason = result.error === "не отвечает" ? "unreachable"
      : result.error === "не наш сервер" ? "invalid response" : "failed"
    lines.push(`Connection check: ${reason}`)
  }
  return lines.join("\n")
}
