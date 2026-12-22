import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import OtelConsole from '../src/components/cfglab/OtelConsole'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'otel-collector-config-yaml-invalid'
const sid = q.get('sid') || 'harness-otel'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <OtelConsole sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
