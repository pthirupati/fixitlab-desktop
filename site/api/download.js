// GET /api/download?platform=win-x64[&v=1.0.0]
// Redirects to the installer on GitHub.
// The target is built from fixed parts, so this cannot be used to redirect anywhere else.
// Nothing about the visitor is read or stored.
const manifest = require('../manifest.json')

const RELEASES = 'https://github.com/pthirupati/fixitlab-desktop/releases/download'
const EXT = new Map([['mac-arm64', 'dmg'], ['mac-x64', 'dmg'], ['win-x64', 'exe'], ['linux-x64', 'AppImage']])
const VERSION = /^\d{1,3}\.\d{1,3}\.\d{1,3}$/

function target(platform, version) {
  const ext = EXT.get(platform)
  if (!ext || !VERSION.test(version)) return null
  return `${RELEASES}/v${version}/FixItLab-${version}-${platform}.${ext}`
}

module.exports = async function handler(req, res) {
  res.setHeader('Cache-Control', 'no-store')
  res.setHeader('X-Robots-Tag', 'noindex')
  if (req.method !== 'GET' && req.method !== 'HEAD') {
    res.statusCode = 405
    res.setHeader('Allow', 'GET, HEAD')
    return res.end()
  }
  const query = new URL(req.url, 'http://localhost').searchParams
  const platform = query.get('platform')
  // The 0.x releases were withdrawn: an old link to one gets the current installer.
  const asked = query.get('v')
  const url = target(platform, asked && !asked.startsWith('0.') ? asked : String(manifest.app.version))
  res.statusCode = 302
  res.setHeader('Location', url || '/download')
  res.end()
}
module.exports.target = target
