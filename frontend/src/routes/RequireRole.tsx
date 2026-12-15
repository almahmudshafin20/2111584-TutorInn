import { useEffect } from "react"
import type { ReactNode } from "react"
import { useAuth } from "../context/AuthContext"
import { AppLayout } from "../layouts/AppLayout"
import AccessDeniedPage from "../pages/AccessDeniedPage"
import type { Account } from "../types/auth"
import { loginUrlFor } from "./safeRedirect"

type Role = Account["role"]

/**
 * Route guard. The protected page is not mounted (so it makes no API calls and renders
 * no workspace layout) until the session check finishes and the account has an allowed role.
 * - while checking: a neutral "Checking your account…" status
 * - signed out: redirect to /login?next=<this page>
 * - wrong role: the Access denied page
 * The backend still enforces every permission; this guard only decides what the browser shows.
 */
export function RequireRole({ roles, area, allowed, children }: {
  roles: readonly Role[]
  area?: string
  allowed?: string
  children: ReactNode
}) {
  const { account, loading } = useAuth()
  const signedOut = !loading && !account
  const loginUrl = loginUrlFor(window.location)
  useEffect(() => { if (signedOut) window.location.replace(loginUrl) }, [signedOut, loginUrl])

  if (loading) {
    return <AppLayout><section className="page-intro compact" aria-busy="true"><p className="muted" role="status">Checking your account…</p></section></AppLayout>
  }
  if (!account) {
    return <AppLayout><section className="empty-state auth-required"><h1>Sign in required</h1><p role="status">Redirecting you to the sign-in page…</p><a className="button primary" href={loginUrl}>Sign in</a></section></AppLayout>
  }
  if (!roles.includes(account.role)) return <AccessDeniedPage area={area} allowed={allowed} />
  return <>{children}</>
}
