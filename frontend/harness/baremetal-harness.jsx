import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import BaremetalSimulator from '../src/components/baremetal/BaremetalSimulator'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'bm-commission-bmc-credentials'
const sid = q.get('sid') || 'harness-bm'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <BaremetalSimulator sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
