"""Predefined reports over the records visible to the current user."""
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Avg, Count, Sum
from django.db.models.functions import TruncMonth
from django.shortcuts import render
from django.http import HttpResponse
from django.views import View
from decimal import Decimal, ROUND_HALF_UP, localcontext

from . import models
from .business import has_entity_permission, scoped_queryset
from .registry import get_entity
from .report_specs import REPORTS


def available_reports(user):
    if not user.is_authenticated:
        return []
    roles = set(user.groups.values_list("name", flat=True))
    return [report for report in REPORTS
            if (user.is_superuser or roles.intersection(report["roles"]))
            and has_entity_permission(user, get_entity(report["entity"]), "r")]


class ReportView(LoginRequiredMixin, View):
    def get(self, request, name):
        report = next((item for item in available_reports(request.user)
                       if item["name"] == name), None)
        if report is None:
            raise PermissionDenied
        entity = get_entity(report["entity"])
        queryset = scoped_queryset(request.user, entity, getattr(models, entity.name).objects.all())
        for condition in report.get("filters", []):
            queryset = queryset.filter(**{condition["field"]: condition["value"]})
        operation = report["operation"]
        if operation == "list":
            return self._list_report(request, entity, queryset, report)
        # Refuse oversized aggregate inputs instead of silently returning partial totals.
        identifiers = list(queryset.order_by("pk").values_list("pk", flat=True)[:1001])
        if len(identifiers) > 1000:
            return HttpResponse("This report exceeds its 1,000-record limit.", status=400, content_type="text/plain")
        queryset = queryset.filter(pk__in=identifiers)
        calculated_names = {item["name"] for item in getattr(entity, "calculations", [])}
        if report.get("field") in calculated_names:
            rows = calculated_rows(request.user, entity, queryset, report)
            return render(request, "core/report.html", {"report": report, "rows": rows})
        aggregate = (Count("pk") if operation == "count" else
                     Sum(report["field"]) if operation == "sum" else Avg(report["field"]))
        group = report.get("group_by")
        if group:
            if report.get("group_interval") == "month":
                queryset = queryset.annotate(appforge_report_group_=TruncMonth(group))
                group = "appforge_report_group_"
            rows = queryset.values(group).annotate(result=aggregate).order_by(group)
            rows = [(row[group], row["result"]) for row in rows]
        else:
            rows = [(None, queryset.aggregate(result=aggregate)["result"])]
        return render(request, "core/report.html", {"report": report, "rows": rows})

    def _list_report(self, request, entity, queryset, report):
        from .business import visible_related_many
        from .calculations import calculation_values_many
        limit = report["limit"]
        objects = list(queryset.order_by("pk")[:limit + 1])
        more = len(objects) > limit
        objects = objects[:limit]
        related = visible_related_many(request.user, entity, objects)
        calculated = calculation_values_many(request.user, entity, objects, names=set(report["fields"]))
        definitions = {field.name: field for field in entity.fields}
        rows = []
        for obj in objects:
            computed = dict(calculated[obj.pk])
            row = []
            for name in report["fields"]:
                field = definitions.get(name)
                if field is None:
                    value = computed[name]
                elif field.type == "foreignkey":
                    value = related[name].get(getattr(obj, name + "_id"))
                else:
                    value = getattr(obj, name)
                row.append(value)
            rows.append(row)
        labels = [name.replace("_", " ").title() for name in report["fields"]]
        return render(request, "core/report.html", {"report": report, "rows": rows, "labels": labels, "more": more})


def calculated_rows(user, entity, queryset, report):
    """Aggregate computed values only after applying the caller's row scope."""
    with localcontext() as context:
        context.prec = 1024
        return _calculated_rows(user, entity, queryset, report)


def _calculated_rows(user, entity, queryset, report):
    from itertools import islice
    from .calculations import calculation_values_many
    group = report.get("group_by")
    if group and report.get("group_interval") == "month":
        queryset = queryset.annotate(appforge_report_group_=TruncMonth(group))
        group = "appforge_report_group_"
    if group:
        queryset = queryset.order_by(group)
    buckets = {}
    iterator = queryset.iterator()
    while batch := list(islice(iterator, 100)):
        values = calculation_values_many(user, entity, batch, names={report['field']})
        for obj in batch:
            key = getattr(obj, group) if group else None
            total, count = buckets.setdefault(key, (Decimal(0), 0))
            value = dict(values[obj.pk])[report['field']]
            if value is not None:
                buckets[key] = (total + value, count + 1)
    if not group and not buckets:
        buckets[None] = (Decimal(0), 0)
    return [(key, (total / count if report["operation"] == "average" else total)
             .quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP) if count else None)
            for key, (total, count) in buckets.items()]
