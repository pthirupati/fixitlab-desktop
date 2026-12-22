import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import CicdSimEntry from '../src/components/devops/CicdSimEntry'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'devops-ci-pipeline-bad-image-tag'
const sid = q.get('sid') || 'harness-cicd'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <CicdSimEntry sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
