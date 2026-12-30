"""HTML: two more lessons at every level."""
from __future__ import annotations

from ._kit import write
from .rest_dev_kit import edit, has, lab, sh

_H = "HTML"


def _page(slug, level, title, summary, idea, words, flow, parts, fails, real, html, look, look_how, first, second, ask, name="index.html"):
    """A page lesson: read it, make two graded changes, review.  Each change is
    (title, say, patterns, why, lacks, solution, hint)."""
    steps = [sh("read", "Read the page", look, f"cat {name}", look_how)]
    for sid, (head, say, patterns, why, lacks, solution, hint) in zip(("first", "second"), (first, second)):
        steps.append(edit(sid, head, say, has(name, *patterns, why=why, lacks=lacks), solution, [hint]))
    steps.append(sh("review", "Review", "Read the finished page.", f"grep -n '<' {name}", "Check every line you changed."))
    return lab(_H, level, slug, title, summary, idea, words, flow, parts, fails, real, steps, ask, files={name: html})


LESSONS = (
    _page("html-document-skeleton", "beginner", "A page the browser has to guess about", "Add the doctype, language and title.",
          ("A few lines at the top tell the browser how to read the page and what it is called.",
           "A letter with no language, date or subject.",
           "Without them browsers fall back to old rules and tabs have no name."),
          "doctype=declares modern HTML; lang=language of the content; charset=how text is encoded; title=name of the tab",
          "doctype > html lang > head > body",
          ["doctype | standards mode | odd layout", "lang | screen readers pronounce correctly | wrong voice", "title | names the tab | an address for a name"],
          ["Layout differs between browsers | no doctype | add it", "Accents show as symbols | no charset | UTF-8", "Tab shows the file name | no title | add one"],
          "Every template should start from a correct skeleton.",
          "<html>\n<head>\n</head>\n<body>\n  <h1>Server status</h1>\n</body>\n</html>\n", "What is missing above and inside head?", "No doctype, language, charset or title.",
          ("Declare the document", "Add <!doctype html> as the first line and lang=\"en\" on html.", (r"\A<!doctype html>", r'<html lang="en">'), "Start with <!doctype html> and use <html lang=\"en\">.", (),
           "sed -i 's/^<html>$/<!doctype html>\\n<html lang=\"en\">/' index.html", "The doctype goes before the html element."),
          ("Describe it", "Add a UTF-8 charset and the title Server status inside head.", (r'<meta charset="utf-8">', r"<title>Server status</title>"), "head needs the charset meta and the title.", (),
           "sed -i 's|^<head>$|<head>\\n  <meta charset=\"utf-8\">\\n  <title>Server status</title>|' index.html", "Both go inside head."),
          ("What does lang help with?", "Pronunciation and translation", ["Speed", "Security", "Caching"], "Assistive technology relies on it.")),

    _page("html-links-and-images", "beginner", "Images and links that say nothing", "Give images alternative text and links a meaning.",
          ("alt describes a picture for people who cannot see it. Link text should say where it goes.",
           "Signposts that say 'here' help nobody.",
           "Screen reader users navigate by lists of links."),
          "alt=text in place of an image; anchor=the a element; href=link target; accessible name=what is read aloud",
          "img with alt > link with meaning > everyone can use it",
          ["alt | describes images | the file name is read out", "link text | states the destination | 'click here' repeated", "href | where to go | dead link"],
          ["Screen reader reads a file name | missing alt | add one", "Many 'click here' links | vague text | name the target", "Decoration announced | alt missing | alt empty"],
          "Purely decorative images take alt=\"\", so screen readers skip them.",
          "<body>\n  <img src=\"rack.png\">\n  <p>For the on-call rota <a href=\"/rota\">click here</a>.</p>\n</body>\n", "What would be read aloud?", "A file name, then 'click here'.",
          ("Describe the picture", "Add alt=\"Rack of servers\".", (r'<img src="rack\.png" alt="Rack of servers">',), "Add the alt attribute to the image.", (),
           "sed -i 's/<img src=\"rack.png\">/<img src=\"rack.png\" alt=\"Rack of servers\">/' index.html", "alt is an attribute of img."),
          ("Name the link", "The link text should be On-call rota.", (r'<a href="/rota">On-call rota</a>',), "Make the link text On-call rota.", (r"click here",),
           "sed -i 's|For the on-call rota <a href=\"/rota\">click here</a>.|See the <a href=\"/rota\">On-call rota</a>.|' index.html", "Rewrite the sentence around the link."),
          ("Good link text is...", "The destination, readable on its own", ["click here", "The full address", "An icon only"], "It must make sense out of context.")),

    _page("html-semantic-landmarks", "intermediate", "A page made only of div", "Use elements that say what each region is.",
          ("header, nav, main and footer name the parts of a page.",
           "Rooms with signs on the doors instead of identical grey doors.",
           "Keyboard and screen reader users jump between landmarks."),
          "semantic=the element conveys meaning; landmark=a region that can be jumped to; main=the primary content; nav=navigation links",
          "header > nav > main > footer",
          ["nav | the menu | cannot be skipped to", "main | the content | no way past the menu", "footer | closing information | mixed with content"],
          ["No landmarks listed | only div elements | use semantic ones", "Two main elements | copied template | keep one", "Styling lost | CSS targets div | update selectors"],
          "A div is still right when a box has no meaning.",
          "<body>\n  <div class=\"nav\"><a href=\"/\">Home</a></div>\n  <div class=\"main\"><h1>Runbooks</h1></div>\n</body>\n", "Which elements carry meaning?", "None.",
          ("Mark the navigation", "Turn the nav div into a nav element.", (r'^\s*<nav><a href="/">Home</a></nav>$',), "Use <nav>...</nav> for the menu.", (),
           "sed -i 's|<div class=\"nav\"><a href=\"/\">Home</a></div>|<nav><a href=\"/\">Home</a></nav>|' index.html", "Replace both the opening and closing tag."),
          ("Mark the content", "Turn the content div into main.", (r"<main><h1>Runbooks</h1></main>",), "Use <main> for the content.", (r"<div",),
           "sed -i 's|<div class=\"main\"><h1>Runbooks</h1></div>|<main><h1>Runbooks</h1></main>|' index.html", "There is one main per page."),
          ("How many main elements should a page show?", "One", ["Two", "One per section", "None"], "It identifies the primary content.")),

    _page("html-data-tables", "intermediate", "A table a screen reader cannot follow", "Add a caption and header cells.",
          ("Header cells tell which column a value belongs to, and a caption says what the table is.",
           "A spreadsheet printed without its top row.",
           "Without headers a number is read with no context."),
          "th=header cell; scope=what a header applies to; caption=title of the table; thead=group of header rows",
          "caption > thead th > tbody td",
          ["caption | names the table | unknown numbers", "th scope | links header to cells | values without context", "thead | separates headings | treated as data"],
          ["Cells read as bare values | td used for headings | use th", "Which table is this | no caption | add one", "Header not announced | no scope | scope col"],
          "Use tables for data, never for page layout.",
          "<table>\n  <tr><td>Host</td><td>Uptime</td></tr>\n  <tr><td>web01</td><td>12d</td></tr>\n</table>\n", "Which row is the heading?", "Nothing marks it.",
          ("Add header cells", "Make Host and Uptime th elements with scope=\"col\".", (r'<th scope="col">Host</th><th scope="col">Uptime</th>',), "The first row should use th with scope col.", (),
           "sed -i 's|<tr><td>Host</td><td>Uptime</td></tr>|<tr><th scope=\"col\">Host</th><th scope=\"col\">Uptime</th></tr>|' index.html", "Only the heading row changes."),
          ("Name the table", "Add a caption Host uptime.", (r"<caption>Host uptime</caption>",), "Add <caption>Host uptime</caption> after <table>.", (),
           "sed -i 's|^<table>$|<table>\\n  <caption>Host uptime</caption>|' index.html", "The caption is the first child of table."),
          ("What does scope=col say?", "The header applies to its column", ["It spans columns", "It is sortable", "It is hidden"], "That links header and cells.")),

    _page("html-responsive-viewport", "advanced", "Tiny text on a phone", "Set the viewport and serve a smaller image.",
          ("The viewport line tells a phone to use its own width. srcset offers several image sizes.",
           "Printing a poster on a postcard without resizing.",
           "Most visitors may be on a narrow screen."),
          "viewport=the visible area; srcset=list of image files; sizes=how wide the image is shown; intrinsic size=width and height of the file",
          "meta viewport > layout fits > srcset picks file",
          ["viewport | real device width | zoomed-out page", "srcset | right file for the screen | large downloads", "width and height | reserve space | content jumps"],
          ["Text unreadably small | no viewport | add it", "Slow on mobile | one huge image | srcset", "Layout shifts | no dimensions | set width and height"],
          "Never disable zoom in the viewport line.",
          "<head>\n  <title>Status</title>\n</head>\n<body>\n  <img src=\"map-1600.png\" alt=\"Site map\">\n</body>\n", "What width will a phone assume?", "A desktop width.",
          ("Set the viewport", "Add the viewport meta with width=device-width, initial-scale=1.", (r'<meta name="viewport" content="width=device-width, initial-scale=1">',), "Add the viewport meta in head.", (r"user-scalable=no",),
           "sed -i 's|^<head>$|<head>\\n  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">|' index.html", "It goes in head."),
          ("Offer a smaller file", "Add srcset with map-800.png 800w and map-1600.png 1600w, sizes 100vw, and width 1600 height 900.",
           (r'srcset="map-800\.png 800w, map-1600\.png 1600w"', r'sizes="100vw"', r'width="1600" height="900"'), "Add srcset, sizes, width and height to the image.", (),
           "sed -i 's|alt=\"Site map\">|alt=\"Site map\" srcset=\"map-800.png 800w, map-1600.png 1600w\" sizes=\"100vw\" width=\"1600\" height=\"900\">|' index.html", "The browser picks from srcset."),
          ("What does 800w mean in srcset?", "The file is 800 pixels wide", ["Shown at 800px", "800 kilobytes", "800 milliseconds"], "The browser chooses using it.")),

    _page("html-keyboard-and-aria", "advanced", "A button the keyboard cannot reach", "Use real controls and label icon buttons.",
          ("A real button can be focused and pressed with the keyboard. A clickable div cannot.",
           "A door with no handle on one side.",
           "Some users never touch a mouse."),
          "focus=which element receives keys; button=native control; aria-label=name for an element with no text; tab order=sequence of focus",
          "Tab > button focused > Enter > action",
          ["button | focusable and pressable | mouse only", "aria-label | names an icon | read as nothing", "type=button | no accidental submit | form is sent"],
          ["Tab skips the control | it is a div | use button", "Read as 'button' only | icon with no name | aria-label", "Page reloads on click | default type submit | type=button"],
          "Prefer a native element to adding roles to a div.",
          "<body>\n  <div class=\"btn\" onclick=\"refresh()\">&#8635;</div>\n</body>\n", "Can you Tab to it?", "No.",
          ("Use a button", "Make it a button with type=\"button\".", (r'<button type="button" class="btn" onclick="refresh\(\)"', r"</button>"), "Use <button type=\"button\" ...>.", (r"<div",),
           "sed -i 's|<div class=\"btn\" onclick=\"refresh()\">\\(.*\\)</div>|<button type=\"button\" class=\"btn\" onclick=\"refresh()\">\\1</button>|' index.html", "Change both tags."),
          ("Give it a name", "Add aria-label=\"Refresh\".", (r'aria-label="Refresh"',), "Add aria-label=\"Refresh\" to the button.", (),
           "sed -i 's|onclick=\"refresh()\">|onclick=\"refresh()\" aria-label=\"Refresh\">|' index.html", "Icons need words."),
          ("Why is a native button better than a clickable div?", "Keyboard and role support are built in", ["It is smaller", "It is styled", "It is faster"], "You get behaviour for free.")),

    _page("html-third-party-integrity", "production", "A script from someone else's server", "Pin a third-party script and protect new tabs.",
          ("integrity lets the browser refuse a file that has changed. rel=noopener stops a new tab controlling yours.",
           "Checking the seal on a delivery before using it.",
           "A compromised content network would run its code on your page."),
          "subresource integrity=a hash the file must match; crossorigin=needed to check it; noopener=no access to the opening page; CDN=shared file host",
          "page > fetch script > hash matches? > run",
          ["integrity | rejects changed files | altered code runs", "version pin | a known file | silent upgrades", "noopener | cuts the link back | tab hijacking"],
          ["Script blocked after upgrade | hash is old | update the hash", "Integrity ignored | missing crossorigin | add it", "Opener page redirected | target blank | rel noopener"],
          "Hosting the file yourself removes the dependency altogether.",
          "<head>\n  <script src=\"https://cdn.example/chart@latest.js\"></script>\n</head>\n<body>\n  <a href=\"https://vendor.example\" target=\"_blank\">Vendor</a>\n</body>\n",
          "Which version will run next week?", "Whatever 'latest' means then.",
          ("Pin and verify", "Use chart@4.4.1.js with integrity=\"sha384-REPLACEWITHFILEHASH\" and crossorigin=\"anonymous\".",
           (r"chart@4\.4\.1\.js", r'integrity="sha384-[^"]+"', r'crossorigin="anonymous"'), "Pin the version and add integrity and crossorigin.", (r"@latest",),
           "sed -i 's|chart@latest.js\">|chart@4.4.1.js\" integrity=\"sha384-REPLACEWITHFILEHASH\" crossorigin=\"anonymous\">|' index.html", "The hash comes from the exact file."),
          ("Protect the new tab", "Add rel=\"noopener noreferrer\" to the link.", (r'target="_blank" rel="noopener noreferrer"',), "Add rel to the link that opens a new tab.", (),
           "sed -i 's|target=\"_blank\"|target=\"_blank\" rel=\"noopener noreferrer\"|' index.html", "Put it after target."),
          ("What happens if the file no longer matches its hash?", "The browser refuses to run it", ["It runs with a warning", "It is cached", "The page reloads"], "That is the protection.")),

    _page("html-maintenance-page", "production", "A maintenance page that search engines keep", "Make a self-contained page that is not indexed.",
          ("A page shown during an outage must not depend on the thing that is down, nor be saved as your site.",
           "A 'closed for repairs' sign, not a new shop front.",
           "An outage page that loads assets from the broken server shows nothing."),
          "noindex=ask search engines not to list it; inline=inside the same file; refresh=reload after a delay; 503=status the server should send with it",
          "server 503 > this page > no external files > retry",
          ["noindex | keeps it out of search | listed as your home page", "inline style | works alone | unstyled", "refresh | returns users | stale page"],
          ["Unstyled during outage | CSS on the broken server | inline it", "Search shows Maintenance | indexed | noindex and 503", "Users stay on it | no retry | refresh"],
          "The status code matters as much as the page: serve it with 503.",
          "<!doctype html>\n<html lang=\"en\">\n<head>\n  <title>Maintenance</title>\n  <link rel=\"stylesheet\" href=\"/assets/site.css\">\n</head>\n<body>\n  <h1>Back soon</h1>\n</body>\n</html>\n",
          "What does this page depend on?", "A stylesheet on the server that is down.",
          ("Stand alone", "Replace the linked stylesheet with an inline style element.", (r"<style>body \{ font-family: sans-serif; \}</style>",), "Use <style>body { font-family: sans-serif; }</style>.", (r"<link",),
           "sed -i 's|<link rel=\"stylesheet\" href=\"/assets/site.css\">|<style>body { font-family: sans-serif; }</style>|' index.html", "No external files."),
          ("Keep it out of search", "Add robots noindex and a refresh every 60 seconds.", (r'<meta name="robots" content="noindex">', r'<meta http-equiv="refresh" content="60">'), "Add the robots and refresh meta elements.", (),
           "sed -i 's|<title>Maintenance</title>|<title>Maintenance</title>\\n  <meta name=\"robots\" content=\"noindex\">\\n  <meta http-equiv=\"refresh\" content=\"60\">|' index.html", "Both are meta elements."),
          ("Which status should the server send with it?", "503", ["200", "404", "301"], "It says the outage is temporary.")),
)

ANSWER_ONLY: tuple = ()
