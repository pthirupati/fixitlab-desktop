"""Serve the built React app from the local backend (replaces the nginx gateway)."""
from __future__ import annotations

import mimetypes
import posixpath
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse
from django.views.static import serve

mimetypes.add_type("application/wasm", ".wasm")
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("text/javascript", ".mjs")

NO_CACHE = "no-cache, no-store, must-revalidate"


def dist_dir() -> Path:
    return Path(getattr(settings, "FRONTEND_DIST_DIR", ""))


def serve_spa(request, path: str = ""):
    root = dist_dir()
    if not root.is_dir() or not (root / "index.html").is_file():
        return HttpResponse(
            "FixItLab's interface is missing from this build (frontend/dist-desktop). "
            "Run `npm run build:desktop` in frontend/.", status=503, content_type="text/plain")

    clean = posixpath.normpath(path).lstrip("/") if path else ""
    has_ext = bool(posixpath.splitext(clean)[1])
    if clean and has_ext:
        try:
            resp = serve(request, clean, document_root=str(root))
        except Http404:
            # A missing *file* must stay a 404: returning index.html for a stale chunk
            # makes the browser parse HTML as JS and hides the real problem.
            raise
        # Hashed build assets never change; everything else must revalidate.
        resp["Cache-Control"] = ("public, max-age=31536000, immutable"
                                 if clean.startswith("assets/") else "no-cache")
        if clean.startswith("pyodide/"):
            # Python runs in a frame with no origin of its own (utils/ide/isolatedRunner.js), so reading the
            # runtime is a cross-origin request to the browser. These are public files of the app itself.
            resp["Access-Control-Allow-Origin"] = "*"
        return resp

    # Client-side route (/dashboard, /lab/123, ...): hand back the app shell.
    resp = serve(request, "index.html", document_root=str(root))
    resp["Cache-Control"] = NO_CACHE
    return resp
