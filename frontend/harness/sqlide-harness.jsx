import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import { MemoryRouter } from 'react-router-dom'
import '../src/styles/index.css'
import CodingIDE from '../src/components/ide/CodingIDE'

// Dev-only: mounts the real coding IDE against the real Django views (see scratchpad/dbl/seed_and_serve.py).
const q = new URLSearchParams(window.location.search)
const sid = q.get('sid')
const slug = q.get('scenario') || ''
createRoot(document.getElementById('root')).render(
  <MemoryRouter>
    <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
      <Toaster />
      <CodingIDE sessionId={sid} scenario={{ slug, title: slug }} onSolved={() => { window.__solved = true }} />
    </div>
  </MemoryRouter>,
)
