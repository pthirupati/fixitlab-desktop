import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import AzureConsole from '../src/components/azure/AzureConsole'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'az-nsg-priority-ssh'
const sid = q.get('sid') || 'harness-az'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <AzureConsole sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
