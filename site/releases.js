// /releases (installers) and /changelog (notes), both from the public GitHub releases.
(function () {
  'use strict'
  var cfg = window.FIXITLAB_SITE, list = document.getElementById('list'), notes = list.dataset.mode === 'notes'
  function mb(n) { return n ? (n / 1048576).toFixed(0) + ' MB' : '' }
  function el(tag, text, cls) { var e = document.createElement(tag); if (text) e.textContent = text; if (cls) e.className = cls; return e }
  function empty(msg) { list.textContent = ''; list.appendChild(el('p', msg, 'fine')) }
  window.FXL_LOAD()
    .then(function (rels) {
      rels = rels.filter(function (r) { return !r.draft && /^v\d/.test(r.tag_name || '') })
      if (!rels.length) return empty('No releases have been published yet. The first one is coming soon.')
      list.textContent = ''
      rels.forEach(function (r) {
        var d = el('div', '', 'rel')
        d.appendChild(el('h2', r.name || r.tag_name))
        d.appendChild(el('small', (r.published_at || '').slice(0, 10) + (r.prerelease ? ' · pre-release' : '')))
        if (notes) {
          var body = el('div', '', 'prose')
          if (r.body) window.FXL_MD(body, r.body)
          else body.appendChild(el('p', 'No notes for this release.'))
          d.appendChild(body)
        } else {
          var ul = el('ul')
          ;(r.assets || []).filter(function (a) { return /(\.(dmg|exe|AppImage)|SHA256SUMS\.txt)$/i.test(a.name) }).forEach(function (a) {
            var li = el('li'), l = el('a', a.name)
            l.href = window.FXL.href('', a); l.rel = 'noopener nofollow'
            li.appendChild(l)
            li.appendChild(el('span', mb(a.size) + (a.download_count ? ' · ' + a.download_count.toLocaleString() + ' downloads' : '')))
            ul.appendChild(li)
          })
          d.appendChild(ul)
        }
        list.appendChild(d)
      })
    }).catch(function () { empty('Could not load releases right now. See them on GitHub: https://github.com/' + cfg.repo + '/releases') })
})()
