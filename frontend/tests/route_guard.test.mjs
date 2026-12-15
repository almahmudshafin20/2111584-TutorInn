import assert from "node:assert/strict"
import { after, before, test } from "node:test"
import React from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { readFile } from "node:fs/promises"
import { resolve } from "node:path"
import { loadWithRspack } from "./rspack-test-utils.mjs"

let cleanup
let RequireRole
let NotFoundPage
let safeNextPath

before(async () => {
  const loaded = await loadWithRspack({
    source: `
      import { RequireRole } from ${JSON.stringify(resolve(process.cwd(), "src/routes/RequireRole.tsx"))};
      import NotFoundPage from ${JSON.stringify(resolve(process.cwd(), "src/pages/NotFoundPage.tsx"))};
      import { safeNextPath } from ${JSON.stringify(resolve(process.cwd(), "src/routes/safeRedirect.ts"))};
      export { RequireRole, NotFoundPage, safeNextPath };
    `,
    aliases: {
      "../context/AuthContext": 'export function useAuth() { return globalThis.__TUTORINN_TEST_AUTH__ ?? { account: null, loading: false } }',
      "../layouts/AppLayout": 'import React from "react"; export function AppLayout({ children }) { return React.createElement("main", { "data-layout": "public" }, children) }',
    },
  })
  cleanup = loaded.cleanup
  ;({ RequireRole, NotFoundPage, safeNextPath } = loaded.exports)
  globalThis.window = { location: { pathname: "/admin/reports", search: "?status=pending" } }
})

after(async () => {
  delete globalThis.__TUTORINN_TEST_AUTH__
  delete globalThis.window
  await cleanup?.()
})

function renderGuard(auth, roles = ["admin"]) {
  globalThis.__TUTORINN_TEST_AUTH__ = auth
  const child = React.createElement("section", null, "ADMIN WORKSPACE CONTENT")
  return renderToStaticMarkup(React.createElement(RequireRole, { roles, area: "Community reports" }, child))
}

test("guard shows only a neutral status while the session is checked", () => {
  const markup = renderGuard({ account: null, loading: true })
  assert.match(markup, /Checking your account/)
  assert.doesNotMatch(markup, /ADMIN WORKSPACE CONTENT/)
})

test("signed-out visitors are sent to sign in with a return path", () => {
  const markup = renderGuard({ account: null, loading: false })
  assert.match(markup, /Sign in required/)
  assert.match(markup, /href="\/login\?next=%2Fadmin%2Freports%3Fstatus%3Dpending"/)
  assert.doesNotMatch(markup, /ADMIN WORKSPACE CONTENT/)
})

test("ordinary users get Access denied and no admin content", () => {
  for (const role of ["student", "tutor", "moderator"]) {
    const markup = renderGuard({ account: { id: 3, email: "user@example.test", role }, loading: false })
    assert.match(markup, /Access denied/)
    assert.match(markup, /Community reports is available only to/)
    assert.doesNotMatch(markup, /ADMIN WORKSPACE CONTENT/)
  }
})

test("an allowed role renders the protected page", () => {
  const markup = renderGuard({ account: { id: 1, email: "admin@example.test", role: "admin" }, loading: false })
  assert.match(markup, /ADMIN WORKSPACE CONTENT/)
  assert.doesNotMatch(markup, /Access denied/)
})

test("Not Found page explains the 404 and links back", () => {
  globalThis.window = { location: { pathname: "/no-such-page", search: "" } }
  const markup = renderToStaticMarkup(React.createElement(NotFoundPage))
  assert.match(markup, /ERROR 404/)
  assert.match(markup, /Page not found/)
  assert.match(markup, /\/no-such-page/)
  assert.match(markup, /href="\/"/)
  globalThis.window = { location: { pathname: "/admin/reports", search: "?status=pending" } }
})

test("post-login redirect accepts only same-site paths", () => {
  assert.equal(safeNextPath("/admin/reports?status=pending"), "/admin/reports?status=pending")
  assert.equal(safeNextPath(null), "/dashboard")
  assert.equal(safeNextPath("https://evil.example"), "/dashboard")
  assert.equal(safeNextPath("//evil.example"), "/dashboard")
  assert.equal(safeNextPath("/\\evil.example"), "/dashboard")
  assert.equal(safeNextPath("javascript:alert(1)"), "/dashboard")
})

test("every Admin route is wrapped in the guard and unknown paths use the Not Found page", async () => {
  const app = await readFile(new URL("../src/App.tsx", import.meta.url), "utf8")
  const adminRoutes = [...app.matchAll(/if \(path === "(\/admin[^"]*)"\) return (.+)$/gm)]
  assert.ok(adminRoutes.length >= 7)
  for (const [, path, element] of adminRoutes) {
    assert.match(element, /^<(AdminOnly|RequireRole) /, `${path} is not guarded`)
  }
  assert.match(app, /return <NotFoundPage \/>\s*\}\s*$/)
})

test("vercel.json rewrites exactly the app's known paths so other paths return HTTP 404", async () => {
  const app = await readFile(new URL("../src/App.tsx", import.meta.url), "utf8")
  const vercel = JSON.parse(await readFile(new URL("../../vercel.json", import.meta.url), "utf8"))
  const sources = vercel.services.frontend.rewrites.map(rule => rule.source)
  assert.ok(!sources.includes("/(.*)"), "catch-all rewrite would hide unknown paths")
  const toRegex = source => new RegExp("^" + source
    .replace(/:[a-z]+\*/g, ".*")
    .replace(/:[a-z]+\(([^)]+)\)/g, "($1)") + "$")
  const patterns = sources.map(toRegex)
  const known = [...app.matchAll(/path === "([^"]+)"/g)].map(match => match[1]).filter(path => path !== "/")
  known.push("/tutors/12", "/students/4", "/admin/")
  for (const path of known) assert.ok(patterns.some(pattern => pattern.test(path)), `${path} is not rewritten`)
  for (const path of ["/no-such-page", "/admin/unknown", "/tutors/abc", "/dashboard/extra"]) {
    assert.ok(!patterns.some(pattern => pattern.test(path)), `${path} should not be rewritten`)
  }
  const rspackConfig = await readFile(new URL("../rspack.config.mjs", import.meta.url), "utf8")
  assert.match(rspackConfig, /filename: "404\.html"/)
})
