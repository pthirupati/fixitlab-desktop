import ConfigLabConsole from './ConfigLabConsole'

/** Istio-style service-mesh configuration console (graded `mesh-*` labs). */
export default function MeshConsole(props) {
  return <ConfigLabConsole kind="mesh" {...props} />
}
