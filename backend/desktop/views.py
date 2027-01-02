"""Desktop-only endpoints: local session, system probe, wizard settings."""
from __future__ import annotations

import threading
from pathlib import Path

from django.conf import settings
from django.db import DataError, IntegrityError
from django.http import FileResponse
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import (
    auto_backup, backup, components, config_store, content_packs, diagnostics, downloads, erase, jobs, lifecycle, ollama, question_packs, recovery,
    self_update, storage, ui_state, updater, version_report, workspaces,
)
from .local_user import ensure_local_user
from .runtime import resolve_lab_runtime
from .system_probe import probe

_LOOPBACK = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
APP_VERSION = getattr(settings, "FIXITLAB_APP_VERSION", "0.0.0")


def _is_loopback(request) -> bool:
    # REMOTE_ADDR only. X-Forwarded-For is client-controlled and must not be trusted here.
    return request.META.get("REMOTE_ADDR", "") in _LOOPBACK


class _LoopbackOnly(APIView):
    """Every desktop endpoint refuses non-local callers, even if the port is exposed."""
    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes: list = []

    def initial(self, request, *args, **kwargs):
        # Block drive-by requests from other websites open in the user's browser: a browser
        # always labels those cross-site, and sends an Origin that is not this app's own host.
        origin = request.META.get("HTTP_ORIGIN", "")
        if request.META.get("HTTP_SEC_FETCH_SITE", "") == "cross-site" or (
            origin and origin.split("://", 1)[-1] != request.get_host()
        ):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("Cross-site requests are not allowed.")
        if not _is_loopback(request):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("Desktop endpoints are only available from this machine.")
        return super().initial(request, *args, **kwargs)


class DesktopStatusView(_LoopbackOnly):
    """GET /api/desktop/status/: cheap, no probing. Used by the shell's splash screen."""

    def get(self, request):
        cfg = config_store.load()
        return Response({
            "app": "fixitlab-desktop",
            "version": APP_VERSION,
            "desktop_mode": True,
            "setup_complete": cfg["setup_complete"],
            "lab_runtime": resolve_lab_runtime(),
            "data_dir": str(settings.DATA_DIR),
        })


class StartedView(_LoopbackOnly):
    """POST: the window has drawn the app. Only this, with a database read, means "the new version works":
    an update helper is waiting for it, and puts the old version back if it never comes."""

    started_marked = False

    def post(self, request):
        ensure_local_user()
        if not StartedView.started_marked:
            try:
                self_update.mark_started()
                StartedView.started_marked = True
                threading.Thread(target=self_update.auto_update_on_start, daemon=True, name="fxl-auto-update").start()
            except OSError:
                pass
        return Response(status=status.HTTP_204_NO_CONTENT)


class DesktopProbeView(_LoopbackOnly):
    """GET /api/desktop/probe/: hardware + Docker + Ollama scan with recommendations."""

    def get(self, request):
        return Response(probe())


# Keys the UI may change. Internal bookkeeping (installed packs, catalog version)
# is written only by the updater/seeder, never through this endpoint.
USER_SETTABLE = frozenset({"setup_complete", "lab_runtime", "ollama_model", "interview_llm",
                           "version_report", "update_channel", "offer_model_removal",
                           "auto_update", "ai_setup", "change_mode"})


class DesktopSetupView(_LoopbackOnly):
    """GET returns saved wizard choices; POST saves them."""

    def get(self, request):
        return Response(config_store.load())

    def post(self, request):
        if not isinstance(request.data, dict):
            return Response({"error": "JSON object expected"}, status=status.HTTP_400_BAD_REQUEST)
        updates = {k: v for k, v in request.data.items() if k in USER_SETTABLE}
        if updates.get("interview_llm") == "builtin":
            updates["ai_setup"] = ""  # choosing the built-in engine skips a setup still under way
        try:
            cfg = config_store.save(updates)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if updates.get("version_report") == "yes":
            version_report.send_in_background()
        from .runtime import reset_cache

        reset_cache()
        if updates.get("ai_setup") == "pending":
            ollama.request_setup()
        llm = ollama.apply_interview_llm()
        if updates.get("interview_llm") == "builtin":
            job = jobs.latest("ai-setup")
            if job is not None:
                jobs.cancel(job.id)
        return Response({**cfg, "effective_lab_runtime": resolve_lab_runtime(), "interview_llm_active": llm["enabled"]})


def _job_response(job):
    return Response(job.to_dict(), status=status.HTTP_202_ACCEPTED)


class OllamaStatusView(_LoopbackOnly):
    def get(self, request):
        return Response(ollama.status())


class OllamaSetupView(_LoopbackOnly):
    """POST {"model"?}: set up local AI (server and model) in the background; it carries on after a restart."""

    def post(self, request):
        model = str(request.data.get("model", "")).strip() if isinstance(request.data, dict) else ""
        try:
            return _job_response(ollama.request_setup(model))
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class OllamaStartView(_LoopbackOnly):
    def post(self, request):
        ok = ollama.start_server()
        return Response({"running": ok}, status=status.HTTP_200_OK if ok else status.HTTP_503_SERVICE_UNAVAILABLE)


class OllamaPullView(_LoopbackOnly):
    """POST {"model": "qwen2.5:1.5b"}: download a model with progress."""

    def post(self, request):
        model = str(request.data.get("model", "")).strip() if isinstance(request.data, dict) else ""
        if not ollama.valid_model_name(model):
            return Response({"error": "Invalid model name"}, status=status.HTTP_400_BAD_REQUEST)
        return _job_response(jobs.start("ollama-pull", ollama.pull_model, model))


class DownloadsView(_LoopbackOnly):
    """GET: what this app downloaded for interviews (?scope=all adds content packs and installers).
    POST {"ids": [...], "scope"?: "all"}: remove some of it."""

    def get(self, request):
        scope = "all" if request.query_params.get("scope") == "all" else "interviews"
        body = {"items": downloads.items(scope), "ask": config_store.load()["offer_model_removal"]}
        if scope == "all":
            body["kept"] = downloads.KEPT
        return Response(body)

    def post(self, request):
        ids = request.data.get("ids") if isinstance(request.data, dict) else None
        if not (isinstance(ids, list) and 0 < len(ids) <= 50
                and all(isinstance(i, str) and len(i) <= 120 for i in ids)):
            return Response({"error": "ids must be a list of downloads"}, status=status.HTTP_400_BAD_REQUEST)
        scope = "all" if request.data.get("scope") == "all" else "interviews"
        return Response(downloads.remove(ids, scope))


class ComponentsView(_LoopbackOnly):
    """GET: the optional components and their state. POST {"id"}: download and install one."""

    def get(self, request):
        return Response({"components": components.listing()})

    def post(self, request):
        wanted = str(request.data.get("id", "")) if isinstance(request.data, dict) else ""
        try:
            return _job_response(components.request_install(wanted))
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class ComponentFileView(_LoopbackOnly):
    """GET one file of the installed Linux machine, for the emulator in the window."""

    def get(self, request, component_id, name):
        installed = components.folder("linux") if component_id == "linux" else None
        if installed is None or name not in components.LINUX_FILES:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return FileResponse(open(installed / name, "rb"), content_type=components.LINUX_FILES[name])


class StorageView(_LoopbackOnly):
    """GET: what takes room in the data folder. POST {"clear": [ids]}: remove that history."""

    def get(self, request):
        return Response(storage.breakdown())

    def post(self, request):
        ids = request.data.get("clear") if isinstance(request.data, dict) else None
        if not (isinstance(ids, list) and 0 < len(ids) <= 10 and all(isinstance(i, str) for i in ids)):
            return Response({"error": "clear must be a list of history kinds"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            return Response(storage.clear(ids))
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


def _pack_error(exc) -> Response:
    return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class QuestionPacksView(_LoopbackOnly):
    """GET: the installed banks. POST {"pack": {...} | "text": "...", "replace": bool}: save or import one."""

    def get(self, request):
        return Response({"packs": question_packs.listing()})

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        try:
            raw = question_packs.parse(data["text"]) if isinstance(data.get("text"), str) else data.get("pack")
            return Response(question_packs.save(raw, replace=data.get("replace") is True))
        except question_packs.PackError as exc:
            return _pack_error(exc)


class QuestionPackView(_LoopbackOnly):
    """GET: one bank with its answers (the editor and export). DELETE: remove one of the learner's packs."""

    def get(self, request, pack_id):
        pack = question_packs.get(pack_id)
        if pack is None:
            return Response({"error": "No such pack"}, status=status.HTTP_404_NOT_FOUND)
        return Response(pack)

    def delete(self, request, pack_id):
        if not question_packs.delete(pack_id):
            return Response({"error": "No such pack"}, status=status.HTTP_404_NOT_FOUND)
        return Response({"deleted": True})


class QuestionQuizView(_LoopbackOnly):
    """GET ?objective=&size=: questions without answers, and the skill map. POST {"answers": [...]}: grade them."""

    def get(self, request, pack_id):
        try:
            size = int(request.query_params.get("size") or 10)
        except ValueError:
            size = 10
        try:
            return Response({"questions": question_packs.quiz(
                pack_id, objective=str(request.query_params.get("objective") or ""), size=size),
                "skills": question_packs.skill_map(pack_id)})
        except question_packs.PackError as exc:
            return _pack_error(exc)

    def post(self, request, pack_id):
        data = request.data if isinstance(request.data, dict) else {}
        try:
            result = question_packs.grade(pack_id, data.get("answers"))
            return Response({**result, "skills": question_packs.skill_map(pack_id)})
        except question_packs.PackError as exc:
            return _pack_error(exc)


class JobView(_LoopbackOnly):
    def get(self, request, job_id):
        job = jobs.get(job_id)
        if job is None:
            return Response({"error": "Unknown job"}, status=status.HTTP_404_NOT_FOUND)
        return Response(job.to_dict())


def _update_status(res: dict) -> Response:
    self_update.auto_fetch(res)
    job = jobs.latest("app-download")
    return Response({**res, "any_update": updater.any_update_available(res),
                     "failed_version": self_update.failed_version(),
                     "in_place": self_update.install_target() is not None,
                     "downloaded": updater.downloaded_version(),
                     "download_job": job.to_dict() if job and job.state == "running" else None,
                     "auto_update": config_store.load()["auto_update"]})


class UpdateCheckView(_LoopbackOnly):
    """GET: cached status (cheap). POST: force a fresh check against the signed manifest."""

    def get(self, request):
        return _update_status(updater.check(force=False))

    def post(self, request):
        return _update_status(updater.check(force=True))


class JobCancelView(_LoopbackOnly):
    """POST: stop a running download."""

    def post(self, request, job_id):
        job = jobs.cancel(job_id)
        if job is None:
            return Response({"error": "Unknown job"}, status=status.HTTP_404_NOT_FOUND)
        return Response(job.to_dict())


class UpdateInstallPackView(_LoopbackOnly):
    """POST {"id": "core-scenarios"}: download, verify and apply a content pack."""

    def post(self, request):
        pack_id = str(request.data.get("id", "")) if isinstance(request.data, dict) else ""
        if not pack_id:
            return Response({"error": "Pack id required"}, status=status.HTTP_400_BAD_REQUEST)
        return _job_response(jobs.start("pack-install", updater.install_pack, pack_id))


class UpdateRemovePackView(_LoopbackOnly):
    """POST {"id": "core-scenarios"}: undo a content pack, back to the content that came with the app."""

    def post(self, request):
        pack_id = str(request.data.get("id", "")) if isinstance(request.data, dict) else ""
        if pack_id not in config_store.load()["packs"]:
            return Response({"error": "That pack is not installed"}, status=status.HTTP_400_BAD_REQUEST)
        return _job_response(jobs.start("pack-install", content_packs.remove, pack_id))


class ConnectivityView(_LoopbackOnly):
    """GET: is the update service reachable right now? (not just 'a network exists')."""

    def get(self, request):
        return Response(updater.connectivity())


class AppDownloadView(_LoopbackOnly):
    """POST: download + SHA-256-verify an installer for a newer app version. No body means the latest;
    {"version": "1.6.0"} picks an earlier release that is still newer than this one."""

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        version = str(data.get("version") or "")
        if version and not updater.is_newer(version, getattr(settings, "FIXITLAB_APP_VERSION", "0.0.0")):
            return Response({"error": "FixItLab only updates to a newer version."}, status=status.HTTP_400_BAD_REQUEST)
        job = jobs.start("app-download", updater.download_app, version, tag=version)
        if job.tag != version:
            return Response({"error": "Another version is downloading. Cancel that download first."},
                            status=status.HTTP_409_CONFLICT)
        return _job_response(job)


class OpenInstallerView(_LoopbackOnly):
    """POST: install the downloaded update. An installed app replaces itself and restarts;
    otherwise the verified installer is opened for the user to run."""

    def post(self, request):
        try:
            applied = self_update.apply_update()
            if applied:
                return Response(applied)
            return Response({"opened": updater.open_installer()})
        except updater.UpdateError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class CatalogRefreshView(_LoopbackOnly):
    """GET: is the shipped content newer than the local database? POST: re-seed it."""

    def get(self, request):
        from . import seed

        return Response({"needs_refresh": seed.catalog_needs_refresh()})

    def post(self, request):
        from . import seed

        return _job_response(jobs.start("catalog-refresh", seed.refresh_catalog))


class DiagnosticsView(_LoopbackOnly):
    """GET: versions and recent redacted log errors for a support email."""

    def get(self, request):
        return Response(diagnostics.collect(APP_VERSION))


class BackupView(_LoopbackOnly):
    """GET: the learner's progress as a file. POST that file's JSON to merge it back."""

    def get(self, request):
        return Response(backup.export_backup(ensure_local_user(), APP_VERSION))

    def post(self, request):
        try:
            if int(request.META.get("CONTENT_LENGTH") or 0) > backup.MAX_BYTES:
                raise backup.BackupError("The backup file is too large.")
            return Response(backup.restore_backup(ensure_local_user(), request.data))
        except backup.BackupError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except (RecursionError, UnicodeError, IntegrityError, DataError, OverflowError):
            # Absurd nesting, half a UTF-16 pair and the like. The restore is one
            # transaction, so nothing was changed.
            return Response({"error": "The backup file is damaged."}, status=status.HTTP_400_BAD_REQUEST)


class EraseView(_LoopbackOnly):
    """GET: is an erase waiting? POST {"confirm": "ERASE", "workspaces": bool} asks for one at the next
    start; {"cancel": true} takes it back."""

    def get(self, request):
        return Response({"pending": erase.pending(Path(settings.DATA_DIR))})

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        if data.get("cancel"):
            erase.cancel(Path(settings.DATA_DIR))
        elif data.get("confirm") == "ERASE":
            erase.request(Path(settings.DATA_DIR), workspaces=data.get("workspaces") is True)
        else:
            return Response({"error": "Type ERASE to confirm."}, status=status.HTTP_400_BAD_REQUEST)
        return self.get(request)


class BackupsView(_LoopbackOnly):
    """Automatic backup files and copies of the database. POST {"action": ...} to act on them."""

    def get(self, request):
        conf = config_store.load()
        return Response({
            "enabled": conf["auto_backup"], "keep": conf["backup_keep"],
            "folder": conf["backup_folder"], "default_folder": str(auto_backup.default_folder()),
            "files": auto_backup.list_files(), "copies": recovery.list_copies(), "pending": recovery.pending(),
        })

    def post(self, request):
        data = request.data
        action = data.get("action")
        try:
            if action == "settings":
                updates = {k2: data[k1] for k1, k2 in (("enabled", "auto_backup"), ("keep", "backup_keep")) if k1 in data}
                config_store.save(updates)
                if "folder" in data:
                    auto_backup.set_folder(data["folder"])
            elif action == "now":
                if auto_backup.write(ensure_local_user()) is None:
                    raise backup.BackupError("There is no progress to back up yet.")
            elif action == "restore-file":
                return Response(backup.restore_backup(ensure_local_user(), auto_backup.read(data.get("name"))))
            elif action == "restore-copy":
                recovery.request_restore(data.get("name"))
            elif action == "cancel-restore":
                recovery.cancel_restore()
            else:
                raise backup.BackupError("Unknown action.")
        except OSError as exc:
            return Response({"error": f"Could not write the file ({exc.strerror or 'disk error'})."},
                            status=status.HTTP_400_BAD_REQUEST)
        except (ValueError, RecursionError, IntegrityError, DataError, OverflowError) as exc:
            return Response({"error": str(exc)[:300]}, status=status.HTTP_400_BAD_REQUEST)
        return self.get(request)


class ShutdownView(_LoopbackOnly):
    """POST: the app is about to quit; stop what must not outlive it, then the engine itself."""

    def post(self, request):
        stopped = lifecycle.shutdown_cleanup()
        lifecycle.stop_engine_soon()
        return Response({"stopped_labs": stopped})


class UiStateView(_LoopbackOnly):
    """GET/PUT the interface preferences mirrored from the window's storage."""

    def get(self, request):
        return Response(ui_state.load())

    def put(self, request):
        try:
            return Response({"rev": ui_state.save(request.data.get("values"))})
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class _WorkspaceBase(_LoopbackOnly):
    def handle_exception(self, exc):
        if isinstance(exc, workspaces.NotFound):
            return Response({"error": str(exc)}, status=status.HTTP_404_NOT_FOUND)
        if isinstance(exc, workspaces.WorkspaceError):
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if isinstance(exc, OSError):
            return Response({"error": f"Could not use the workspace folder ({exc.strerror or exc.__class__.__name__})"},
                            status=status.HTTP_400_BAD_REQUEST)
        return super().handle_exception(exc)


class WorkspacesView(_WorkspaceBase):
    def get(self, request):
        return Response({"root": str(workspaces.root()), "workspaces": workspaces.listing()})

    def post(self, request):
        made = workspaces.create(request.data.get("name"), request.data.get("notes", ""))
        return Response(made, status=status.HTTP_201_CREATED)


class WorkspaceView(_WorkspaceBase):
    def patch(self, request, ws_id):
        return Response(workspaces.update(ws_id, request.data))

    def delete(self, request, ws_id):
        workspaces.delete(ws_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


class WorkspaceOpenView(_WorkspaceBase):
    def post(self, request, ws_id):
        return Response({"opened": workspaces.open_folder(ws_id)})


class WorkspaceExportView(_WorkspaceBase):
    def post(self, request, ws_id):
        from django.core.exceptions import ValidationError

        from apps.labs.models import LabSession

        try:
            session = LabSession.objects.select_related("scenario__technology").get(
                pk=str(request.data.get("session_id", "")), user=ensure_local_user())
        except (LabSession.DoesNotExist, ValidationError, ValueError) as exc:
            raise workspaces.NotFound("That lab session does not exist") from exc
        return Response(workspaces.export_lab(ws_id, session), status=status.HTTP_201_CREATED)


class DesktopSessionView(_LoopbackOnly):
    """POST /api/desktop/session/: sign the SPA in as the local learner.

    Same response shape as /api/auth/login/ so the frontend auth code is reused
    unchanged. Cookies are not `Secure`: the app is served over http://127.0.0.1.
    """

    def post(self, request):
        from common.security import TokenHelper

        user = ensure_local_user()
        tokens = TokenHelper.create_tokens_with_session(
            user,
            request.META.get("REMOTE_ADDR", ""),
            request.META.get("HTTP_USER_AGENT", ""),
        )
        response = Response({
            "access": tokens["access"],
            "refresh": tokens["refresh"],
            "user": {
                "id": user.id,
                "email": user.email,
                "username": user.username,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "is_staff": user.is_staff,
                "date_joined": user.date_joined.isoformat(),
            },
        })
        opts = {"httponly": True, "secure": False, "samesite": "Lax", "path": "/"}
        response.set_cookie("access_token", tokens["access"], max_age=60 * 15, **opts)
        response.set_cookie("refresh_token", tokens["refresh"], max_age=60 * 60 * 24 * 7, **opts)
        return response
