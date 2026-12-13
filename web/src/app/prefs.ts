import { create } from "zustand"
import { createJSONStorage, persist } from "zustand/middleware"

/* Удобства конкретного браузера: свёрнуто ли меню, последний открытый раздел.
   Настройки программы живут на сервере, а не здесь. */

interface PrefsState {
  sidebarOpen: boolean
  lastPath: string
  setSidebarOpen: (open: boolean) => void
  setLastPath: (path: string) => void
}

export const usePrefs = create<PrefsState>()(
  persist(
    (set) => ({
      sidebarOpen: true,
      lastPath: "/",
      setSidebarOpen: (sidebarOpen) => set({ sidebarOpen }),
      setLastPath: (lastPath) => set({ lastPath }),
    }),
    {
      name: "ttwa.prefs",
      merge: (saved, current) => {
        if (!saved || typeof saved !== "object") return current
        const { sidebarOpen, lastPath } = saved as Partial<PrefsState>
        return {
          ...current,
          sidebarOpen: typeof sidebarOpen === "boolean" ? sidebarOpen : current.sidebarOpen,
          lastPath: typeof lastPath === "string" ? lastPath : current.lastPath,
        }
      },
      storage: createJSONStorage(() => {
        const storage = window.localStorage
        return {
          getItem: (key) => storage.getItem(key),
          setItem: (key, value) => {
            try { storage.setItem(key, value) } catch { /* Оставляем выбор в памяти. */ }
          },
          removeItem: (key) => storage.removeItem(key),
        }
      }),
    }
  )
)
