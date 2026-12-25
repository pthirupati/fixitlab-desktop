// OS detection + live GitHub release data. No third-party scripts, no tracking.
(function () {
  'use strict'
  var cfg = window.FIXITLAB_SITE, REPO = 'https://github.com/' + cfg.repo
  var $ = function (id) { return document.getElementById(id) }
  var set = function (id, t) { var e = $(id); if (e) e.textContent = t }
  var LABEL = { 'mac-arm64': 'macOS (Apple Silicon)', 'mac-x64': 'macOS (Intel)', 'win-x64': 'Windows', 'linux-x64': 'Linux (x86_64)' }
  var SHORT = { 'mac-arm64': 'macOS', 'mac-x64': 'macOS', 'win-x64': 'Windows', 'linux-x64': 'Linux' }

  function detect() {
    var ua = navigator.userAgent || '', p = (navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || ''
    if (/win/i.test(p) || /Windows/i.test(ua)) return 'win-x64'
    if (/mac/i.test(p) || /Macintosh/i.test(ua)) return 'mac-arm64'
    if (/linux/i.test(p + ua) && !/android/i.test(ua)) return 'linux-x64'
    return 'other'
  }
  function refine(p) {
    if (p === 'mac-arm64' && navigator.userAgentData && navigator.userAgentData.getHighEntropyValues)
      return navigator.userAgentData.getHighEntropyValues(['architecture']).then(function (v) { state.archKnown = true; return v.architecture === 'x86' ? 'mac-x64' : 'mac-arm64' }, function () { return p })
    return Promise.resolve(p) // Safari/Firefox cannot tell Intel from Apple Silicon: the user picks below
  }
  function mb(n) { return n ? (n / 1048576).toFixed(0) + ' MB' : '' }
  // Installers are fetched through /api/download, which only redirects to GitHub.
  var INSTALLER = /^FixItLab-(\d+\.\d+\.\d+)-(mac-arm64\.dmg|mac-x64\.dmg|win-x64\.exe|linux-x64\.AppImage)$/
  function href(platform, asset) {
    var m = asset && INSTALLER.exec(asset.name)
    if (m) return '/api/download?platform=' + m[2].split('.')[0] + '&v=' + m[1]
    return asset ? asset.browser_download_url : '/api/download?platform=' + platform
  }
  function pick(rel) {
    var by = {}
    ;(rel.assets || []).forEach(function (a) { Object.keys(cfg.assetPattern).forEach(function (k) { if (cfg.assetPattern[k].test(a.name)) by[k] = a }) })
    return by
  }

  var state = { archKnown: false, platform: 'other', chip: 'mac-arm64', by: {}, version: '' }

  function paint() {
    var by = state.by, v = state.version ? 'v' + state.version : ''
    var mac = by[state.chip], win = by['win-x64']
    if ($('dl-mac')) { $('dl-mac').href = href(state.chip, mac); set('mac-ver', 'Version: ' + (v || 'first release coming soon')); set('mac-size', 'Installer: .dmg' + (mac ? ' · ' + mb(mac.size) : '')) }
    if ($('dl-win')) { $('dl-win').href = href('win-x64', win); set('win-ver', 'Version: ' + (v || 'first release coming soon')); set('win-size', 'Installer: .exe' + (win ? ' · ' + mb(win.size) : '')) }
    var lin = by['linux-x64']
    if ($('dl-linux')) { $('dl-linux').href = href('linux-x64', lin); set('linux-ver', 'Version: ' + (v || 'first release coming soon')); set('linux-size', 'Installer: .AppImage' + (lin ? ' · ' + mb(lin.size) : '')) }
    var p = state.platform, prim = $('dl-primary') || {}, other = $('dl-other') || {}, sub = $('dl-sub') || {}
    var hit = p === 'other' ? null : by[p]
    var cardId = p === 'win-x64' ? 'card-win' : p === 'linux-x64' ? 'card-linux' : p === 'other' ? '' : 'card-mac'
    if ($(cardId)) $(cardId).classList.add('me')
    if (p === 'other') {
      prim.textContent = 'Download for Mac'; prim.href = href('mac-arm64', by['mac-arm64'])
      other.textContent = 'Download for Windows'; other.href = href('win-x64', win)
      sub.textContent = 'FixItLab runs on macOS, Windows and Linux. Open this page on one of them to install.'
    } else {
      var askChip = p.indexOf('mac') === 0 && !state.archKnown
      prim.textContent = 'Download for ' + SHORT[p]; prim.href = askChip ? '#get' : href(p, hit)
      var op = p === 'win-x64' ? 'mac-arm64' : 'win-x64'
      other.textContent = p === 'win-x64' ? 'Download for Mac' : 'Download for Windows'; other.href = href(op, by[op])
      if (p === 'linux-x64') { other.textContent = 'Download for Windows' }
      sub.textContent = askChip ? 'Choose Apple Silicon or Intel below · free' : (v ? v + ' · ' : '') + LABEL[p] + (hit ? ' · ' + mb(hit.size) : '') + ' · free'
    }
  }

  document.querySelectorAll('.seg button').forEach(function (b) {
    b.addEventListener('click', function () {
      state.chip = b.dataset.chip
      document.querySelectorAll('.seg button').forEach(function (x) { x.setAttribute('aria-selected', String(x === b)) })
      paint()
    })
  })

  function all(sel, text) { document.querySelectorAll(sel).forEach(function (e) { e.textContent = text }) }
  var API = 'https://api.github.com/repos/' + cfg.repo + '/releases?per_page=100&page='
  function fetchPage(n, acc) {
    return fetch(API + n, { headers: { Accept: 'application/vnd.github+json' } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json() })
      .then(function (rels) { acc = acc.concat(rels); return rels.length === 100 && n < 10 ? fetchPage(n + 1, acc) : acc })
  }

  var KEY = 'fxl-rel-v3', TTL = 30 * 60 * 1000
  function load() {
    try { var c = JSON.parse(localStorage.getItem(KEY) || 'null'); if (c && Date.now() - c.at < TTL) return Promise.resolve(c.rels) } catch (e) {}
    return fetchPage(1, []).then(function (rels) {
      try { localStorage.setItem(KEY, JSON.stringify({ at: Date.now(), rels: rels })) } catch (e) {}
      return rels
    })
  }
  window.FXL_LOAD = load

  // Latest stable release and its installers.
  function summarise(rels) {
    var published = (rels || []).filter(function (r) { return !r.draft })
    // Installers only: checksums, blockmaps and content packs are not app downloads.
    var live = published.filter(function (r) { return !r.prerelease && /^v\d/.test(r.tag_name || '') })[0]
    if (!live) return { by: {}, version: '', notes: '', date: '' }
    return { by: pick(live), version: live.tag_name.replace(/^v/, ''), notes: live.body || '', date: (live.published_at || '').slice(0, 10) }
  }

  // Counts come from the next app version until it is published: say so rather than pass them off as current.
  function countsNote() {
    if (!document.querySelector('[data-counts-note]')) return
    fetch('/data/stats.json').then(function (r) { return r.json() }).then(function (s) {
      if (state.version.localeCompare(s.app_version, undefined, { numeric: true }) < 0)
        all('[data-counts-note]', 'Lab and tutorial counts describe version ' + s.app_version + ', which is not published yet. The current download is ' + state.version + '.')
    }).catch(function () {})
  }

  // Used by the React pages (site-src/), which render their own download UI.
  window.FXL = {
    labels: LABEL, short: SHORT, mb: mb, repo: REPO, href: href,
    platform: function () { return refine(detect()).then(function (p) { return { platform: p, archKnown: state.archKnown } }) },
    release: function () { return load().then(summarise) },
  }

  refine(detect()).then(function (p) {
    state.platform = p; if (p === 'mac-x64') { state.chip = 'mac-x64'; document.querySelectorAll('.seg button').forEach(function (x) { x.setAttribute('aria-selected', String(x.dataset.chip === 'mac-x64')) }) }
    paint()
    return load()
  }).then(function (rels) {
    var rel = summarise(rels)
    if (!rel.version) return
    state.by = rel.by; state.version = rel.version
    all('[data-latest]', 'v' + state.version)
    all('[data-latest-label]', 'Latest version v' + state.version + '.')
    countsNote()
    paint()
  }).catch(function () { /* no release yet or rate-limited: fallback links to the releases page still work */ })
})()
