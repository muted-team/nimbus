import { afterEach, beforeEach, expect, it, vi } from "vitest"

vi.mock("@/api/accounts", () => ({
  PURGE_POLL_MS: 1,
  deleteAccount: vi.fn(),
  loadPurgeStatus: vi.fn(),
  loginAccount: vi.fn(),
  purgeAccount: vi.fn(),
  refreshAccounts: vi.fn(),
  refreshAccountsSoon: vi.fn(),
  applyProfileRows: vi.fn(),
}))
vi.mock("@/lib/notify", () => ({
  notify: { ok: vi.fn(), warn: vi.fn(), error: vi.fn() },
}))

import { applyProfileRows, loadPurgeStatus, loginAccount, purgeAccount } from "@/api/accounts"
import type { LoginResponse } from "@/api/types"
import { setLanguage } from "@/lib/i18n"
import { notify } from "@/lib/notify"
import { startRun, useAccountsRun } from "./accounts-run"
import { RUN_TOAST } from "./labels"

beforeEach(() => {
  vi.clearAllMocks()
  setLanguage("ru")
  useAccountsRun.setState({ run: null, stopping: false })
})

afterEach(async () => {
  setLanguage("ru")
  await vi.waitFor(() => expect(useAccountsRun.getState().run).toBeNull())
})

it("один аккаунт в исходном списке не входит параллельно самому себе", async () => {
  let finish!: (value: LoginResponse) => void
  const pending = new Promise<LoginResponse>((resolve) => { finish = resolve })
  vi.mocked(loginAccount).mockImplementation(() => pending)
  startRun("login", ["fixture-one", "fixture-one"], 4)
  try {
    expect(loginAccount).toHaveBeenCalledTimes(1)
    expect(useAccountsRun.getState().run?.total).toBe(1)
  } finally {
    // Один promise на все вызовы, чтобы завершить и старую реализацию.
    useAccountsRun.getState().requestStop()
    finish({ ok: true, username: "fixture-one" })
  }
})

it("повторы в добавляемой пачке не ставят аккаунт в очередь дважды", async () => {
  let finish!: (value: LoginResponse) => void
  const pending = new Promise<LoginResponse>((resolve) => { finish = resolve })
  vi.mocked(loginAccount).mockImplementation((username) =>
    username === "fixture-one" ? pending : Promise.resolve({ ok: true, username }))
  startRun("login", ["fixture-one"], 1)
  startRun("login", ["fixture-two", "fixture-two"], 1)
  try {
    expect(useAccountsRun.getState().run?.total).toBe(2)
  } finally {
    finish({ ok: true, username: "fixture-one" })
  }
  await vi.waitFor(() => expect(useAccountsRun.getState().run).toBeNull())
  expect(vi.mocked(loginAccount).mock.calls.map(([username]) => username)).toEqual([
    "fixture-one", "fixture-two",
  ])
})

it("исчезнувшая без результата чистка не считается успешной", async () => {
  vi.mocked(purgeAccount).mockResolvedValue({ ok: true })
  vi.mocked(loadPurgeStatus).mockResolvedValue({ current: [], results: {} })
  startRun("purge", ["fixture-one"])
  await vi.waitFor(() => expect(useAccountsRun.getState().run).toBeNull())
  expect(notify.ok).not.toHaveBeenCalled()
  expect(notify.error).toHaveBeenCalledWith(expect.any(String), undefined, {
    lines: [expect.stringContaining("результат очистки не получен")],
  })
})

it("UID conflict remains a confirmed login with a warning, not a failed-login retry prompt", async () => {
  vi.mocked(loginAccount).mockResolvedValue({ ok: true, username: "fixture-one", profile_saved: false,
    identity_conflict: true, stop_account: true,
    warning: "Вход подтверждён, но UID сессии не совпадает. Обработка остановлена." })
  startRun("login", ["fixture-one"])
  await vi.waitFor(() => expect(useAccountsRun.getState().run).toBeNull())
  expect(loginAccount).toHaveBeenCalledTimes(1)
  expect(notify.warn).toHaveBeenCalledWith(expect.stringContaining("вошли 1 из 1"), {
    lines: [expect.stringContaining("UID")],
  })
  expect(notify.error).not.toHaveBeenCalled()
  expect(notify.ok).not.toHaveBeenCalled()
  expect(applyProfileRows).toHaveBeenCalledWith({ "fixture-one": { identity_conflict: true } }, undefined)
})

it("disk-cache warning does not quarantine a confirmed login or repeat it", async () => {
  vi.mocked(loginAccount).mockResolvedValue({ ok: true, username: "fixture-one", profile_saved: false,
    warning: "Вход подтверждён, но профиль не сохранён локально. Повторный вход не нужен." })
  startRun("login", ["fixture-one"])
  await vi.waitFor(() => expect(useAccountsRun.getState().run).toBeNull())
  expect(loginAccount).toHaveBeenCalledTimes(1)
  expect(notify.warn).toHaveBeenCalled()
  expect(notify.error).not.toHaveBeenCalled()
  expect(applyProfileRows).not.toHaveBeenCalled()
})

it("single-account login failure shows a direct title and reason line", async () => {
  vi.mocked(loginAccount).mockResolvedValue({
    ok: false,
    username: "fixture-one",
    reason: "неверный пароль (код 1009)",
  })
  startRun("login", ["fixture-one"])
  await vi.waitFor(() => expect(useAccountsRun.getState().run).toBeNull())
  expect(notify.error).toHaveBeenCalledWith("Не удалось войти в fixture-one.", undefined, {
    lines: ["неверный пароль (код 1009)"],
  })
  expect(notify.warn).not.toHaveBeenCalled()
  expect(notify.ok).not.toHaveBeenCalled()
})

it("single-account banned login shows a warning with the ban reason", async () => {
  vi.mocked(loginAccount).mockResolvedValue({
    ok: false,
    banned: true,
    username: "fixture-one",
    reason: "аккаунт заблокирован TikTok",
  })
  startRun("login", ["fixture-one"])
  await vi.waitFor(() => expect(useAccountsRun.getState().run).toBeNull())
  expect(notify.warn).toHaveBeenCalledWith("Аккаунт fixture-one отключён.", {
    lines: ["аккаунт заблокирован TikTok"],
  })
  expect(notify.error).not.toHaveBeenCalled()
  expect(notify.ok).not.toHaveBeenCalled()
})

it("multi-account run with one banned account includes the ban reason", async () => {
  vi.mocked(loginAccount)
    .mockResolvedValueOnce({ ok: true, username: "fixture-one" })
    .mockResolvedValueOnce({
      ok: false,
      banned: true,
      username: "fixture-two",
      reason: "аккаунт заблокирован TikTok",
    })
  startRun("login", ["fixture-one", "fixture-two"], 1)
  await vi.waitFor(() => expect(useAccountsRun.getState().run).toBeNull())
  expect(notify.warn).toHaveBeenCalledWith("Готово: вошли 1 из 2.", {
    lines: ["Отключено: 1 (fixture-two — аккаунт заблокирован TikTok)."],
  })
})

it("RUN_TOAST.done localizes Done and Stopped in en and uk", () => {
  setLanguage("en")
  expect(RUN_TOAST.done("login", false, 0, 1)).toBe("Done: logged in 0 of 1.")
  expect(RUN_TOAST.done("login", true, 1, 3)).toBe("Stopped: logged in 1 of 3.")
  expect(RUN_TOAST.singleFailed("login", "fixture-one")).toBe("Could not log in to fixture-one.")
  expect(RUN_TOAST.singleBanned("fixture-one")).toBe("Account fixture-one was disabled.")

  setLanguage("uk")
  expect(RUN_TOAST.done("login", false, 0, 1)).toBe("Готово: увійшли 0 із 1.")
  expect(RUN_TOAST.done("login", true, 1, 3)).toBe("Зупинено: увійшли 1 із 3.")
  expect(RUN_TOAST.singleFailed("login", "fixture-one")).toBe("Не вдалося увійти в fixture-one.")
  expect(RUN_TOAST.singleBanned("fixture-one")).toBe("Акаунт fixture-one вимкнено.")
})
