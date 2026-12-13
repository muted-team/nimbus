import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { afterEach, expect, it, vi } from "vitest"

import type { ServerCheck } from "@/api/types"
import { setLanguage } from "@/lib/i18n"
import { ServerPanel } from "./server-panel"
import { serverReport } from "./server-report"

const check = vi.hoisted(() => ({ data: { ok: true, ms: 12 } as ServerCheck }))

vi.mock("@/api/misc", () => ({
  useServerCheck: () => check,
  useChangelog: () => ({ data: { version: "1.0.6" } }),
}))

afterEach(() => setLanguage("ru"))

function render(data: ServerCheck) {
  check.data = data
  return renderToStaticMarkup(createElement(ServerPanel, {
    server: { url: "https://fixture.invalid", default: "https://fixture.invalid", custom: false },
    active: "firefox155",
    selected: "chrome152",
  }))
}

it("различает поддержку активного профиля и выбор после перезапуска", () => {
  const html = render({ ok: true, ms: 23, version: "1.1.6", profiles: ["firefox155"] })
  expect(html).toContain("v1.1.6")
  expect(html).toContain("Активный профиль Firefox 155 поддерживается")
  expect(html).toContain("не поддержит выбранный профиль Chrome 152")
  expect(html).toContain("Скопировать отчёт")
})

it("отличает отсутствие сведений у прежнего сервера от отсутствия поддержки", () => {
  const legacy = render({ ok: true, ms: 12 })
  expect(legacy).toContain("12 мс")
  expect(legacy).toContain("Сервер не сообщил")
  expect(legacy).not.toContain("Сервер не поддерживает")
  expect(render({ ok: true, ms: 1, profiles: [] })).toContain("Сервер не поддерживает")
})

it("предлагает повторную проверку при отказе на всех языках", () => {
  for (const [locale, text] of [["ru", "Проверить связь"], ["en", "Check connection"], ["uk", "Перевірити зв’язок"]] as const) {
    setLanguage(locale)
    expect(render({ ok: false, error: "не отвечает" })).toContain(text)
  }
})

it("в отчёт попадают только версии, известные профили и результат проверки", () => {
  const data = { ok: true, ms: 12, version: "1.1.6", profiles: ["firefox155"],
    url: "https://private.invalid", key: "secret", account: "user" } as const
  expect(serverReport({ ...data, profiles: [...data.profiles] }, "1.0.6", "firefox155", "chrome152"))
    .toBe("Nimbus 1.0.6\nActive: Firefox 155\nAfter restart: Chrome 152\nServer: 1.1.6\nLatency: 12 ms\nSupported: Firefox 155")
  expect(serverReport({ ok: false, error: "secret" }, "secret", "chrome152", "chrome152"))
    .not.toContain("secret")
  expect(serverReport({ ok: true, ms: 5, version: "secret" }, null, "chrome152", "chrome152"))
    .not.toContain("secret")
})
