from django.urls import path

from . import views

urlpatterns = [
    path("status/", views.DesktopStatusView.as_view(), name="desktop-status"),
    path("started/", views.StartedView.as_view(), name="desktop-started"),
    path("probe/", views.DesktopProbeView.as_view(), name="desktop-probe"),
    path("setup/", views.DesktopSetupView.as_view(), name="desktop-setup"),
    path("session/", views.DesktopSessionView.as_view(), name="desktop-session"),
    path("ollama/status/", views.OllamaStatusView.as_view(), name="desktop-ollama-status"),
    path("ollama/install/", views.OllamaInstallView.as_view(), name="desktop-ollama-install"),
    path("ollama/start/", views.OllamaStartView.as_view(), name="desktop-ollama-start"),
    path("ollama/pull/", views.OllamaPullView.as_view(), name="desktop-ollama-pull"),
    path("downloads/", views.DownloadsView.as_view(), name="desktop-downloads"),
    path("jobs/<str:job_id>/", views.JobView.as_view(), name="desktop-job"),
    path("jobs/<str:job_id>/cancel/", views.JobCancelView.as_view(), name="desktop-job-cancel"),
    path("updates/", views.UpdateCheckView.as_view(), name="desktop-updates"),
    path("updates/install-pack/", views.UpdateInstallPackView.as_view(), name="desktop-update-pack"),
    path("connectivity/", views.ConnectivityView.as_view(), name="desktop-connectivity"),
    path("updates/download-app/", views.AppDownloadView.as_view(), name="desktop-app-download"),
    path("updates/open-installer/", views.OpenInstallerView.as_view(), name="desktop-open-installer"),
    path("diagnostics/", views.DiagnosticsView.as_view(), name="desktop-diagnostics"),
    path("backup/", views.BackupView.as_view(), name="desktop-backup"),
    path("backups/", views.BackupsView.as_view(), name="desktop-backups"),
    path("catalog/", views.CatalogRefreshView.as_view(), name="desktop-catalog"),
    path("erase/", views.EraseView.as_view(), name="desktop-erase"),
    path("shutdown/", views.ShutdownView.as_view(), name="desktop-shutdown"),
    path("ui-state/", views.UiStateView.as_view(), name="desktop-ui-state"),
    path("workspaces/", views.WorkspacesView.as_view(), name="desktop-workspaces"),
    path("workspaces/<str:ws_id>/", views.WorkspaceView.as_view(), name="desktop-workspace"),
    path("workspaces/<str:ws_id>/open/", views.WorkspaceOpenView.as_view(), name="desktop-workspace-open"),
    path("workspaces/<str:ws_id>/export-lab/", views.WorkspaceExportView.as_view(), name="desktop-workspace-export"),
]
