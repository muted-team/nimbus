import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { createElement, type PropsWithChildren } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { expect, it, vi } from "vitest"

import { keys } from "@/api/query-client"
import { ChangesDialog } from "./changes-dialog"
import { CHANGES_LABEL } from "./labels"

// The portal has no DOM on the server; render the dialog's actual contents inline.
vi.mock("@/components/ui/dialog", async (importOriginal) => ({
  ...await importOriginal<typeof import("@/components/ui/dialog")>(),
  DialogContent: ({ children }: PropsWithChildren) => children,
}))

it("puts the release notes scroll area in the dialog's tab order", () => {
  const client = new QueryClient()
  client.setQueryData(keys.changelog, {
    version: "0.0.1",
    releases: [{ version: "0.0.1", date: "2000-01-01", changes: ["Synthetic release note"] }],
  })
  const html = renderToStaticMarkup(createElement(QueryClientProvider, { client },
    createElement(ChangesDialog, { open: true, onOpenChange: () => {} }),
  ))
  expect(html).toContain("Synthetic release note")
  const scrollArea = html.match(/<[^>]+\boverflow-y-auto\b[^>]*>/)?.[0]
  expect(scrollArea).toBeDefined()
  expect(scrollArea).toMatch(/\btabindex="0"/i)
  expect(scrollArea).toContain('role="region"')
  expect(scrollArea).toContain(`aria-label="${CHANGES_LABEL.title}"`)
})
