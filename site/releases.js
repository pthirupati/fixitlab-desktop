(function () {
  'use strict'
  var cfg = window.FIXITLAB_SITE, list = document.getElementById('list')
  function mb(n) { return n ? (n / 1048576).toFixed(0) + ' MB' : '' }
  function empty(msg) { list.textContent = ''; var p = document.createElement('p'); p.className = 'fine'; p.textContent = msg; list.appendChild(p) }
  fetch('https://api.github.com/repos/' + cfg.repo + '/releases?per_page=50', { headers: { Accept: 'application/vnd.github+json' } })
    .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json() })
    .then(function (rels) {
      rels = rels.filter(function (r) { return !r.draft && /^v\d/.test(r.tag_name || '') })
      if (!rels.length) return empty('No releases have been published yet. The first one is coming soon.')
      list.textContent = ''
      rels.forEach(function (r) {
        var d = document.createElement('div'); d.className = 'rel'
        var h = document.createElement('h3'); h.textContent = r.name || r.tag_name; d.appendChild(h)
        var s = document.createElement('small'); s.textContent = (r.published_at || '').slice(0, 10) + (r.prerelease ? ' · pre-release' : ''); d.appendChild(s)
        if (r.body) { var p = document.createElement('p'); p.style.color = 'var(--mute)'; p.textContent = r.body.slice(0, 400); d.appendChild(p) }
        var ul = document.createElement('ul')
        ;(r.assets || []).filter(function (a) { return /\.(dmg|exe|AppImage)$/i.test(a.name) }).forEach(function (a) {
          var li = document.createElement('li'), l = document.createElement('a'), m = document.createElement('span')
          l.href = a.browser_download_url; l.rel = 'noopener'; l.textContent = a.name
          m.textContent = mb(a.size) + (a.download_count ? ' · ' + a.download_count.toLocaleString() + ' downloads' : '')
          li.appendChild(l); li.appendChild(m); ul.appendChild(li)
        })
        d.appendChild(ul); list.appendChild(d)
      })
    }).catch(function () { empty('Could not load releases right now. See them on GitHub: https://github.com/' + cfg.repo + '/releases') })
})()
