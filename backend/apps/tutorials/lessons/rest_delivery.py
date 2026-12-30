"""Further lessons so that every level of the delivery tracks has at least three."""
from __future__ import annotations

from . import rest_delivery_databases, rest_delivery_sqlite, rest_delivery_mysql, rest_delivery_postgresql, rest_delivery_datascience, rest_delivery_devops, rest_delivery_devsecops, rest_delivery_gitops, rest_delivery_prometheus, rest_delivery_grafana, rest_delivery_otel, rest_delivery_mesh

_PARTS = (rest_delivery_databases, rest_delivery_sqlite, rest_delivery_mysql, rest_delivery_postgresql, rest_delivery_datascience, rest_delivery_devops, rest_delivery_devsecops, rest_delivery_gitops, rest_delivery_prometheus, rest_delivery_grafana, rest_delivery_otel, rest_delivery_mesh)

# tracks this module completes: the depth test asks for three lessons at every level of each
DEEPENED: tuple = ("Databases", "SQLite", "MySQL", "PostgreSQL", "Data science", "DevOps", "DevSecOps", "GitOps", "Prometheus", "Grafana", "OpenTelemetry", "Service mesh")
# (lesson, task, commands that write the expected answer without looking at anything)
ANSWER_ONLY: tuple = tuple(entry for part in _PARTS for entry in part.ANSWER_ONLY)
LESSONS: tuple = tuple(lesson for part in _PARTS for lesson in part.LESSONS)
