import { useEffect } from "react"
import type { ReactNode } from "react"
import HomePage from "./pages/HomePage"
import AboutPage from "./pages/AboutPage"
import ProfileManager from "./pages/ProfileManager"
import DetailPage from "./pages/DetailPage"
import AdminReviewPage from "./pages/AdminReviewPage"
import RequestDetailsPage from "./pages/RequestDetailsPage"
import { AppLayout as Layout } from "./layouts/AppLayout"
import LoginPage from "./pages/LoginPage"
import RegisterPage from "./pages/RegisterPage"
import DashboardPage from "./pages/DashboardPage"
import MyProfilePage from "./pages/MyProfilePage"
import GroupLearningPage from "./pages/GroupLearningPage"
import AdminReportsPage from "./pages/AdminReportsPage"
import AdminSubjectsPage from "./pages/AdminSubjectsPage"
import AdminDeletionRequestsPage from "./pages/AdminDeletionRequestsPage"
import FormerUserContentPage from "./pages/FormerUserContentPage"
import AdminFormerUserRequestsPage from "./pages/AdminFormerUserRequestsPage"
import ForgotPasswordPage from "./pages/ForgotPasswordPage"
import ResetPasswordPage from "./pages/ResetPasswordPage"
import VerifyEmailPage from "./pages/VerifyEmailPage"
import PasswordResetRequestsPage from "./pages/PasswordResetRequestsPage"
import FirstAdminTransferPage from "./pages/FirstAdminTransferPage"
import NotFoundPage from "./pages/NotFoundPage"
import { RequireRole } from "./routes/RequireRole"

function RouteRedirect({ to, title, description }: { to: string; title: string; description: string }) {
  useEffect(() => { window.location.replace(to) }, [to])
  return (
    <Layout>
      <section className="empty-state auth-required">
        <h1>{title}</h1>
        <p>{description}</p>
        <a className="button primary" href={to}>Continue</a>
      </section>
    </Layout>
  )
}

const ADMIN_ONLY = ["admin"] as const
const REVIEWERS = ["admin", "moderator"] as const
const LEARNERS = ["student", "tutor"] as const
const SIGNED_IN = ["student", "tutor", "admin", "moderator"] as const

function AdminOnly({ area, children }: { area: string; children: ReactNode }) {
  return <RequireRole roles={ADMIN_ONLY} area={area} allowed="Admin accounts">{children}</RequireRole>
}

export default function App() {
  const path = window.location.pathname.replace(/\/$/, "") || "/"
  if (path === "/") return <HomePage />
  if (path === "/about") return <AboutPage />
  if (path === "/login") return <LoginPage />
  if (path === "/forgot-password") return <ForgotPasswordPage />
  if (path === "/reset-password") return <ResetPasswordPage />
  if (path === "/verify-email") return <VerifyEmailPage />
  if (path === "/admin/password-resets") return <RequireRole roles={REVIEWERS} area="Password-reset review" allowed="Admin and Moderator accounts"><PasswordResetRequestsPage /></RequireRole>
  if (path === "/admin/first-admin-transfer") return <AdminOnly area="First Admin transfer"><FirstAdminTransferPage /></AdminOnly>
  if (path === "/register") return <RegisterPage />
  if (path === "/dashboard") return <RequireRole roles={SIGNED_IN}><DashboardPage /></RequireRole>
  if (path === "/profile") return <RequireRole roles={SIGNED_IN}><MyProfilePage /></RequireRole>
  if (path === "/groups") return <RequireRole roles={LEARNERS} area="Learning groups" allowed="Student and Tutor accounts"><GroupLearningPage /></RequireRole>
  if (path === "/posts") return <RouteRedirect to="/dashboard" title="Your workspace has moved" description="Tutoring requests and responses are now managed from your authenticated Student or Tutor dashboard." />
  if (path === "/students" || path.startsWith("/students/")) return <RouteRedirect to="/register?role=student" title="Create your Student account" description="Student profiles are now managed through secure, authenticated accounts rather than the old demo profile directory." />
  if (path === "/task-details") return window.location.search ? <RequestDetailsPage /> : <RouteRedirect to="/dashboard" title="Your responses are in your dashboard" description="Response history is now part of your authenticated Student or Tutor workspace." />
  if (path === "/admin/deletions") return <AdminOnly area="Account deletion review"><AdminDeletionRequestsPage /></AdminOnly>
  if (path === "/admin/former-user-content") return <AdminOnly area="Former-user content review"><AdminFormerUserRequestsPage /></AdminOnly>
  if (path === "/former-user-content") return <FormerUserContentPage />
  if (path === "/admin/reports") return <AdminOnly area="Community reports"><AdminReportsPage /></AdminOnly>
  if (path === "/admin/subjects") return <AdminOnly area="Subject management"><AdminSubjectsPage /></AdminOnly>
  if (path === "/admin") return <AdminOnly area="The Admin workspace"><AdminReviewPage /></AdminOnly>
  if (path === "/tutors") return <ProfileManager kind="tutor" readOnly />
  const tutor = path.match(/^\/tutors\/(\d+)$/)
  if (tutor) return <DetailPage kind="tutor" id={Number(tutor[1])} />
  return <NotFoundPage />
}
