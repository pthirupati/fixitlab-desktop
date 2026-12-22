import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import DockerConsole from '../src/components/docker/DockerConsole'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'dock-entrypoint-not-executable'
const sid = q.get('sid') || 'harness-1'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <DockerConsole sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
