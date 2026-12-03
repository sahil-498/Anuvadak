"""Transactional portal transfer helpers. Call only with isolated, migrated databases.

This module does not select databases or load settings. The caller must configure
the source and destination explicitly and perform the cutover preflight.
"""
import json
from django.apps import apps
from django.core import serializers
from django.core.management.color import no_style
from django.db import connections, transaction


# Temporary authentication and process state must not be copied. Pending SQL
# confirmations are session-bound. Content types and permissions are created
# by migrate and referenced by natural key rather than by their local IDs.
EXCLUDED = {
    'contenttypes.contenttype', 'auth.permission', 'sessions.session',
    'web.emailsignupchallenge', 'web.terminalpending',
    'web.authenticationwindow', 'web.workerheartbeat',
}


def transfer_models():
    mapping = {}
    for app in apps.get_app_configs():
        selected = [m for m in app.get_models() if m._meta.managed
                    and not m._meta.proxy and m._meta.label_lower not in EXCLUDED]
        if selected:
            mapping[app] = selected
    return serializers.sort_dependencies(mapping.items())


def snapshot(models, alias):
    """Serialize in memory; natural foreign keys map permissions and content types."""
    objects = (obj for model in models for obj in
               model._default_manager.using(alias).order_by(model._meta.pk.name).iterator())
    return serializers.serialize('json', objects, use_natural_foreign_keys=True)


def transfer(source, target, *, fail_after=None):
    """Copy into an empty migrated destination, or roll all imported rows back."""
    if source == target or connections[source].vendor != 'sqlite' or connections[target].vendor != 'postgresql':
        raise ValueError('Transfer requires distinct SQLite source and PostgreSQL destination')
    models = transfer_models()
    if any(model._default_manager.using(target).exists() for model in models):
        raise ValueError('Destination contains application records')
    job = apps.get_model('web', 'BackgroundJob')
    if job.objects.using(source).filter(status__in=['queued', 'running', 'interrupted']).exists():
        raise ValueError('Source contains jobs requiring individual review')
    payload = snapshot(models, source)
    pending = []
    with transaction.atomic(using=target):
        if any(model._default_manager.using(target).exists() for model in models):
            raise ValueError('Destination contains application records')
        for index, item in enumerate(serializers.deserialize('json', payload, using=target,
                                                              handle_forward_references=True), 1):
            item.save(using=target)
            if item.deferred_fields:
                pending.append(item)
            if fail_after is not None and index >= fail_after:
                raise RuntimeError('Injected transfer failure')
        for item in pending:
            item.save_deferred_fields(using=target)
        # PostgreSQL JSONB may reorder object keys without changing values.
        if json.loads(snapshot(models, source)) != json.loads(snapshot(models, target)):
            raise ValueError('Source and destination records differ')
        with connections[target].cursor() as cursor:
            for statement in connections[target].ops.sequence_reset_sql(no_style(), models):
                cursor.execute(statement)
    return {model._meta.label_lower: model._default_manager.using(target).count() for model in models}
