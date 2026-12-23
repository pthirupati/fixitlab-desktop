from django.urls import path

from . import views

urlpatterns = [
    path("status/", views.DesktopStatusView.as_view(), name="desktop-status"),
    path("probe/", views.DesktopProbeView.as_view(), name="desktop-probe"),
    path("setup/", views.DesktopSetupView.as_view(), name="desktop-setup"),
    path("session/", views.DesktopSessionView.as_view(), name="desktop-session"),
    path("ollama/status/", views.OllamaStatusView.as_view(), name="desktop-ollama-status"),
    path("ollama/install/", views.OllamaInstallView.as_view(), name="desktop-ollama-install"),
    path("ollama/start/", views.OllamaStartView.as_view(), name="desktop-ollama-start"),
    path("ollama/pull/", views.OllamaPullView.as_view(), name="desktop-ollama-pull"),
    path("jobs/<str:job_id>/", views.JobView.as_view(), name="desktop-job"),
    path("updates/", views.UpdateCheckView.as_view(), name="desktop-updates"),
    path("updates/install-pack/", views.UpdateInstallPackView.as_view(), name="desktop-update-pack"),
    path("connectivity/", views.ConnectivityView.as_view(), name="desktop-connectivity"),
    path("updates/download-app/", views.AppDownloadView.as_view(), name="desktop-app-download"),
    path("updates/open-installer/", views.OpenInstallerView.as_view(), name="desktop-open-installer"),
    path("diagnostics/", views.DiagnosticsView.as_view(), name="desktop-diagnostics"),
    path("backup/", views.BackupView.as_view(), name="desktop-backup"),
    path("catalog/", views.CatalogRefreshView.as_view(), name="desktop-catalog"),
]
