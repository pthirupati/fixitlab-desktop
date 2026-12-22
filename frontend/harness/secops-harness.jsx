import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import SecopsWorkbench from '../src/components/secops/SecopsWorkbench'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'sec-sqli-parameterise'
const sid = q.get('sid') || 'harness-secops'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <SecopsWorkbench sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
