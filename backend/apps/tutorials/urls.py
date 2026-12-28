from django.urls import path

from .lesson_views import (
    LessonCheckView,
    LessonDetailView,
    LessonListView,
    LessonQuizView,
    LessonResetView,
    LessonRunView,
)
from .views import (
    TutorialContinueView,
    TutorialCurriculumView,
    TutorialDetailView,
    TutorialListView,
    TutorialProgressListView,
    TutorialProgressUpdateView,
    TutorialQuizGradeView,
)

urlpatterns = [
    path("", TutorialListView.as_view(), name="tutorial-list"),
    path("curriculum/", TutorialCurriculumView.as_view(), name="tutorial-curriculum"),
    path("progress/", TutorialProgressListView.as_view(), name="tutorial-progress-list"),
    path("progress/continue/", TutorialContinueView.as_view(), name="tutorial-progress-continue"),
    path("lessons/", LessonListView.as_view(), name="lesson-list"),
    path("lessons/<slug:slug>/", LessonDetailView.as_view(), name="lesson-detail"),
    path("lessons/<slug:slug>/run/", LessonRunView.as_view(), name="lesson-run"),
    path("lessons/<slug:slug>/check/", LessonCheckView.as_view(), name="lesson-check"),
    path("lessons/<slug:slug>/quiz/", LessonQuizView.as_view(), name="lesson-quiz"),
    path("lessons/<slug:slug>/reset/", LessonResetView.as_view(), name="lesson-reset"),
    path("<slug:slug>/progress/", TutorialProgressUpdateView.as_view(), name="tutorial-progress-update"),
    path("<slug:slug>/quiz/", TutorialQuizGradeView.as_view(), name="tutorial-quiz-grade"),
    path("<slug:slug>/", TutorialDetailView.as_view(), name="tutorial-detail"),
]
