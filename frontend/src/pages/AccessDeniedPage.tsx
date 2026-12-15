import { AppLayout } from "../layouts/AppLayout"

export default function AccessDeniedPage({ area = "This page", allowed = "Admin accounts" }: { area?: string; allowed?: string }) {
  return (
    <AppLayout>
      <section className="empty-state auth-required" aria-labelledby="access-denied-title">
        <p className="eyebrow">ERROR 403 · RESTRICTED AREA</p>
        <h1 id="access-denied-title">Access denied</h1>
        <p>{area} is available only to {allowed}. Your account does not have permission to open it.</p>
        <div className="actions">
          <a className="button primary" href="/dashboard">Back to your workspace</a>
          <a className="button secondary" href="/">Home</a>
        </div>
      </section>
    </AppLayout>
  )
}
