// The only thing to edit if the repository moves.
window.FIXITLAB_SITE = {
  repo: 'pthirupati/fixitlab-desktop',   // GitHub owner/name that hosts the Releases
  assetPattern: {                          // matched against release asset names
    'mac-arm64': /mac-arm64\.dmg$/i,
    'mac-x64': /mac-x64\.dmg$/i,
    'win-x64': /win-x64\.exe$/i,
    'linux-x64': /linux-x64\.AppImage$/i,
  },
}
