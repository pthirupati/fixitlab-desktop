import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import NmapSimulator from '../src/components/nmap/NmapSimulator'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'nmap-enumerate-open-ports'
const sid = q.get('sid') || 'harness-nmap'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <NmapSimulator sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
