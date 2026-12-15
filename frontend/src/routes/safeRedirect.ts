// Only same-site paths are accepted as a post-login destination, so a crafted
// ?next= link cannot send a user to another website after they sign in.
export function safeNextPath(raw: string | null | undefined, fallback = "/dashboard"): string {
  if (!raw) return fallback
  if (!raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/\\")) return fallback
  if (/[\u0000-\u001f]/.test(raw)) return fallback
  return raw
}

export function loginUrlFor(location: { pathname: string; search: string }): string {
  return "/login?next=" + encodeURIComponent(location.pathname + location.search)
}
