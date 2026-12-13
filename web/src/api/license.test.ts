import { afterEach, expect, it, vi } from "vitest"

import { api } from "./client"
import { saveLicenseKey } from "./license"
import { saveSettings } from "./misc"
import { keys, queryClient } from "./query-client"

afterEach(() => {
  queryClient.clear()
  vi.restoreAllMocks()
})

it("не возвращает старый профиль и историю после смены ключа", async () => {
  const previous = { key: "…1234", name: "Old" }
  const next = { key: "…1234", name: "New" }
  let finish!: (value: typeof previous) => void
  const pending = new Promise<typeof previous>((resolve) => { finish = resolve })
  queryClient.setQueryData(keys.licenseHistory, { pages: [{ items: [1] }] })
  const read = queryClient.fetchQuery({ queryKey: keys.license, queryFn: () => pending }).catch(() => {})
  vi.spyOn(api, "put").mockResolvedValue(next)
  await saveLicenseKey("fixture-1234")
  finish(previous)
  await read
  expect(queryClient.getQueryData(keys.license)).toEqual(next)
  expect(queryClient.getQueryData(keys.licenseHistory)).toBeUndefined()
})

it("при отказе не теряет текущий профиль", async () => {
  queryClient.setQueryData(keys.license, { name: "Owner" })
  vi.spyOn(api, "put").mockRejectedValue(new Error("denied"))
  await expect(saveLicenseKey("fixture")).rejects.toThrow("denied")
  expect(queryClient.getQueryData(keys.license)).toEqual({ name: "Owner" })
})

it("очищает данные профиля только при изменении сервера", async () => {
  queryClient.setQueryData(keys.license, { name: "Owner" })
  queryClient.setQueryData(keys.licenseHistory, { pages: [] })
  vi.spyOn(api, "put").mockResolvedValue({})
  await saveSettings({ port: 8740 })
  expect(queryClient.getQueryData(keys.license)).toEqual({ name: "Owner" })
  await saveSettings({ server: "" })
  expect(queryClient.getQueryData(keys.license)).toBeUndefined()
  expect(queryClient.getQueryData(keys.licenseHistory)).toBeUndefined()
})
