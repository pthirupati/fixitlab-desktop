import {
  Activity, BarChart3, Bot, Box, Cloud, Code2, Cpu, Database, GitBranch, Layers, Network, Server,
  Shield, ShipWheel, Terminal, Workflow,
} from 'lucide-react'
import { techFor } from './techTheme'

const ICONS = {
  activity: Activity, bot: Bot, box: Box, branch: GitBranch, chart: BarChart3, cloud: Cloud, code: Code2, cpu: Cpu,
  database: Database, layers: Layers, network: Network, server: Server, shield: Shield, terminal: Terminal,
  wheel: ShipWheel, workflow: Workflow,
}

export default function TechIcon({ topic, size = 20 }) {
  const Icon = ICONS[techFor(topic).icon] || Layers
  return <Icon size={size} aria-hidden="true" />
}
