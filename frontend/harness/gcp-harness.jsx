import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import GcpConsole from '../src/components/gcp/GcpConsole'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'gcp-firewall-blocks-ssh'
const sid = q.get('sid') || 'harness-gcp'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <GcpConsole sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
