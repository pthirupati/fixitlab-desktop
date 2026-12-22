import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import DellEmcSimulator from '../src/components/dellemc/DellEmcSimulator'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'powermax-masking-broken'
const sid = q.get('sid') || 'harness-1'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <DellEmcSimulator sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
