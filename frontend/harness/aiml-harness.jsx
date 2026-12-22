import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import LazySimPanel from '../src/components/lab/LazySimPanel'
import CodingIDE from '../src/components/ide/CodingIDE'

// Dev-only: mounts the real Coding IDE for an ai-ml / prompt-engineering scenario.yaml (sid == slug),
// inside the same wrapper LabRunner uses (flex column, LazySimPanel around the IDE).
const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'ml-class-imbalance'
const sid = q.get('sid') || slug
// Dev-server CSS order lets .vsc-right-panel (display:flex) beat Tailwind's `lg:hidden` for the mobile drawer; in the
// product build index.css @imports vscode-workbench.css before @tailwind utilities. Mirror the product ordering here.
const fix = document.createElement('style')
fix.textContent = '@media (min-width:1024px){.vsc-right-panel-drawer,.vsc-right-scrim{display:none!important}}'
document.head.appendChild(fix)
createRoot(document.getElementById('root')).render(
  <div className="fixed inset-0 flex flex-col bg-surface-950 z-20">
    <Toaster />
    <div className="shrink-0 px-4 py-2 bg-surface-900 border-b border-surface-700/50 text-sm font-semibold text-white">{slug}</div>
    <LazySimPanel Sim={CodingIDE} label="coding IDE" sessionId={sid} scenario={{ slug, title: slug }} />
  </div>,
)
