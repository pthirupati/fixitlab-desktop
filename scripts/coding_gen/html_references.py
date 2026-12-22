"""HTML coding labs: reference solutions and the repaired 'hero' lab definitions.

* ACADEMY - one reference (index.html + styles.css) per academy topic.
* HEROES  - the hand-named HTML labs (``html-*``) whose title names a specific defect.  Their
  original coding_spec was a generic "wrap the page in <main>" stub that had nothing to do with
  the title, so each now carries its own starter (the defect), instructions, tests and reference.
  ``scripts/repair_html_hero_labs.py`` writes these into scenario.yaml; the references stay here.
"""
from __future__ import annotations

import re

DOC_TOP = '<!DOCTYPE html>\n<html lang="en">\n<head>\n  <meta charset="utf-8">\n'


def doc(head: str, body: str, title: str = "Lab") -> str:
    return f'{DOC_TOP}  <title>{title}</title>\n{head}</head>\n<body>\n{body}</body>\n</html>\n'


CSS = "body { font-family: system-ui, sans-serif; }\n"

# ── academy topics: topic -> {path: content} ────────────────────────────────
_LINK = '  <link rel="stylesheet" href="styles.css" />\n'
ACADEMY = {
    "learn-semantic-html": {"index.html": doc(_LINK, '  <main>\n    <h1>Welcome</h1>\n    <p>Welcome</p>\n  </main>\n')},
    "build-forms": {"index.html": doc(_LINK, '  <form action="/subscribe" method="post">\n    <input type="email" name="email" required>\n    <button type="submit">Subscribe</button>\n  </form>\n', "Form")},
    "operate-accessibility": {"index.html": doc(_LINK, '  <button aria-label="Go to next page">Go</button>\n  <label for="name">Name</label>\n  <input id="name" />\n', "A11y")},
    "troubleshoot-seo": {"index.html": DOC_TOP + '  <title>Page title</title>\n  <meta name="description" content="A short description of this page.">\n' + _LINK + '</head>\n<body><h1>Page</h1></body>\n</html>\n'},
    "production-performance": {"index.html": doc(_LINK, '  <img src="hero.jpg" alt="Hero" loading="lazy" />\n  <script src="app.js" defer></script>\n', "Perf")},
    "security-responsive": {
        "index.html": DOC_TOP + '  <meta name="viewport" content="width=device-width, initial-scale=1">\n' + _LINK + '  <title>Responsive</title>\n</head>\n<body><main class="wrap">Hi</main></body>\n</html>\n',
        "styles.css": ".wrap { padding: 1rem; }\n@media (max-width: 600px) { .wrap { padding: 0.5rem; } }\n"},
    "automation-media": {"index.html": doc(_LINK, '  <figure>\n    <img src="chart.png" alt="Quarterly revenue chart">\n    <figcaption>Quarterly revenue</figcaption>\n  </figure>\n', "Media")},
    "observability-tables": {"index.html": doc(_LINK, '  <table>\n    <thead><tr><th>Name</th><th>Qty</th></tr></thead>\n    <tbody><tr><td>Apple</td><td>3</td></tr></tbody>\n  </table>\n', "Table")},
    "backup-security": {"index.html": DOC_TOP + '  <meta http-equiv="Content-Security-Policy" content="default-src \'self\'">\n  <title>Secure</title>\n' + _LINK + '</head>\n<body><p>Ok</p></body>\n</html>\n'},
    "integration-metadata": {"index.html": doc('  <meta property="og:title" content="Meta">\n  <link rel="canonical" href="https://example.com/">\n' + _LINK, '  <h1>Meta</h1>\n', "Meta")},
}

_TOPIC = re.compile(r"^academy-html-\d+-(.+?)(?:-\d+)?$")

# ── heroes ──────────────────────────────────────────────────────────────────
H: dict = {}


def hero(slug, *, html, ref, instr, vis, hid, css=None, ref_css=None):
    H[slug] = {"html": html, "ref": ref, "instr": instr, "vis": vis, "hid": hid, "css": css, "ref_css": ref_css}


def _tag(name_attr):  # JS snippet: first <input> whose name matches
    return ("const tag=(n)=>(PAGE_HTML.match(new RegExp('<input[^>]*name\\\\s*=\\\\s*[\"\\']'+n+'[\"\\'][^>]*>','i'))||[''])[0]; ")


hero("html-aria-misuse",
     html=doc("", '  <div id="content" role="banner">\n    <h1>Hi</h1>\n    <p>Article text.</p>\n  </div>\n', "A"),
     ref=doc("", '  <main id="content">\n    <h1>Hi</h1>\n    <p>Article text.</p>\n  </main>\n', "A"),
     instr='The main content container is marked role="banner", which tells screen readers it is the page header. Make it the main landmark (use <main> or role="main") and remove the wrong role.',
     vis=[("banner role removed", "assert(!/role\\s*=\\s*[\"']banner[\"']/i.test(PAGE_HTML), 'content wrapper still has role=banner');")],
     hid=[("is the main landmark", "assert(/<main[\\s>]|role\\s*=\\s*[\"']main[\"']/i.test(PAGE_HTML), 'no main landmark');"),
          ("content kept", "assert(/<h1[^>]*>\\s*Hi\\s*<\\/h1>/i.test(PAGE_HTML), 'heading removed');")])

hero("html-autocomplete-password",
     html=doc("", '  <form action="/pay" method="post">\n    <input name="cardnumber" autocomplete="on">\n    <input name="cvc" autocomplete="on">\n    <button type="submit">Pay</button>\n  </form>\n', "Pay"),
     ref=doc("", '  <form action="/pay" method="post">\n    <input name="cardnumber" autocomplete="off">\n    <input name="cvc" autocomplete="off">\n    <button type="submit">Pay</button>\n  </form>\n', "Pay"),
     instr='The payment form lets the browser store and autofill the card number and CVC. Turn autocomplete off for both sensitive fields (cardnumber and cvc).',
     vis=[("card number not autofilled", _tag(1) + "assert(/autocomplete\\s*=\\s*[\"']off[\"']/i.test(tag('cardnumber')), 'cardnumber must have autocomplete=off');")],
     hid=[("cvc not autofilled", _tag(1) + "assert(/autocomplete\\s*=\\s*[\"']off[\"']/i.test(tag('cvc')), 'cvc must have autocomplete=off');"),
          ("fields kept", _tag(1) + "assert(tag('cardnumber') && tag('cvc'), 'inputs were removed');")])

hero("html-base-tag-wrong",
     html='<!DOCTYPE html>\n<html lang="en">\n<head>\n  <meta charset="utf-8">\n  <base href="https://staging.example.net/old/">\n  <title>Docs</title>\n</head>\n<body>\n  <a href="guide.html">Guide</a>\n</body>\n</html>\n',
     ref='<!DOCTYPE html>\n<html lang="en">\n<head>\n  <meta charset="utf-8">\n  <base href="/">\n  <title>Docs</title>\n</head>\n<body>\n  <a href="guide.html">Guide</a>\n</body>\n</html>\n',
     instr='A leftover <base href> points every relative link at the old staging path. Make the base the site root ("/") or remove the <base> tag. Keep the Guide link.',
     vis=[("base no longer points at staging", "const m=PAGE_HTML.match(/<base[^>]*href\\s*=\\s*[\"']([^\"']*)[\"']/i); assert(!m || m[1]==='/', 'base href must be / or removed, got '+(m&&m[1]));")],
     hid=[("guide link kept", "assert(/<a[^>]*href\\s*=\\s*[\"']guide\\.html[\"']/i.test(PAGE_HTML), 'guide link removed');"),
          ("no staging host", "assert(!/staging\\.example\\.net/i.test(PAGE_HTML), 'staging host still present');")])

hero("html-button-vs-div",
     html=doc("", '  <div class="btn" onclick="save()">Save</div>\n', "Save"),
     ref=doc("", '  <button type="button" class="btn" onclick="save()">Save</button>\n', "Save"),
     instr='A clickable <div> cannot be reached with the keyboard. Replace it with a real <button type="button"> that keeps the onclick and the label "Save".',
     vis=[("uses a button element", "assert(/<button[\\s>][\\s\\S]*<\\/button>/i.test(PAGE_HTML), 'use a <button>');")],
     hid=[("no clickable div", "assert(!/<div[^>]*onclick/i.test(PAGE_HTML), 'a div still has onclick');"),
          ("label and handler kept", "assert(/<button[^>]*onclick\\s*=\\s*[\"']save\\(\\)[\"'][^>]*>\\s*Save\\s*<\\/button>/i.test(PAGE_HTML), 'button must keep onclick and Save label');")])

hero("html-charset-late",
     html='<!DOCTYPE html>\n<html lang="en">\n<head>\n  <title>Late</title>\n  <meta charset="utf-8">\n</head>\n<body><p>Caf\u00e9</p></body>\n</html>\n',
     ref='<!DOCTYPE html>\n<html lang="en">\n<head>\n  <meta charset="utf-8">\n  <title>Late</title>\n</head>\n<body><p>Caf\u00e9</p></body>\n</html>\n',
     instr='The charset declaration comes after <title>, past the first bytes the browser sniffs. Move <meta charset="utf-8"> to be the first element in <head>, before <title>.',
     vis=[("charset declared", "assert(/<meta[^>]*charset\\s*=\\s*[\"']?utf-8/i.test(PAGE_HTML), 'missing charset');")],
     hid=[("charset before title", "const c=PAGE_HTML.search(/<meta[^>]*charset/i), t=PAGE_HTML.search(/<title/i); assert(c>=0 && t>=0 && c<t, 'charset must come before <title>');"),
          ("only one charset", "assert((PAGE_HTML.match(/charset\\s*=/gi)||[]).length===1, 'declare charset exactly once');")])

hero("html-csp-blocking-assets",
     html=doc('  <meta http-equiv="Content-Security-Policy" content="default-src \'none\'">\n  <link rel="stylesheet" href="styles.css">\n', '  <h1>Shop</h1>\n  <script src="app.js"></script>\n', "Shop"),
     ref=doc('  <meta http-equiv="Content-Security-Policy" content="default-src \'self\'">\n  <link rel="stylesheet" href="styles.css">\n', '  <h1>Shop</h1>\n  <script src="app.js"></script>\n', "Shop"),
     instr="The Content-Security-Policy is default-src 'none', so the page's own stylesheet and script are blocked. Allow same-origin assets with default-src 'self' (do not remove the policy).",
     vis=[("policy still present", "assert(/http-equiv\\s*=\\s*[\"']Content-Security-Policy[\"']/i.test(PAGE_HTML), 'keep the CSP');")],
     hid=[("same-origin allowed", "assert(/default-src\\s+'self'/i.test(PAGE_HTML), \"policy must allow default-src 'self'\");"),
          ("not 'none'", "assert(!/default-src\\s+'none'/i.test(PAGE_HTML), \"default-src 'none' still blocks everything\");")])

hero("html-deprecated-tags",
     html=doc("", '  <center><font color="red">Welcome</font></center>\n  <big>Sale today</big>\n', "Old"),
     ref=doc("", '  <h1 class="hero">Welcome</h1>\n  <p class="sale">Sale today</p>\n', "Old"),
     css=CSS, ref_css=CSS + ".hero { text-align: center; color: red; }\n.sale { font-size: 1.25em; }\n",
     instr='The page uses deprecated presentational tags (<center>, <font>, <big>). Replace them with semantic elements (a heading and a paragraph) and move the look into CSS.',
     vis=[("no deprecated tags", "assert(!/<(center|font|big|strike|marquee|blink)[\\s>]/i.test(PAGE_HTML), 'deprecated tag still used');")],
     hid=[("heading present", "assert(/<h1[\\s>][\\s\\S]*Welcome[\\s\\S]*<\\/h1>/i.test(PAGE_HTML), 'Welcome must be an <h1>');"),
          ("styling moved to CSS", "assert(/\\{[^}]*(color|text-align|font-size)[^}]*\\}/i.test(PAGE_CSS), 'add the styling to styles.css');")])

hero("html-doctype-xhtml",
     html='<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN" "http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">\n<html lang="en"><head><title>Lab</title></head><body><h1>Hi</h1></body></html>\n',
     ref='<!DOCTYPE html>\n<html lang="en"><head><title>Lab</title></head><body><h1>Hi</h1></body></html>\n',
     instr='The page declares a legacy XHTML 1.0 doctype. Replace it with the short HTML5 doctype <!DOCTYPE html>.',
     vis=[("html5 doctype first", "assert(/^\\s*<!DOCTYPE\\s+html\\s*>/i.test(PAGE_HTML), 'first line must be <!DOCTYPE html>');")],
     hid=[("no xhtml leftovers", "assert(!/XHTML|DTD/i.test(PAGE_HTML), 'XHTML doctype still present');"),
          ("one doctype", "assert((PAGE_HTML.match(/<!DOCTYPE/gi)||[]).length===1, 'exactly one doctype');")])

hero("html-duplicate-ids",
     html=doc("", '  <nav><a href="#intro">Intro</a></nav>\n  <h2 id="intro">Intro</h2>\n  <h2 id="intro">Details</h2>\n  <p id="note">One</p>\n  <p id="note">Two</p>\n', "Ids"),
     ref=doc("", '  <nav><a href="#intro">Intro</a></nav>\n  <h2 id="intro">Intro</h2>\n  <h2 id="details">Details</h2>\n  <p id="note">One</p>\n  <p id="note-2">Two</p>\n', "Ids"),
     instr='Two headings share id="intro" and two paragraphs share id="note", which breaks anchors and getElementById. Make every id on the page unique while keeping the #intro link working.',
     vis=[("ids are unique", "const ids=(PAGE_HTML.match(/\\sid\\s*=\\s*[\"']([^\"']+)[\"']/gi)||[]).map(s=>s.replace(/^[^\"']*[\"']|[\"']$/g,'')); assert(new Set(ids).size===ids.length, 'duplicate ids: '+ids.join(','));")],
     hid=[("intro anchor still resolves", "assert(/href\\s*=\\s*[\"']#intro[\"']/i.test(PAGE_HTML) && /\\sid\\s*=\\s*[\"']intro[\"']/i.test(PAGE_HTML), 'keep #intro link and its target');"),
          ("content kept", "assert((PAGE_HTML.match(/<h2[\\s>]/gi)||[]).length===2 && (PAGE_HTML.match(/<p[\\s>]/gi)||[]).length===2, 'do not delete elements');")])

hero("html-empty-link-text",
     html=doc("", '  <a href="/docs"><img src="docs.svg"></a>\n  <a href="/home"></a>\n', "Links"),
     ref=doc("", '  <a href="/docs"><img src="docs.svg" alt="Documentation"></a>\n  <a href="/home">Home</a>\n', "Links"),
     instr='Two links have no accessible name (an image without alt, and an empty anchor). Give every <a> readable text, an aria-label, or an image with non-empty alt. Keep both links.',
     vis=[("every link has a name", "const as=PAGE_HTML.match(/<a\\b[^>]*>[\\s\\S]*?<\\/a>/gi)||[]; assert(as.length>=2, 'keep both links'); const bad=as.filter(a=>{const t=a.replace(/<[^>]*>/g,'').trim(); return !t && !/aria-label\\s*=\\s*[\"'][^\"']+[\"']/i.test(a) && !/<img[^>]*alt\\s*=\\s*[\"'][^\"']+[\"']/i.test(a);}); assert(bad.length===0, bad.length+' link(s) without accessible name');")],
     hid=[("hrefs kept", "assert(/href\\s*=\\s*[\"']\\/docs[\"']/i.test(PAGE_HTML) && /href\\s*=\\s*[\"']\\/home[\"']/i.test(PAGE_HTML), 'keep the hrefs');")])

hero("html-entity-encoding",
     html=doc("", '  <p>Fish & Chips cost < 5 pounds and > 3 pence.</p>\n', "Text"),
     ref=doc("", '  <p>Fish &amp; Chips cost &lt; 5 pounds and &gt; 3 pence.</p>\n', "Text"),
     instr='The paragraph uses raw &, < and > characters in text. Escape them as &amp;, &lt; and &gt; so the markup stays valid. Keep the sentence.',
     vis=[("ampersand escaped", "assert(!/&(?!(amp|lt|gt|quot|apos|#\\d+|#x[0-9a-f]+);)/i.test(PAGE_HTML), 'a bare & remains');")],
     hid=[("angle brackets escaped", "assert(/&lt;/.test(PAGE_HTML) && /&gt;/.test(PAGE_HTML), 'escape < and >');"),
          ("no stray <", "assert(!/<(?![a-zA-Z\\/!])/.test(PAGE_HTML), 'a bare < remains in text');"),
          ("text kept", "assert(/Fish\\s*&amp;\\s*Chips/.test(PAGE_HTML), 'sentence changed');")])

hero("html-font-no-display-swap",
     html=doc('  <link rel="stylesheet" href="styles.css">\n', '  <h1>Brand</h1>\n', "Font"),
     css='@font-face {\n  font-family: Brand;\n  src: url(brand.woff2) format("woff2");\n}\nh1 { font-family: Brand, sans-serif; }\n',
     ref=doc('  <link rel="stylesheet" href="styles.css">\n', '  <h1>Brand</h1>\n', "Font"),
     ref_css='@font-face {\n  font-family: Brand;\n  src: url(brand.woff2) format("woff2");\n  font-display: swap;\n}\nh1 { font-family: Brand, sans-serif; }\n',
     instr='Text is invisible while the Brand web font loads. Add font-display: swap to the @font-face rule in styles.css.',
     vis=[("font-face present", "assert(/@font-face/i.test(PAGE_CSS), 'keep @font-face');")],
     hid=[("font-display swap", "assert(/@font-face[^}]*font-display\\s*:\\s*swap/i.test(PAGE_CSS), 'add font-display: swap inside @font-face');"),
          ("font still used", "assert(/font-family\\s*:\\s*Brand/i.test(PAGE_CSS), 'h1 must keep using Brand');")])

hero("html-form-get-sensitive",
     html=doc("", '  <form action="/login" method="get">\n    <input name="user">\n    <input type="password" name="pw">\n    <button type="submit">Sign in</button>\n  </form>\n', "Login"),
     ref=doc("", '  <form action="/login" method="post">\n    <input name="user">\n    <input type="password" name="pw">\n    <button type="submit">Sign in</button>\n  </form>\n', "Login"),
     instr='The login form submits the password with GET, putting it in the URL and browser history. Submit it with method="post".',
     vis=[("uses POST", "assert(/<form[^>]*method\\s*=\\s*[\"']post[\"']/i.test(PAGE_HTML), 'form must use method=post');")],
     hid=[("not GET", "assert(!/method\\s*=\\s*[\"']get[\"']/i.test(PAGE_HTML), 'method=get still present');"),
          ("password field kept", "assert(/<input[^>]*type\\s*=\\s*[\"']password[\"']/i.test(PAGE_HTML) && /<form[^>]*action\\s*=\\s*[\"']\\/login[\"']/i.test(PAGE_HTML), 'keep password input and action');")])

hero("html-form-label-wrap",
     html=doc("", '  <form action="/subscribe" method="post">\n    <label>Email</label>\n    <input id="email" name="email" type="email">\n    <button type="submit">Join</button>\n  </form>\n', "Label"),
     ref=doc("", '  <form action="/subscribe" method="post">\n    <label for="email">Email</label>\n    <input id="email" name="email" type="email">\n    <button type="submit">Join</button>\n  </form>\n', "Label"),
     instr='The <label> is not connected to its input, so clicking it does nothing and screen readers cannot name the field. Associate the label with the email input (for/id, or wrap the input in the label).',
     vis=[("label is associated", "const wrap=/<label[^>]*>[^]*?<input[^>]*>[^]*?<\\/label>/i.test(PAGE_HTML); const forId=/<label[^>]*for\\s*=\\s*[\"']email[\"']/i.test(PAGE_HTML) && /<input[^>]*id\\s*=\\s*[\"']email[\"']/i.test(PAGE_HTML); assert(wrap||forId, 'label not associated with the input');")],
     hid=[("label text kept", "assert(/<label[^>]*>[^<]*Email/i.test(PAGE_HTML), 'keep the Email label text');"),
          ("input kept", "assert(/<input[^>]*name\\s*=\\s*[\"']email[\"']/i.test(PAGE_HTML), 'keep the email input');")])

hero("html-form-no-action",
     html=doc("", '  <form>\n    <input name="q">\n    <button type="button">Go</button>\n  </form>\n', "Search"),
     ref=doc("", '  <form action="/search">\n    <input name="q">\n    <button type="submit">Go</button>\n  </form>\n', "Search"),
     instr='The search form has no action and its button is type="button", so it submits nowhere. Give the form a non-empty action and make the button a submit button.',
     vis=[("form has an action", "assert(/<form[^>]*action\\s*=\\s*[\"'][^\"']+[\"']/i.test(PAGE_HTML), 'form needs a non-empty action');")],
     hid=[("button submits", "const bs=PAGE_HTML.match(/<button[^>]*>/gi)||[]; assert(bs.some(b=>!/type\\s*=/i.test(b) || /type\\s*=\\s*[\"']submit[\"']/i.test(b)), 'need a submit button');"),
          ("no button-type buttons only", "assert(!/<button[^>]*type\\s*=\\s*[\"']button[\"']/i.test(PAGE_HTML), 'button type=button still present');")])

hero("html-form-no-name",
     html=doc("", '  <form action="/search" method="get">\n    <input id="q">\n    <input id="page" type="hidden" value="1">\n    <button type="submit">Go</button>\n  </form>\n', "Search"),
     ref=doc("", '  <form action="/search" method="get">\n    <input id="q" name="q">\n    <input id="page" name="page" type="hidden" value="1">\n    <button type="submit">Go</button>\n  </form>\n', "Search"),
     instr='The inputs have ids but no name attributes, so the browser submits none of their values. Give every input a name (q and page).',
     vis=[("every input is named", "const ins=PAGE_HTML.match(/<input\\b[^>]*>/gi)||[]; assert(ins.length>=2, 'keep the inputs'); assert(ins.every(i=>/\\sname\\s*=\\s*[\"'][^\"']+[\"']/i.test(i)), 'every input needs a name');")],
     hid=[("query field named q", "assert(/<input[^>]*name\\s*=\\s*[\"']q[\"']/i.test(PAGE_HTML), 'search field must be named q');"),
          ("hidden field named page", "assert(/<input[^>]*name\\s*=\\s*[\"']page[\"']/i.test(PAGE_HTML), 'hidden field must be named page');")])

hero("html-heading-skip",
     html=doc("", '  <h1>Guide</h1>\n  <h3>Install</h3>\n  <h5>Linux</h5>\n  <h3>Usage</h3>\n', "Guide"),
     ref=doc("", '  <h1>Guide</h1>\n  <h2>Install</h2>\n  <h3>Linux</h3>\n  <h2>Usage</h2>\n', "Guide"),
     instr='The headings jump from h1 to h3 to h5, which breaks the outline screen readers use. Renumber them so no level is skipped (h1, h2, h3, ...). Keep all four headings and their order.',
     vis=[("no skipped levels", "const hs=(PAGE_HTML.match(/<h([1-6])[\\s>]/gi)||[]).map(s=>+s[2]); assert(hs.length>=4, 'keep all headings'); assert(hs[0]===1, 'start with h1'); for(let i=1;i<hs.length;i++){ assert(hs[i]-hs[i-1]<=1, 'level jumps from h'+hs[i-1]+' to h'+hs[i]); }")],
     hid=[("headings text kept in order", "const t=(PAGE_HTML.match(/<h[1-6][^>]*>([^<]*)</gi)||[]).map(s=>s.replace(/<[^>]*>?/g,'').trim()); assert(t.join('|')==='Guide|Install|Linux|Usage', t.join('|'));")])

hero("html-iframe-no-sandbox",
     html=doc("", '  <iframe src="https://widget.example.com/embed" width="300" height="200"></iframe>\n', "Embed"),
     ref=doc("", '  <iframe src="https://widget.example.com/embed" width="300" height="200" sandbox="allow-scripts" title="Third-party widget"></iframe>\n', "Embed"),
     instr='The third-party iframe runs with full privileges. Add a sandbox attribute that grants only what the widget needs (it needs scripts but must not get same-origin access together with scripts) and a title.',
     vis=[("iframe is sandboxed", "assert(/<iframe[^>]*\\ssandbox(\\s|=|>)/i.test(PAGE_HTML), 'iframe needs a sandbox attribute');")],
     hid=[("no scripts+same-origin escape", "const m=PAGE_HTML.match(/<iframe[^>]*\\ssandbox\\s*=\\s*[\"']([^\"']*)[\"']/i); const v=m?m[1]:''; assert(!(/allow-scripts/.test(v) && /allow-same-origin/.test(v)), 'allow-scripts + allow-same-origin defeats the sandbox');"),
          ("iframe has a title", "assert(/<iframe[^>]*\\stitle\\s*=\\s*[\"'][^\"']+[\"']/i.test(PAGE_HTML), 'iframe needs a title');"),
          ("embed kept", "assert(/<iframe[^>]*src\\s*=\\s*[\"']https:\\/\\/widget\\.example\\.com\\/embed[\"']/i.test(PAGE_HTML), 'keep the embed src');")])

hero("html-img-missing-alt",
     html=doc("", '  <img src="team.jpg">\n  <img src="logo.png">\n', "Gallery"),
     ref=doc("", '  <img src="team.jpg" alt="The support team at the 2026 offsite">\n  <img src="logo.png" alt="FixitLab logo">\n', "Gallery"),
     instr='Both images have no alt text. Give each image a meaningful, non-empty alt attribute describing it. Keep both images.',
     vis=[("every image has alt", "const imgs=PAGE_HTML.match(/<img\\b[^>]*>/gi)||[]; assert(imgs.length>=2, 'keep both images'); assert(imgs.every(i=>/\\salt\\s*=\\s*[\"'][^\"']+[\"']/i.test(i)), 'every img needs a non-empty alt');")],
     hid=[("alt text is descriptive", "const alts=(PAGE_HTML.match(/<img\\b[^>]*\\salt\\s*=\\s*[\"']([^\"']*)[\"']/gi)||[]).map(s=>s.replace(/^[^]*alt\\s*=\\s*[\"']|[\"']$/gi,'')); assert(alts.length>=2 && alts.every(a=>a.trim().length>=3 && !/^(image|img|picture|photo)$/i.test(a.trim())), 'alt text must describe the image');")])

hero("html-inaccessible-form",
     html=doc("", '  <form action="/search" method="get">\n    <input name="q" placeholder="Search">\n    <button type="submit">Go</button>\n  </form>\n', "Search"),
     ref=doc("", '  <form action="/search" method="get">\n    <label for="q">Search</label>\n    <input id="q" name="q" placeholder="Search">\n    <button type="submit">Go</button>\n  </form>\n', "Search"),
     instr='The search input has only a placeholder, which is not an accessible name. Give it a real <label for> (or an aria-label).',
     vis=[("input has an accessible name", "const lab=/<label[^>]*for\\s*=\\s*[\"'](\\w+)[\"']/i.exec(PAGE_HTML); const idOk=lab && new RegExp('<input[^>]*id\\\\s*=\\\\s*[\"\\']'+lab[1]+'[\"\\']','i').test(PAGE_HTML); const aria=/<input[^>]*aria-label\\s*=\\s*[\"'][^\"']+[\"']/i.test(PAGE_HTML); assert(idOk||aria, 'input needs a label or aria-label');")],
     hid=[("name attribute kept", "assert(/<input[^>]*name\\s*=\\s*[\"']q[\"']/i.test(PAGE_HTML), 'keep name=q');")])

hero("html-inline-styles",
     html=doc('  <link rel="stylesheet" href="styles.css">\n', '  <p style="color:#c00;font-weight:bold">Disk almost full</p>\n  <p style="color:#c00;font-weight:bold">Backup failed</p>\n', "Alerts"),
     css=CSS,
     ref=doc('  <link rel="stylesheet" href="styles.css">\n', '  <p class="alert">Disk almost full</p>\n  <p class="alert">Backup failed</p>\n', "Alerts"),
     ref_css=CSS + ".alert { color: #c00; font-weight: bold; }\n",
     instr='The two alert paragraphs repeat the same inline style attribute, which cannot be cached or reused. Remove the inline styles, give the paragraphs a class, and define the look once in styles.css.',
     vis=[("no inline style attributes", "assert(!/\\sstyle\\s*=/i.test(PAGE_HTML), 'inline style attribute still present');")],
     hid=[("rule moved to stylesheet", "assert(/\\{[^}]*color\\s*:\\s*#c00[^}]*\\}/i.test(PAGE_CSS) && /font-weight\\s*:\\s*bold/i.test(PAGE_CSS), 'move color and font-weight into styles.css');"),
          ("paragraphs use a class", "const ps=PAGE_HTML.match(/<p\\b[^>]*>/gi)||[]; assert(ps.length===2 && ps.every(p=>/\\sclass\\s*=\\s*[\"'][^\"']+[\"']/i.test(p)), 'both paragraphs need a class');")])

hero("html-lang-missing",
     html='<!DOCTYPE html>\n<html>\n<head><meta charset="utf-8"><title>Bonjour</title></head>\n<body><h1>Bonjour</h1></body>\n</html>\n',
     ref='<!DOCTYPE html>\n<html lang="fr">\n<head><meta charset="utf-8"><title>Bonjour</title></head>\n<body><h1>Bonjour</h1></body>\n</html>\n',
     instr='The <html> element declares no language, so screen readers guess the wrong pronunciation. The page content is French: add the matching lang attribute.',
     vis=[("lang attribute present", "assert(/<html[^>]*\\slang\\s*=\\s*[\"'][a-z]{2}(-[A-Za-z]+)?[\"']/i.test(PAGE_HTML), 'add lang to <html>');")],
     hid=[("language is French", "assert(/<html[^>]*\\slang\\s*=\\s*[\"']fr(-[A-Za-z]+)?[\"']/i.test(PAGE_HTML), 'the content is French: lang=fr');")])

hero("html-meta-refresh-redirect",
     html=doc('  <meta http-equiv="refresh" content="0; url=/new-home">\n', '  <p>This page has moved.</p>\n', "Moved"),
     ref=doc("", '  <p>This page has moved. <a href="/new-home">Go to the new home page</a>.</p>\n', "Moved"),
     instr='The page redirects instantly with <meta http-equiv="refresh">, which disorients users and breaks Back. Remove the refresh and offer a normal link to /new-home instead.',
     vis=[("no meta refresh", "assert(!/http-equiv\\s*=\\s*[\"']refresh[\"']/i.test(PAGE_HTML), 'meta refresh still present');")],
     hid=[("link to the new page", "assert(/<a[^>]*href\\s*=\\s*[\"']\\/new-home[\"'][^>]*>\\s*[^<\\s][^<]*<\\/a>/i.test(PAGE_HTML), 'add a link with text to /new-home');")])

hero("html-meta-viewport-missing",
     html=doc("", '  <h1>Shop</h1>\n', "Shop"),
     ref=doc('  <meta name="viewport" content="width=device-width, initial-scale=1">\n', '  <h1>Shop</h1>\n', "Shop"),
     instr='Phones render the page at desktop width because there is no viewport meta tag. Add <meta name="viewport" content="width=device-width, initial-scale=1"> to the head.',
     vis=[("viewport meta present", "assert(/<meta[^>]*name\\s*=\\s*[\"']viewport[\"']/i.test(PAGE_HTML), 'missing viewport meta');")],
     hid=[("device width", "assert(/<meta[^>]*name\\s*=\\s*[\"']viewport[\"'][^>]*content\\s*=\\s*[\"'][^\"']*width\\s*=\\s*device-width/i.test(PAGE_HTML), 'content must include width=device-width');"),
          ("in head", "assert(/<head[\\s>][\\s\\S]*name\\s*=\\s*[\"']viewport[\"'][\\s\\S]*<\\/head>/i.test(PAGE_HTML), 'viewport must be in <head>');")])

hero("html-missing-favicon",
     html=doc("", '  <h1>Welcome</h1>\n', "Home"),
     ref=doc('  <link rel="icon" href="/favicon.ico">\n', '  <h1>Welcome</h1>\n', "Home"),
     instr='Browsers request /favicon.ico and log a 404. Declare an icon in the head: <link rel="icon" href="/favicon.ico">.',
     vis=[("icon link present", "assert(/<link[^>]*rel\\s*=\\s*[\"'](shortcut )?icon[\"']/i.test(PAGE_HTML), 'missing rel=icon link');")],
     hid=[("icon has href", "assert(/<link[^>]*rel\\s*=\\s*[\"'](shortcut )?icon[\"'][^>]*href\\s*=\\s*[\"'][^\"']+[\"']|<link[^>]*href\\s*=\\s*[\"'][^\"']+[\"'][^>]*rel\\s*=\\s*[\"'](shortcut )?icon[\"']/i.test(PAGE_HTML), 'icon link needs an href');")])

hero("html-missing-width-height",
     html=doc("", '  <img src="hero.jpg" alt="Mountain at dawn">\n  <p>Below the image.</p>\n', "Hero"),
     ref=doc("", '  <img src="hero.jpg" alt="Mountain at dawn" width="1200" height="600">\n  <p>Below the image.</p>\n', "Hero"),
     instr='The image has no intrinsic size, so the text below jumps when it loads (layout shift). Give the <img> numeric width and height attributes.',
     vis=[("width attribute", "assert(/<img[^>]*\\swidth\\s*=\\s*[\"']?\\d+/i.test(PAGE_HTML), 'img needs a numeric width');")],
     hid=[("height attribute", "assert(/<img[^>]*\\sheight\\s*=\\s*[\"']?\\d+/i.test(PAGE_HTML), 'img needs a numeric height');"),
          ("alt kept", "assert(/<img[^>]*alt\\s*=\\s*[\"']Mountain at dawn[\"']/i.test(PAGE_HTML), 'keep the alt text');")])

hero("html-mixed-content",
     html=doc("", '  <img src="http://cdn.example.com/logo.png" alt="Logo">\n  <script src="http://cdn.example.com/app.js"></script>\n', "Secure"),
     ref=doc("", '  <img src="https://cdn.example.com/logo.png" alt="Logo">\n  <script src="https://cdn.example.com/app.js"></script>\n', "Secure"),
     instr='The HTTPS page loads an image and a script over http://, which browsers block as mixed content. Load them over https:// (same host).',
     vis=[("no http assets", "assert(!/(src|href)\\s*=\\s*[\"']http:\\/\\//i.test(PAGE_HTML), 'an asset still loads over http://');")],
     hid=[("still same cdn over https", "assert(/src\\s*=\\s*[\"']https:\\/\\/cdn\\.example\\.com\\/logo\\.png[\"']/i.test(PAGE_HTML) && /src\\s*=\\s*[\"']https:\\/\\/cdn\\.example\\.com\\/app\\.js[\"']/i.test(PAGE_HTML), 'use https://cdn.example.com/... for both assets');")])

hero("html-nested-interactive",
     html=doc("", '  <a href="/checkout"><button type="button">Checkout</button></a>\n', "Cart"),
     ref=doc("", '  <a href="/checkout" class="button">Checkout</a>\n', "Cart"),
     css=CSS, ref_css=CSS + ".button { display: inline-block; padding: 0.4rem 0.8rem; border: 1px solid #333; border-radius: 4px; }\n",
     instr='A <button> is nested inside a link, which is invalid HTML and confuses keyboards and screen readers. Keep a single interactive element that goes to /checkout and says "Checkout".',
     vis=[("no button inside a link", "assert(!/<a\\b[^>]*>(?:(?!<\\/a>)[\\s\\S])*<button/i.test(PAGE_HTML), 'a <button> is still nested in an <a>');")],
     hid=[("still reaches /checkout", "assert(/<a[^>]*href\\s*=\\s*[\"']\\/checkout[\"']/i.test(PAGE_HTML) || /<form[^>]*action\\s*=\\s*[\"']\\/checkout[\"']/i.test(PAGE_HTML), 'keep the way to /checkout');"),
          ("label kept", "assert(/>\\s*Checkout\\s*</.test(PAGE_HTML), 'keep the Checkout label');")])

hero("html-no-lazy-loading",
     html=doc("", '  <img src="hero.jpg" alt="Hero banner">\n  <img src="g1.jpg" alt="Gallery 1">\n  <img src="g2.jpg" alt="Gallery 2">\n', "Gallery"),
     ref=doc("", '  <img src="hero.jpg" alt="Hero banner">\n  <img src="g1.jpg" alt="Gallery 1" loading="lazy">\n  <img src="g2.jpg" alt="Gallery 2" loading="lazy">\n', "Gallery"),
     instr='All images load eagerly. Lazy-load the two below-the-fold gallery images with loading="lazy", but leave the hero banner eager (it is the largest contentful paint).',
     vis=[("gallery images are lazy", "const g=(PAGE_HTML.match(/<img\\b[^>]*alt\\s*=\\s*[\"']Gallery[^>]*>/gi)||[]); assert(g.length===2 && g.every(i=>/loading\\s*=\\s*[\"']lazy[\"']/i.test(i)), 'both gallery images need loading=lazy');")],
     hid=[("hero stays eager", "const h=(PAGE_HTML.match(/<img\\b[^>]*alt\\s*=\\s*[\"']Hero banner[\"'][^>]*>/i)||[''])[0]; assert(h && !/loading\\s*=\\s*[\"']lazy[\"']/i.test(h), 'the hero image must not be lazy');")])

hero("html-noscript-missing",
     html=doc("", '  <div id="app"></div>\n  <script src="app.js" defer></script>\n', "App"),
     ref=doc("", '  <div id="app"></div>\n  <noscript>Please enable JavaScript to use this app.</noscript>\n  <script src="app.js" defer></script>\n', "App"),
     instr='With JavaScript disabled the page is blank. Add a <noscript> element with a short message telling the user to enable JavaScript. Keep the app container and script.',
     vis=[("noscript present", "assert(/<noscript[^>]*>\\s*[^<\\s][^<]*<\\/noscript>/i.test(PAGE_HTML), 'add <noscript> with text');")],
     hid=[("app kept", "assert(/<div[^>]*id\\s*=\\s*[\"']app[\"']/i.test(PAGE_HTML) && /<script[^>]*src\\s*=\\s*[\"']app\\.js[\"']/i.test(PAGE_HTML), 'keep #app and the script');")])

hero("html-open-graph-missing",
     html=doc("", '  <h1>Launch</h1>\n', "Launch"),
     ref=doc('  <meta property="og:title" content="Launch day">\n  <meta property="og:description" content="Everything about the launch.">\n  <meta property="og:image" content="https://example.com/launch.png">\n', '  <h1>Launch</h1>\n', "Launch"),
     instr='Shared links show no preview card. Add Open Graph tags in the head: og:title, og:description and og:image, each with non-empty content.',
     vis=[("og:title present", "assert(/<meta[^>]*property\\s*=\\s*[\"']og:title[\"'][^>]*content\\s*=\\s*[\"'][^\"']+[\"']/i.test(PAGE_HTML), 'og:title with content');")],
     hid=[("og:description present", "assert(/<meta[^>]*property\\s*=\\s*[\"']og:description[\"'][^>]*content\\s*=\\s*[\"'][^\"']+[\"']/i.test(PAGE_HTML), 'og:description with content');"),
          ("og:image present", "assert(/<meta[^>]*property\\s*=\\s*[\"']og:image[\"'][^>]*content\\s*=\\s*[\"']https?:\\/\\/[^\"']+[\"']/i.test(PAGE_HTML), 'og:image with an absolute URL');")])

hero("html-preload-misconfigured",
     html=doc('  <link rel="preload" href="/fonts/brand.woff2">\n', '  <h1>Brand</h1>\n', "Preload"),
     ref=doc('  <link rel="preload" href="/fonts/brand.woff2" as="font" type="font/woff2" crossorigin>\n', '  <h1>Brand</h1>\n', "Preload"),
     instr='The font preload hint is ignored: it lacks as, type and crossorigin. Fix the <link rel="preload"> so the browser fetches it as a font (as="font", type="font/woff2", crossorigin).',
     vis=[("preload declares as=font", "assert(/<link[^>]*rel\\s*=\\s*[\"']preload[\"'][^>]*\\sas\\s*=\\s*[\"']font[\"']/i.test(PAGE_HTML), 'preload needs as=\"font\"');")],
     hid=[("crossorigin set", "assert(/<link[^>]*rel\\s*=\\s*[\"']preload[\"'][^>]*\\scrossorigin/i.test(PAGE_HTML), 'font preloads need crossorigin');"),
          ("type set", "assert(/<link[^>]*rel\\s*=\\s*[\"']preload[\"'][^>]*type\\s*=\\s*[\"']font\\/woff2[\"']/i.test(PAGE_HTML), 'add type=\"font/woff2\"');")])

hero("html-print-stylesheet",
     html=doc('  <link rel="stylesheet" href="styles.css">\n', '  <nav>Menu</nav>\n  <main><h1>Report</h1><p>Quarterly numbers.</p></main>\n', "Report"),
     css=CSS,
     ref=doc('  <link rel="stylesheet" href="styles.css">\n', '  <nav>Menu</nav>\n  <main><h1>Report</h1><p>Quarterly numbers.</p></main>\n', "Report"),
     ref_css=CSS + "@media print { nav { display: none; } }\n",
     instr='Printing the report also prints the navigation menu. Add a print stylesheet rule (an @media print block in styles.css) that hides the nav.',
     vis=[("print media block", "assert(/@media\\s+print/i.test(PAGE_CSS), 'add an @media print block');")],
     hid=[("nav hidden when printing", "assert(/@media\\s+print\\s*\\{[^@]*nav[^{]*\\{[^}]*display\\s*:\\s*none/i.test(PAGE_CSS), 'hide nav inside @media print');"),
          ("nav still in the page", "assert(/<nav[\\s>]/i.test(PAGE_HTML), 'do not delete the nav from the HTML');")])

hero("html-required-validation",
     html=doc("", '  <form action="/signup" method="post">\n    <input type="email" name="email">\n    <input type="password" name="pw">\n    <button type="submit">Sign up</button>\n  </form>\n', "Signup"),
     ref=doc("", '  <form action="/signup" method="post">\n    <input type="email" name="email" required>\n    <input type="password" name="pw" required minlength="8">\n    <button type="submit">Sign up</button>\n  </form>\n', "Signup"),
     instr='The sign-up form accepts empty submissions. Add the required attribute to the email and password inputs (and a minlength of 8 on the password).',
     vis=[("email required", "assert(/<input[^>]*name\\s*=\\s*[\"']email[\"'][^>]*\\srequired|<input[^>]*\\srequired[^>]*name\\s*=\\s*[\"']email[\"']/i.test(PAGE_HTML), 'email must be required');")],
     hid=[("password required", "assert(/<input[^>]*name\\s*=\\s*[\"']pw[\"'][^>]*\\srequired|<input[^>]*\\srequired[^>]*name\\s*=\\s*[\"']pw[\"']/i.test(PAGE_HTML), 'password must be required');"),
          ("password minlength 8", "assert(/<input[^>]*type\\s*=\\s*[\"']password[\"'][^>]*minlength\\s*=\\s*[\"']?8/i.test(PAGE_HTML), 'password needs minlength=8');")])

hero("html-robots-noindex",
     html=doc('  <meta name="robots" content="noindex, nofollow">\n', '  <h1>Public pricing</h1>\n', "Pricing"),
     ref=doc('  <meta name="robots" content="index, follow">\n', '  <h1>Public pricing</h1>\n', "Pricing"),
     instr='This public page is hidden from search engines by <meta name="robots" content="noindex, nofollow">. Make it indexable: set the content to "index, follow" or remove the tag.',
     vis=[("not noindex", "assert(!/noindex/i.test(PAGE_HTML), 'noindex still present');")],
     hid=[("not nofollow", "assert(!/nofollow/i.test(PAGE_HTML), 'nofollow still present');"),
          ("page content kept", "assert(/<h1[^>]*>\\s*Public pricing\\s*<\\/h1>/i.test(PAGE_HTML), 'keep the heading');")])

hero("html-script-blocking-render",
     html=doc('  <script src="analytics.js"></script>\n  <script src="app.js"></script>\n', '  <h1>Dashboard</h1>\n', "Dash"),
     ref=doc('  <script src="analytics.js" async></script>\n  <script src="app.js" defer></script>\n', '  <h1>Dashboard</h1>\n', "Dash"),
     instr='Two scripts in <head> block rendering. Make both non-blocking: defer for app.js (needs the DOM, keeps order) and async or defer for analytics.js. Keep both scripts.',
     vis=[("scripts are non-blocking", "const ss=PAGE_HTML.match(/<script\\b[^>]*\\ssrc\\s*=[^>]*>/gi)||[]; assert(ss.length===2, 'keep both scripts'); assert(ss.every(s=>/\\s(defer|async)(\\s|=|>)/i.test(s)||/type\\s*=\\s*[\"']module[\"']/i.test(s)), 'every external script needs defer or async');")],
     hid=[("app.js is deferred", "assert(/<script[^>]*src\\s*=\\s*[\"']app\\.js[\"'][^>]*\\sdefer|<script[^>]*\\sdefer[^>]*src\\s*=\\s*[\"']app\\.js[\"']/i.test(PAGE_HTML), 'app.js must use defer');")])

hero("html-srcset-missing",
     html=doc("", '  <img src="photo-1200.jpg" alt="City skyline" width="1200" height="800">\n', "Photo"),
     ref=doc("", '  <img src="photo-1200.jpg" srcset="photo-480.jpg 480w, photo-800.jpg 800w, photo-1200.jpg 1200w" sizes="(max-width: 600px) 100vw, 800px" alt="City skyline" width="1200" height="800">\n', "Photo"),
     instr='Phones download the 1200px photo. Add srcset with at least two width candidates (480w, 800w, 1200w) and a sizes attribute so the browser can pick a smaller file.',
     vis=[("srcset with 2+ candidates", "const m=PAGE_HTML.match(/<img[^>]*\\ssrcset\\s*=\\s*[\"']([^\"']+)[\"']/i); assert(m && m[1].split(',').length>=2 && /\\d+w/.test(m[1]), 'srcset needs 2+ width candidates (e.g. a.jpg 480w, b.jpg 800w)');")],
     hid=[("sizes attribute", "assert(/<img[^>]*\\ssizes\\s*=\\s*[\"'][^\"']+[\"']/i.test(PAGE_HTML), 'add sizes');"),
          ("fallback src and alt kept", "assert(/<img[^>]*\\ssrc\\s*=\\s*[\"']photo-1200\\.jpg[\"']/i.test(PAGE_HTML) && /<img[^>]*alt\\s*=\\s*[\"']City skyline[\"']/i.test(PAGE_HTML), 'keep src and alt');")])

hero("html-svg-no-title",
     html=doc("", '  <svg role="img" viewBox="0 0 20 20" width="40" height="40"><circle cx="10" cy="10" r="8"/></svg>\n', "Icon"),
     ref=doc("", '  <svg role="img" viewBox="0 0 20 20" width="40" height="40"><title>Status: online</title><circle cx="10" cy="10" r="8"/></svg>\n', "Icon"),
     instr='The inline SVG icon has no accessible name. Add a <title> element with a short description as the first child of the <svg>.',
     vis=[("svg has a title", "assert(/<svg\\b[^>]*>\\s*<title[^>]*>\\s*[^<\\s][^<]*<\\/title>/i.test(PAGE_HTML), 'put a non-empty <title> first inside the <svg>');")],
     hid=[("svg kept as image", "assert(/<svg[^>]*role\\s*=\\s*[\"']img[\"']/i.test(PAGE_HTML) && /<circle/i.test(PAGE_HTML), 'keep role=img and the circle');")])

hero("html-table-layout",
     html=doc("", '  <table>\n    <tr>\n      <td>Home | About | Contact</td>\n      <td>Welcome to the site.</td>\n    </tr>\n  </table>\n', "Layout"),
     ref=doc('  <link rel="stylesheet" href="styles.css">\n', '  <div class="layout">\n    <nav>Home | About | Contact</nav>\n    <main>Welcome to the site.</main>\n  </div>\n', "Layout"),
     css=CSS, ref_css=CSS + ".layout { display: grid; grid-template-columns: 12rem 1fr; }\n",
     instr='The page layout is built with a <table>. Replace it with semantic <nav> and <main> elements laid out with CSS grid or flexbox in styles.css. Keep both pieces of text.',
     vis=[("no layout table", "assert(!/<table[\\s>]/i.test(PAGE_HTML), 'layout table still present');")],
     hid=[("semantic nav and main", "assert(/<nav[\\s>]/i.test(PAGE_HTML) && /<main[\\s>]/i.test(PAGE_HTML), 'use <nav> and <main>');"),
          ("layout in CSS", "assert(/display\\s*:\\s*(grid|flex)/i.test(PAGE_CSS), 'lay out with display: grid or flex in styles.css');"),
          ("text kept", "assert(/Home \\| About \\| Contact/.test(PAGE_HTML) && /Welcome to the site\\./.test(PAGE_HTML), 'keep the text');")])

hero("html-table-no-headers",
     html=doc("", '  <table>\n    <tr><td>Item</td><td>Qty</td></tr>\n    <tr><td>Apple</td><td>3</td></tr>\n  </table>\n', "Stock"),
     ref=doc("", '  <table>\n    <thead><tr><th scope="col">Item</th><th scope="col">Qty</th></tr></thead>\n    <tbody><tr><td>Apple</td><td>3</td></tr></tbody>\n  </table>\n', "Stock"),
     instr='The data table has no header cells. Make the first row <th scope="col"> cells (Item, Qty) so assistive tech can associate data with headers. Keep the Apple row.',
     vis=[("header cells with scope", "const th=PAGE_HTML.match(/<th\\b[^>]*scope\\s*=\\s*[\"']col[\"'][^>]*>/gi)||[]; assert(th.length>=2, 'need two <th scope=\"col\"> cells');")],
     hid=[("header text kept", "assert(/<th[^>]*>\\s*Item\\s*<\\/th>/i.test(PAGE_HTML) && /<th[^>]*>\\s*Qty\\s*<\\/th>/i.test(PAGE_HTML), 'headers must be Item and Qty');"),
          ("data row kept", "assert(/<td[^>]*>\\s*Apple\\s*<\\/td>\\s*<td[^>]*>\\s*3\\s*<\\/td>/i.test(PAGE_HTML), 'keep the Apple row');")])

hero("html-target-blank-noopener",
     html=doc("", '  <a href="https://example.org/a" target="_blank">Partner A</a>\n  <a href="https://example.org/b" target="_blank">Partner B</a>\n', "Partners"),
     ref=doc("", '  <a href="https://example.org/a" target="_blank" rel="noopener noreferrer">Partner A</a>\n  <a href="https://example.org/b" target="_blank" rel="noopener noreferrer">Partner B</a>\n', "Partners"),
     instr='External links open in a new tab without rel="noopener", so the new page can control window.opener (tabnabbing). Add rel="noopener noreferrer" to every target="_blank" link.',
     vis=[("every _blank link has noopener", "const as=(PAGE_HTML.match(/<a\\b[^>]*target\\s*=\\s*[\"']_blank[\"'][^>]*>/gi)||[]); assert(as.length===2, 'keep both external links'); assert(as.every(a=>/rel\\s*=\\s*[\"'][^\"']*noopener/i.test(a)), 'every target=_blank link needs rel=noopener');")],
     hid=[("noreferrer too", "const as=(PAGE_HTML.match(/<a\\b[^>]*target\\s*=\\s*[\"']_blank[\"'][^>]*>/gi)||[]); assert(as.length===2 && as.every(a=>/rel\\s*=\\s*[\"'][^\"']*noreferrer/i.test(a)), 'add noreferrer as well');")])

hero("html-unclosed-tags",
     html=doc("", '  <div class="card">\n    <h2>Title\n    <p>First paragraph\n    <p>Second paragraph\n    <ul><li>One<li>Two</ul>\n', "Card"),
     ref=doc("", '  <div class="card">\n    <h2>Title</h2>\n    <p>First paragraph</p>\n    <p>Second paragraph</p>\n    <ul><li>One</li><li>Two</li></ul>\n  </div>\n', "Card"),
     instr='Several elements are never closed (div, h2, p, li), so the layout bleeds into following content. Close every opened div, h2, p, ul and li. Keep the content.',
     vis=[("tags are balanced", "const bal=(t)=>[(PAGE_HTML.match(new RegExp('<'+t+'(?=[\\\\s>])','gi'))||[]).length,(PAGE_HTML.match(new RegExp('</'+t+'>','gi'))||[]).length]; for(const t of ['div','h2','p','ul','li']){ const [o,c]=bal(t); assert(o===c && o>0, '<'+t+'> opened '+o+' times but closed '+c+' times'); }")],
     hid=[("content kept", "assert(/Title/.test(PAGE_HTML) && /First paragraph/.test(PAGE_HTML) && /Second paragraph/.test(PAGE_HTML) && /One/.test(PAGE_HTML) && /Two/.test(PAGE_HTML), 'keep all the text');")])

hero("html-viewport-user-scalable",
     html=doc('  <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">\n', '  <h1>Read me</h1>\n', "Zoom"),
     ref=doc('  <meta name="viewport" content="width=device-width, initial-scale=1">\n', '  <h1>Read me</h1>\n', "Zoom"),
     instr='The viewport meta disables pinch-zoom (user-scalable=no, maximum-scale=1), which blocks low-vision users. Remove those restrictions but keep width=device-width.',
     vis=[("zoom not disabled", "assert(!/user-scalable\\s*=\\s*(no|0)/i.test(PAGE_HTML), 'user-scalable=no still present');")],
     hid=[("no maximum-scale cap", "assert(!/maximum-scale\\s*=\\s*1(\\.0)?\\b/i.test(PAGE_HTML), 'maximum-scale=1 still present');"),
          ("viewport still there", "assert(/<meta[^>]*name\\s*=\\s*[\"']viewport[\"'][^>]*width\\s*=\\s*device-width/i.test(PAGE_HTML), 'keep a viewport with width=device-width');")])

# heroes that keep their existing (already topical) spec: only a reference is needed
KEEP = {
    "html-broken-doctype": '<!DOCTYPE html>\n<html lang="en"><head><title>Lab</title></head><body><h1>Hi</h1></body></html>\n',
    "html-broken-relative-links": '<!DOCTYPE html><html lang="en"><head><title>L</title></head><body><a href="/">Home</a></body></html>\n',
    "html-canonical-missing": '<!DOCTYPE html><html lang="en"><head><title>C</title><link rel="canonical" href="https://example.com/"></head><body></body></html>\n',
    "html-duplicate-title": '<!DOCTYPE html><html lang="en"><head><title>Dup</title></head><body></body></html>\n',
    "html-missing-charset": '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>C</title></head><body></body></html>\n',
}
# infrastructure labs that are not HTML-authoring tasks: retired, no reference needed
RETIRE = {
    "deploy-html-site-do": "The title is a DigitalOcean static-site deployment task, but the lab is an HTML-markup IDE exercise ('wrap the page in <main>') that never touches deployment.",
    "sim-html-nginx-root": "The title is an Nginx document-root fix, but the lab is an HTML-markup IDE exercise ('wrap the page in <main>') with no Nginx involved.",
}


def reference_for(slug: str, spec: dict, base: dict):
    m = _TOPIC.match(slug)
    if m and m.group(1) in ACADEMY:
        return dict(ACADEMY[m.group(1)])
    if slug in H:
        h = H[slug]
        out = {"index.html": h["ref"]}
        if h["ref_css"]:
            out["styles.css"] = h["ref_css"]
        return out
    if slug in KEEP:
        return {"index.html": KEEP[slug]}
    return None
