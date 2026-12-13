import { afterEach, expect, it, vi } from "vitest"

async function loadPrefs() {
  vi.resetModules()
  return (await import("./prefs")).usePrefs
}

afterEach(() => vi.unstubAllGlobals())

it("keeps navigation and sidebar changes in memory when storage is full, then saves normally", async () => {
  const key = "ttwa.prefs"
  const previous = { sidebarOpen: false, lastPath: "/logs" }
  const original = JSON.stringify({ state: previous, version: 0 })
  const saved = new Map([[key, original], ["ttwa.language", "uk"]])
  let full = true
  vi.stubGlobal("window", { localStorage: {
    getItem: (name: string) => saved.get(name) ?? null,
    setItem: (name: string, value: string) => {
      if (full) throw new DOMException("Storage quota exceeded", "QuotaExceededError")
      saved.set(name, value)
    },
    removeItem: (name: string) => saved.delete(name),
    clear: () => saved.clear(),
  } })

  const prefs = await loadPrefs()
  expect(prefs.getState()).toMatchObject(previous)
  expect(() => prefs.getState().setLastPath("/settings")).not.toThrow()
  expect(() => prefs.getState().setSidebarOpen(true)).not.toThrow()
  expect(prefs.getState()).toMatchObject({ sidebarOpen: true, lastPath: "/settings" })
  expect(saved.get(key)).toBe(original)
  expect((await loadPrefs()).getState()).toMatchObject(previous)

  full = false
  prefs.getState().setLastPath("/media")
  expect((await loadPrefs()).getState()).toMatchObject({ sidebarOpen: true, lastPath: "/media" })
  expect(saved.get("ttwa.language")).toBe("uk")
})

it("повреждённые настройки не заменяют методы навигации", async () => {
  vi.stubGlobal("window", { localStorage: {
    getItem: () => JSON.stringify({ state: {
      lastPath: "/media", sidebarOpen: "false", setLastPath: null,
    }, version: 0 }),
    setItem: vi.fn(),
  } })
  const prefs = await loadPrefs()
  expect(prefs.getState()).toMatchObject({ sidebarOpen: true, lastPath: "/media" })
  prefs.getState().setLastPath("/logs")
  expect(prefs.getState().lastPath).toBe("/logs")
})
