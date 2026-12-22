from django.urls import path

from . import views

urlpatterns = [
    path("sessions/", views.SessionListView.as_view(), name="acct-sessions"),
    path("sessions/revoke-others/", views.SessionRevokeOthersView.as_view(), name="acct-sessions-revoke-others"),
    path("sessions/<str:sid>/", views.SessionDetailView.as_view(), name="acct-session-detail"),
    path("notes/", views.NoteListView.as_view(), name="acct-notes"),
    path("notes/<str:note_id>/", views.NoteDetailView.as_view(), name="acct-note-detail"),
    path("bookmarks/", views.BookmarkListView.as_view(), name="acct-bookmarks"),
    path("bookmarks/<slug:slug>/", views.BookmarkDetailView.as_view(), name="acct-bookmark-detail"),
    path("preferences/", views.PreferencesView.as_view(), name="acct-prefs"),
    path("preferences/<str:key>/", views.PreferenceDetailView.as_view(), name="acct-pref-detail"),
    path("completions/", views.CompletionListView.as_view(), name="acct-completions"),
    path("summary/", views.SummaryView.as_view(), name="acct-summary"),
    path("entitlements/", views.EntitlementsView.as_view(), name="acct-entitlements"),
    path("security-log/", views.SecurityLogView.as_view(), name="acct-security-log"),
]
