import { useEffect } from "react"
import { AppLayout } from "../layouts/AppLayout"

export default function NotFoundPage() {
  useEffect(() => {
    const previous = document.title
    document.title = "Page not found · TutorInn"
    // Ask search engines not to index unknown addresses.
    const robots = document.createElement("meta")
    robots.name = "robots"
    robots.content = "noindex"
    document.head.appendChild(robots)
    return () => { document.title = previous; robots.remove() }
  }, [])
  return (
    <AppLayout>
      <section className="empty-state" aria-labelledby="not-found-title">
        <p className="eyebrow">ERROR 404</p>
        <h1 id="not-found-title">Page not found</h1>
        <p>The address <code>{window.location.pathname}</code> does not exist on TutorInn. Check the link, or go back to a page you know.</p>
        <div className="actions">
          <a className="button primary" href="/">Back home</a>
          <a className="button secondary" href="/dashboard">Go to your workspace</a>
        </div>
      </section>
    </AppLayout>
  )
}
