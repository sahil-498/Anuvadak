"""
core/context_processors.py
===========================
Injects registry data into every template context so the base template
can build the sidebar without any hard-coded entity names.
"""
from .registry import APP_NAME, APP_NAME_FIRST, APP_NAME_REST, ENTITY_REGISTRY, ROLE_LIST, user_viewable_entities


# Conventional labels organize known record types only when their anchor exists.
# Unrecognized spec entities remain available under Other records.
_NAV_GROUPS = (
    ("Purchasing", "Purchase", {"Purchase", "PurchaseLine", "Supplier"}),
    ("Sales", "SalesOrder", {"SalesOrder", "SalesOrderLine", "Customer"}),
    ("Inventory", "Product", {"Category", "Product", "Warehouse", "StockBalance", "StockMovement"}),
    ("Payments", "Payment", {"Payment"}),
)


def navigation_groups(entities):
    names = {entity.name for entity in ENTITY_REGISTRY}
    assigned = set()
    groups = []
    for label, anchor, members in _NAV_GROUPS:
        if anchor not in names:
            continue
        items = [entity for entity in entities if entity.name in members and entity.name not in assigned]
        if items:
            groups.append({"label": label, "entities": items})
            assigned.update(entity.name for entity in items)
    other = [entity for entity in entities if entity.name not in assigned]
    if other:
        groups.append({"label": "Other records" if groups else "Records", "entities": other})
    return groups


def registry_context(request):
    """
    Available in every template:
      {{ entity_registry }}   – full list (for admin-level UI)
      {{ sidebar_entities }}  – entities the current user may view
      {{ role_list }}         – list of all role names
    """
    ctx = {
        "app_name": APP_NAME,
        "app_name_first": APP_NAME_FIRST,
        "app_name_rest": APP_NAME_REST,
        "entity_registry": ENTITY_REGISTRY,
        "role_list": ROLE_LIST,
        "entity_routes": {ent.name: ent.urls for ent in ENTITY_REGISTRY},
    }
    active_entity_name = None
    if request.user.is_authenticated:
        ctx["application_roles"] = list(request.user.groups.filter(name__in=ROLE_LIST).order_by("name").values_list("name", flat=True))
        entities = user_viewable_entities(request.user)
        ctx["sidebar_entities"] = entities
        ctx["navigation_groups"] = navigation_groups(entities)
        from .reports import available_reports
        ctx["navigation_reports"] = available_reports(request.user)
        for ent in entities:
            if request.path.startswith(f"/{ent.model_name}/"):
                active_entity_name = ent.name
                break
    else:
        ctx["sidebar_entities"] = []
    
    ctx["active_entity_name"] = active_entity_name
    return ctx
