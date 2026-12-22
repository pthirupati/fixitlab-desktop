import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import TerraformSimulator from '../src/components/terraform/TerraformSimulator'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'terraform-plan-unexpected-destroy'
const sid = q.get('sid') || 'harness-tf'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <TerraformSimulator sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
