import { AppLayout as Layout } from "../layouts/AppLayout"
import HomeHeroIllustration from "../components/HomeHeroIllustration"
import { MagneticLink } from "../components/Motion"

const iconProps = { viewBox: "0 0 24 24", width: 22, height: 22, fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true, focusable: false }

const features = [
  { icon: <svg {...iconProps}><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>, title: "Find the right tutor", description: "Explore tutor profiles and narrow your search by subject, level and experience." },
  { icon: <svg {...iconProps}><circle cx="12" cy="12" r="8" /><circle cx="12" cy="12" r="3" /></svg>, title: "Make learning personal", description: "Share your learning goals and find teaching support that fits your needs." },
  { icon: <svg {...iconProps}><path d="M5 12.5 9.5 17 19 7.5" /></svg>, title: "Keep everything clear", description: "Manage tutoring requests, responses and profile information in one place." },
]

export default function HomePage() {
  return (
    <Layout>
      <section className="hero home-hero">
        <div className="hero-content">
          <p className="eyebrow">LEARN WITH CONFIDENCE</p>
          <h1>Find the right tutor.<br /><span>Move forward with <em className="serif-accent">confidence.</em></span></h1>
          <p className="hero-copy">A welcoming place for Students to discover tutors and for Tutors to share their experience, connect and support learning.</p>
          <div className="actions">
            <a className="button primary" href="/register?role=student">Find a tutor</a>
            <a className="button secondary" href="/register?role=tutor">Become a tutor</a>
          </div>
          <ul className="hero-points" aria-label="What you can do">
            <li>Browse tutors by subject and level</li>
            <li>Share a clear profile as a student or tutor</li>
            <li>Track every tutoring request in one place</li>
          </ul>
          <p className="hero-note">A clearer way to connect around learning.</p>
        </div>
        <div className="hero-visual home-hero-visual">
          <HomeHeroIllustration />
        </div>
      </section>
      <section className="section">
        <div className="section-heading"><p className="eyebrow">A BETTER WAY TO LEARN</p><h2>Everything you need to make the next connection</h2><p>Simple tools for finding support, sharing experience and keeping tutoring organized.</p></div>
        <div className="feature-grid">
          {features.map(feature => <article className="feature-card" key={feature.title}><span className="feature-icon">{feature.icon}</span><h3>{feature.title}</h3><p>{feature.description}</p></article>)}
        </div>
      </section>
      <section className="home-steps">
        <div><p className="eyebrow">HOW IT WORKS</p><h2>Start with what you need.</h2></div>
        <ol><li><span>01</span><div><strong>Create your account</strong><p>Choose whether you are joining as a Student or Tutor.</p></div></li><li><span>02</span><div><strong>Build your profile</strong><p>Share your subjects, goals, experience and availability.</p></div></li><li><span>03</span><div><strong>Connect and make progress</strong><p>Discover tutors, review requests and manage responses.</p></div></li></ol>
      </section>
      <section className="home-closing" aria-labelledby="home-closing-title">
        <div>
          <h2 id="home-closing-title">Ready when you are.</h2>
          <p>Create a free account in a few minutes and start with the next step that fits you.</p>
        </div>
        <div className="actions">
          <MagneticLink href="/register?role=student">Find a tutor</MagneticLink>
          <a className="button secondary" href="/register?role=tutor">Become a tutor</a>
        </div>
      </section>
    </Layout>
  )
}
