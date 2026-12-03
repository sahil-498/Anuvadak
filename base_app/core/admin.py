"""
core/admin.py
=============
Register all models with the Django admin.
Generated from the registry so adding a new entity automatically adds it.
"""
from django.contrib import admin

from .registry import ENTITY_REGISTRY
from . import models as m

for entity in ENTITY_REGISTRY:
    model_cls = getattr(m, entity.name)
    admin.site.register(model_cls)
