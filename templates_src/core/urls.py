"""
core/urls.py
============
URL patterns generated from the registry.  No entity name is hard-coded here.
"""
from django.urls import path

from .registry import ENTITY_REGISTRY
from .report_specs import REPORTS
from .reports import ReportView
from .views import (
    DashboardView,
    EntityCreateView,
    EntityDeleteView,
    EntityDetailView,
    EntityListView,
    EntityUpdateView,
    EntityTransitionView,
)


urlpatterns = [
    path("", DashboardView.as_view(), name="dashboard"),
]
if REPORTS:
    urlpatterns.append(path("reports/<slug:name>/", ReportView.as_view(), name="business_report"))

# Generate CRUD URLs for every entity in the registry
for _entity in ENTITY_REGISTRY:
    _n = _entity.name        # e.g. "Author"
    _s = _entity.model_name  # e.g. "author"  — used as URL slug

    urlpatterns += [
        path(
            f"{_s}/",
            EntityListView.as_view(),
            name=_entity.list_url_name,
            kwargs={"entity_name": _n},
        ),
        path(
            f"{_s}/new/",
            EntityCreateView.as_view(),
            name=_entity.create_url_name,
            kwargs={"entity_name": _n},
        ),
        path(
            f"{_s}/<int:pk>/",
            EntityDetailView.as_view(),
            name=_entity.detail_url_name,
            kwargs={"entity_name": _n},
        ),
        path(
            f"{_s}/<int:pk>/edit/",
            EntityUpdateView.as_view(),
            name=_entity.update_url_name,
            kwargs={"entity_name": _n},
        ),
        path(
            f"{_s}/<int:pk>/delete/",
            EntityDeleteView.as_view(),
            name=_entity.delete_url_name,
            kwargs={"entity_name": _n},
        ),
        path(
            f"{_s}/<int:pk>/transition/<slug:action>/",
            EntityTransitionView.as_view(),
            name=f"{_s}_transition",
            kwargs={"entity_name": _n},
        ),
    ]
