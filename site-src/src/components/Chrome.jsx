import { useState } from 'react'
import { ArrowRight, Menu, X } from 'lucide-react'
import FxPageChrome from './FxPageChrome'
import { useFxPage } from '../hooks/useFxPage'
import { Link, SUPPORT_EMAIL } from '../lib'
import nav from '../nav.json'

// The static pages emit the same markup from tools/build_site_pages.py (links come from nav.json).
function Nav({ navRef }) {
  const [open, setOpen] = useState(false)
  const path = window.location.pathname.replace(/\.html$/, '')

  return (
    <div className="sticky top-0 z-[60]">
      <header ref={navRef} className="fx-marketing-nav">
        <div className="fx-marketing-nav-inner">
          <Link to="/" aria-label="FixItLab home" className="flex items-center gap-[11px] shrink-0 no-underline">
            <span className="w-[38px] h-[38px] rounded-[11px] flex items-center justify-center bg-gradient-to-br from-[var(--fx-ac)] to-[var(--fx-ac2)] shadow-[0_6px_20px_rgba(109,120,255,.45)]">
              <span aria-hidden="true" className="text-white font-extrabold leading-none" style={{ fontSize: 20 }}>F</span>
            </span>
            <span className="font-display font-extrabold text-xl tracking-tight text-white hidden sm:inline">FixItLab</span>
          </Link>
          <nav className="fx-marketing-nav-links max-sm:!hidden" aria-label="Main navigation">
            {nav.primary.map(([to, label]) => (
              <Link key={to} to={to} className={`fx-marketing-nav-link ${path === to ? 'fx-marketing-nav-link-active' : ''}`}>
                {label}
              </Link>
            ))}
          </nav>
          <button type="button" className="p-2 text-white/60 shrink-0 ml-auto" onClick={() => setOpen(!open)} aria-label="More links" aria-expanded={open}>
            {open ? <X size={20} /> : <Menu size={20} />}
          </button>
          <Link to="/download" data-magnetic className="fx-marketing-nav-cta shrink-0">
            Download <span className="hidden sm:inline">free</span> <ArrowRight size={15} />
          </Link>
        </div>
      </header>
      {open && (
        <nav aria-label="More links" className="border-t border-white/10 px-4 py-3 flex flex-col gap-2 bg-[#080a16]/95 max-h-[70vh] overflow-y-auto">
          {[...nav.primary, ...nav.secondary].map(([to, label], i) => (
            <Link key={to} to={to} onClick={() => setOpen(false)} className={`text-sm text-white/70 py-2 no-underline hover:text-white ${i < nav.primary.length ? 'sm:hidden' : ''}`}>
              {label}
            </Link>
          ))}
        </nav>
      )}
    </div>
  )
}

function Footer() {
  return (
    <footer className="fx-marketing-footer">
      <div className="fx-marketing-footer-grid">
        <div>
          <Link to="/" className="flex items-center gap-[11px] no-underline mb-[18px] w-fit">
            <span className="w-9 h-9 rounded-[10px] flex items-center justify-center bg-gradient-to-br from-[var(--fx-ac)] to-[var(--fx-ac2)]">
              <span aria-hidden="true" className="text-white font-extrabold leading-none" style={{ fontSize: 19 }}>F</span>
            </span>
            <span className="font-display font-extrabold text-[19px] text-white">FixItLab</span>
          </Link>
          <p className="text-sm leading-relaxed text-white/55 max-w-[280px] m-0">{nav.tagline}</p>
          <p className="text-sm text-white/55 mt-3 mb-0">
            Technical support:<br />
            <a href={`mailto:${SUPPORT_EMAIL}`} className="fx-marketing-footer-link break-all">{SUPPORT_EMAIL}</a>
          </p>
        </div>
        {nav.footer.map(([title, links]) => (
          <div key={title}>
            <p className="fx-marketing-footer-col-title">{title}</p>
            <div className="flex flex-col gap-[11px]">
              {links.map(([to, label]) => <Link key={to} to={to} className="fx-marketing-footer-link">{label}</Link>)}
            </div>
          </div>
        ))}
      </div>
      <div className="fx-marketing-footer-bottom">
        <p className="m-0">&copy; 2026 FixItLab. All rights reserved.</p>
        <div className="flex gap-[22px] flex-wrap">
          {nav.legal.map(([to, label]) => <Link key={to} to={to} className="fx-marketing-footer-link">{label}</Link>)}
        </div>
      </div>
    </footer>
  )
}

export default function Page({ children, rootRef, magnetic }) {
  const { progressRef, toTopRef, navRef, spotRef, initMagnetic } = useFxPage()
  return (
    <div id="top" ref={(el) => { if (rootRef) rootRef.current = el; if (el && magnetic !== false) initMagnetic(el) }} className="min-h-screen bg-[#080a16] fx-marketing-page">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-[70] focus:top-2 focus:left-2 focus:px-4 focus:py-2 focus:rounded-md focus:bg-accent-cyan focus:text-white">
        Skip to main content
      </a>
      <FxPageChrome progressRef={progressRef} toTopRef={toTopRef} spotRef={spotRef} showSpotlight />
      <Nav navRef={navRef} />
      <main id="main">{children}</main>
      <Footer />
    </div>
  )
}
