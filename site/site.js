// Fills counts from /data, drives the menu and the technology browser.
// Everything is built with DOM APIs; data is never parsed as HTML.
(function () {
  'use strict'
  var $ = function (id) { return document.getElementById(id) }
  var page = document.body.dataset.page, params = new URLSearchParams(location.search)
  function el(tag, text, cls) { var e = document.createElement(tag); if (text) e.textContent = text; if (cls) e.className = cls; return e }
  function link(href, text, cls) { var a = el('a', text, cls); a.href = href; return a }
  var num = function (n) { return Number(n).toLocaleString() }
  var safe = function (s) { return /^[a-z0-9-]+$/.test(s || '') ? s : '' }
  function json(path) { return fetch(path).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json() }) }
  function fail(node, msg) { if (node) { node.textContent = ''; node.appendChild(el('p', msg || 'Could not load this content. Please reload the page.', 'fine')) } }
  var menu = $('menu'), btn = $('menu-btn')
  if (btn) btn.addEventListener('click', function () {
    menu.hidden = !menu.hidden
    btn.setAttribute('aria-expanded', String(!menu.hidden))
  })
  function view(name) { document.querySelectorAll('[data-view]').forEach(function (s) { s.hidden = s.dataset.view !== name }) }

  if (document.querySelector('[data-stat]')) json('/data/stats.json').then(function (s) {
    document.querySelectorAll('[data-stat]').forEach(function (e) {
      var v = e.dataset.stat.split('.').reduce(function (o, k) { return o && o[k] }, s)
      if (v !== undefined) e.textContent = num(v)
    })
  }).catch(function () {})

  var grid = document.querySelector('[data-tech-grid]')
  if (grid && !safe(params.get('t'))) json('/data/technologies.json').then(function (techs) {
    var limit = Number(grid.dataset.limit) || 0
    if (limit) techs = techs.slice().sort(function (a, b) { return b.count - a.count }).slice(0, limit)
    grid.textContent = ''
    techs.forEach(function (t) {
      var a = link('/technologies?t=' + t.slug, '', 'tech')
      a.appendChild(el('b', t.name)); a.appendChild(el('span', num(t.count) + ' labs' + (t.practice ? ' · ' + num(t.practice) + ' practice' : '')))
      if (!limit && t.description) a.appendChild(el('small', t.description))
      grid.appendChild(a)
    })
  }).catch(function () { fail(grid) })

  function more(label, items) {
    var det = el('details'), list = el('ol')
    det.appendChild(el('summary', label))
    items.forEach(function (t) { list.appendChild(el('li', t)) })
    det.appendChild(list)
    return det
  }
  // Certification tracks and learning journeys.
  document.querySelectorAll('[data-paths]').forEach(function (box) {
    json('/data/paths.json').then(function (p) {
      box.textContent = ''
      p[box.dataset.paths].forEach(function (item) {
        var a = el('article', '', 'card')
        a.appendChild(el('p', item.vendor || [item.role, item.level].filter(Boolean).join(' · '), 'topic'))
        a.appendChild(el('h2', item.name || item.title))
        a.appendChild(el('p', item.description))
        if (item.objectives && item.objectives.length)
          a.appendChild(more('Objectives', item.objectives.map(function (o) { return o.title + (o.weight ? ' (' + o.weight + '%)' : '') })))
        if (item.steps && item.steps.length) a.appendChild(more(item.steps.length + ' steps', item.steps))
        box.appendChild(a)
      })
    }).catch(function () { fail(box) })
  })

  if (page === 'projects') json('/data/projects.json').then(function (projects) {
    var box = $('projects'), tech = $('f-tech'), q = $('q'), shown = 30
    projects.map(function (p) { return p.technology }).filter(function (t, i, a) { return a.indexOf(t) === i }).sort()
      .forEach(function (t) { var o = el('option', t); o.value = t; tech.appendChild(o) })
    function draw() {
      var text = q.value.trim().toLowerCase()
      var hits = projects.filter(function (p) { return (!tech.value || p.technology === tech.value) && (!text || (p.title + ' ' + p.description).toLowerCase().indexOf(text) > -1) })
      box.textContent = ''
      hits.slice(0, shown).forEach(function (p) {
        var a = el('article', '', 'card')
        a.appendChild(el('p', p.technology + ' · ' + p.difficulty + ' · about ' + p.hours + (p.hours === 1 ? ' hour' : ' hours') + (p.tasks ? ' · ' + p.tasks + ' tasks' : ''), 'topic'))
        a.appendChild(el('h2', p.title))
        a.appendChild(el('p', p.description))
        if (p.objectives.length) a.appendChild(more('What you will do', p.objectives))
        box.appendChild(a)
      })
      $('count').textContent = num(hits.length) + ' of ' + num(projects.length) + ' projects'
      $('more').hidden = hits.length <= shown
    }
    q.addEventListener('input', function () { shown = 30; draw() })
    tech.addEventListener('change', function () { shown = 30; draw() })
    $('more').addEventListener('click', function () { shown += 30; draw() })
    draw()
  }).catch(function () { fail($('projects')) })

  if (page === 'blog') json('/data/blog.json').then(function (posts) {
    var box = $('posts'), post = posts.filter(function (p) { return p.slug === params.get('p') })[0]
    box.textContent = ''
    if (post) {
      document.title = post.title + ' · FixItLab blog'
      $('blog-title').textContent = post.title
      $('blog-intro').textContent = post.category + ' · ' + post.minutes + ' min read'
      var body = el('article', '', 'prose')
      window.FXL_MD(body, post.body)
      box.className = 'narrow'
      box.appendChild(link('/blog', '← All posts'))
      box.appendChild(body)
      return
    }
    posts.forEach(function (p) {
      var a = el('article', '', 'card')
      a.appendChild(el('p', p.category + ' · ' + p.minutes + ' min read', 'topic'))
      var h = el('h2'); h.appendChild(link('/blog?p=' + p.slug, p.title)); a.appendChild(h)
      a.appendChild(el('p', p.excerpt))
      box.appendChild(a)
    })
  }).catch(function () { fail($('posts')) })

  if (page === 'technologies' && safe(params.get('t'))) scenarios(safe(params.get('t')))
  function scenarios(slug) {
    view('tech')
    var box = $('scenarios'), shown = 50, all = []
    Promise.all([json('/data/technologies.json'), json('/data/scenarios/' + slug + '.json')]).then(function (r) {
      var tech = r[0].filter(function (t) { return t.slug === slug })[0]
      all = r[1]
      $('tech-name').textContent = tech.name; $('tech-desc').textContent = tech.description
      document.title = tech.name + ' scenarios · FixItLab'
      draw()
    }).catch(function () { $('tech-name').textContent = 'Technology not found'; fail(box, 'Pick one from the technology list.') })
    function draw() {
      var q = $('q').value.trim().toLowerCase(), d = $('f-diff').value, ty = $('f-type').value
      var hits = all.filter(function (s) { return (!d || s.difficulty === d) && (!ty || s.type === ty) && (!q || (s.title + ' ' + s.summary).toLowerCase().indexOf(q) > -1) })
      box.textContent = ''
      hits.slice(0, shown).forEach(function (s) {
        var det = el('details'), sum = el('summary', s.title)
        sum.appendChild(el('span', [s.practice ? 'practice, not auto-scored' : 'scored', s.difficulty, s.type, s.minutes ? s.minutes + ' min' : ''].filter(Boolean).join(' · '), 'badge'))
        det.appendChild(sum); det.appendChild(el('p', s.summary))
        if (s.objective) { var p = el('p'); p.appendChild(el('strong', 'Goal: ')); p.appendChild(document.createTextNode(s.objective)); det.appendChild(p) }
        box.appendChild(det)
      })
      $('count').textContent = num(hits.length) + ' of ' + num(all.length) + ' labs'
      $('more').hidden = hits.length <= shown
    }
    ;['q', 'f-diff', 'f-type'].forEach(function (id) { $(id).addEventListener('input', function () { shown = 50; draw() }) })
    $('more').addEventListener('click', function () { shown += 50; draw() })
  }
})()
