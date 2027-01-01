import { t } from "@/lib/i18n"
import type { CampaignResult, CampaignStatus } from "@/api/types"
import { userMessage } from "@/api/client"
import { copyWithToast } from "@/lib/native"

import { REPORT_BLOCK, REPORT_WITH_REASON, reportLine, RESTORED_TEXT, TOAST, type ResultOutcome } from "./labels"

/* Отчёт кампании текстом в буфер: по блоку на исход, внутри — username. У
   «не пролито» и «забанено» рядом с именем — причина: по ней решают, что
   делать дальше (войти заново, сменить прокси, подождать капчу). */

/** Отчёт поднят с диска после перезапуска (modules/campaign.py отдаёт поле
    `restored`): это итог прошлого прохода, а не свежий. У стенда поле есть
    всегда (после T-138), у старого сервера может не быть — поэтому проверка
    строгая, только явное `true`. */
export const isRestoredReport = (st: CampaignStatus) => st.restored === true

// В API published означает хотя бы один пост. Делим только для отображения:
// повтор по-прежнему относится к аккаунтам без единой публикации.
export function reportGroups(st: CampaignStatus) {
  const results = new Map((st.results ?? []).map((r) => [r.account, r]))
  const published: string[] = []
  const partial: string[] = []
  for (const name of st.report.published ?? []) {
    const r = results.get(name)
    if (r && outcomeOf(r, st.posts_per_account) === "partial") partial.push(name)
    else published.push(name)
  }
  const groups = { published, partial, failed: st.report.failed ?? [], banned: st.report.banned ?? [], removed: st.report.removed ?? [] }
  const blocks = (Object.keys(groups) as (keyof typeof groups)[])
    .map((key) => ({ key, list: groups[key] }))
    .filter(({ list }) => list.length)
  return { blocks, results }
}

export function reportText(st: CampaignStatus): string | null {
  const { blocks, results } = reportGroups(st)
  if (!blocks.length) return null
  const body = blocks
    .map(({ key, list }) => {
      const title = key === "partial" ? t("Частично") : REPORT_BLOCK[key]
      const names = list.map((name) => {
        const r = results.get(name)
        if (key === "partial" && r) {
          const count = `${r.posts_done}${t(" из {0}", [st.posts_per_account])}`
          return `${reportLine(name)} — ${count}${r.reason ? ` — ${userMessage(r.reason)}` : ""}`
        }
        return reportLine(name, key !== "partial" && REPORT_WITH_REASON.includes(key) ? r?.reason : undefined)
      })
      return `${title} (${names.length}):\n${names.join("\n")}`
    })
    .join("\n\n")
  // пометка первой строкой: у свежего законченного прохода её нет, а у
  // поднятого с диска человек иначе не отличит прошлый итог от текущего
  return isRestoredReport(st) ? `${t(RESTORED_TEXT)}\n\n${body}` : body
}

export async function copyReport(st: CampaignStatus): Promise<void> {
  const text = reportText(st)
  if (!text) return
  await copyWithToast(text, TOAST.copied)
}

/** Исход аккаунта: забанен, ни одного поста, целиком или частично. */
export function outcomeOf(r: CampaignResult, ppa: number): ResultOutcome {
  if (r.banned) return "banned"
  if (!r.posts_done) return "failed"
  return r.posts_done >= ppa ? "full" : "partial"
}

/** Причины неудач по числу аккаунтов, частые первыми. */
export function groupReasons(results: CampaignResult[], ppa: number): [string, number][] {
  const byReason = new Map<string, number>()
  for (const r of results) {
    if (outcomeOf(r, ppa) === "full" || !r.reason) continue
    const reason = userMessage(r.reason)
    byReason.set(reason, (byReason.get(reason) ?? 0) + 1)
  }
  return [...byReason.entries()].sort((a, b) => b[1] - a[1])
}
