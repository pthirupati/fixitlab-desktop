"""ITSM API routes (mounted at /api/itsm/)."""

from django.urls import path

from .views import (
    ItsmAskBotView,
    ItsmCalendarView,
    ItsmKnowledgeView,
    ItsmSessionChangeView,
    ItsmChangeStepView,
    ItsmChangeView,
    ItsmCompanyIncidentView,
    ItsmCompanyResolveView,
    ItsmCompanyView,
    ItsmFulfilView,
    ItsmMetaView,
    ItsmProblemStepView,
    ItsmProblemView,
    ItsmSubTicketView,
    ItsmTicketDetailView,
    ItsmTransferView,
    ItsmTransitionView,
    ScenarioItsmTicketView,
)

urlpatterns = [
    path("company/", ItsmCompanyView.as_view(), name="itsm-company"),
    path("company/incidents/", ItsmCompanyIncidentView.as_view(), name="itsm-company-incident"),
    path("company/incidents/<uuid:ticket_id>/resolve/", ItsmCompanyResolveView.as_view(), name="itsm-company-resolve"),
    path("tickets/<uuid:ticket_id>/changes/", ItsmChangeView.as_view(), name="itsm-change"),
    path("changes/<uuid:ticket_id>/", ItsmChangeStepView.as_view(), name="itsm-change-step"),
    path("tickets/<uuid:ticket_id>/problems/", ItsmProblemView.as_view(), name="itsm-problem"),
    path("problems/<uuid:ticket_id>/", ItsmProblemStepView.as_view(), name="itsm-problem-step"),
    path("sessions/<uuid:session_id>/change/", ItsmSessionChangeView.as_view(), name="itsm-session-change"),
    path("calendar/", ItsmCalendarView.as_view(), name="itsm-calendar"),
    path("knowledge/", ItsmKnowledgeView.as_view(), name="itsm-knowledge"),
    path("meta/", ItsmMetaView.as_view(), name="itsm-meta"),
    path("scenario/<int:scenario_id>/", ScenarioItsmTicketView.as_view(), name="itsm-scenario-ticket"),
    path("tickets/<uuid:ticket_id>/", ItsmTicketDetailView.as_view(), name="itsm-ticket-detail"),
    path("tickets/<uuid:ticket_id>/transition/", ItsmTransitionView.as_view(), name="itsm-ticket-transition"),
    path("tickets/<uuid:ticket_id>/transfer/", ItsmTransferView.as_view(), name="itsm-ticket-transfer"),
    path("tickets/<uuid:ticket_id>/sub-tickets/", ItsmSubTicketView.as_view(), name="itsm-sub-ticket"),
    path("tickets/<uuid:ticket_id>/fulfil/", ItsmFulfilView.as_view(), name="itsm-ticket-fulfil"),
    path("tickets/<uuid:ticket_id>/ask/", ItsmAskBotView.as_view(), name="itsm-ticket-ask"),
]
