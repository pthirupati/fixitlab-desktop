import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import MeshConsole from '../src/components/cfglab/MeshConsole'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'mesh-mtls-strict-breaks-plaintext'
const sid = q.get('sid') || 'harness-mesh'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <MeshConsole sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
