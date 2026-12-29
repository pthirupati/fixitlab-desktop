import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { accentRgb, contrast, techFor } from './techTheme'
import { TECH } from './techData'
import FlowExplorer from './FlowExplorer'
import TechHero from './TechHero'

// Every `topic` the tutorial seeders use.
const TOPICS = `GPU,Kubernetes,Bare Metal,Linux,PostgreSQL,Networking,Ansible,Bash,Git,Docker,Python,DevOps,Cybersecurity,Data Science,
Node.js,MySQL,SQLite,React,AI & Agents,Terraform,VMware,Windows,GitHub,GitLab,Prometheus,Database,Grafana,Simulation,HTML,JavaScript,
Java,Nmap,Wireshark,PeopleSoft,AWS,Azure,GCP,Security,Nginx,Redis,Monitoring,Helm,ELK,VyOS,AI Infrastructure,MAAS,AI Engineering,
Frontend,Backend,Podman,Jenkins,ArgoCD,Pulumi,Cisco,MongoDB,OpenShift,Loki,Tempo,Jaeger,CloudFormation,Packer,Bitbucket,pfSense,
MikroTik,TypeScript,Next.js,Django,FastAPI,CSS,Express.js,Containerd,DevSecOps,IAM,SOC,SIEM,Prompt Engineering,RHEL Linux,RHEL,AI`
  .split(',').map((t) => t.trim())

describe('tutorial design', () => {
  afterEach(cleanup)

  it('has its own entry for every catalogue technology', () => {
    expect(TOPICS.filter((t) => techFor(t).key === 'generic')).toEqual([])
    for (const tech of Object.values(TECH)) {
      expect(tech.layers).toHaveLength(4)
      expect(tech.steps.length).toBeGreaterThanOrEqual(4)
    }
  })

  it('keeps every accent readable on both themes', () => {
    for (let hue = 0; hue < 360; hue += 1) {
      for (const surface of [[10, 12, 24], [17, 18, 36]]) expect(contrast(accentRgb(hue, 'dark'), surface)).toBeGreaterThanOrEqual(4.5)
      for (const surface of [[255, 255, 255], [241, 245, 249]]) expect(contrast(accentRgb(hue, 'light'), surface)).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('steps through a flow with the buttons and the arrow keys', () => {
    render(<FlowExplorer topic="Docker" />)
    const first = screen.getByRole('button', { name: /Resolve the image/ })
    expect(first.getAttribute('aria-current')).toBe('step')
    fireEvent.keyDown(first, { key: 'ArrowRight' })
    expect(screen.getByRole('button', { name: /Stack the layers/ }).getAttribute('aria-current')).toBe('step')
    fireEvent.click(screen.getByRole('button', { name: /Next/ }))
    expect(screen.getByText('Step 3 of 5')).toBeTruthy()
  })

  it('describes the 3D stack to assistive technology', () => {
    render(<TechHero topic="Kubernetes" title="Pods" />)
    expect(screen.getByRole('img', { name: /Kubernetes stack, top to bottom: Workloads/ })).toBeTruthy()
    expect(screen.getByRole('heading', { level: 1, name: 'Pods' })).toBeTruthy()
  })
})
