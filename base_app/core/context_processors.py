"""
core/context_processors.py
===========================
Injects registry data into every template context so the base template
can build the sidebar without any hard-coded entity names.
"""
from .registry import ENTITY_REGISTRY, ROLE_LIST, user_viewable_entities


def registry_context(request):
    """
    Available in every template:
      {{ entity_registry }}   – full list (for admin-level UI)
      {{ sidebar_entities }}  – entities the current user may view
      {{ role_list }}         – list of all role names
    """
    ctx = {
        "entity_registry": ENTITY_REGISTRY,
        "role_list": ROLE_LIST,
        "entity_routes": {ent.name: ent.urls for ent in ENTITY_REGISTRY},
    }
    active_entity_name = None
    if request.user.is_authenticated:
        entities = user_viewable_entities(request.user)
        ctx["sidebar_entities"] = entities
        for ent in entities:
            if request.path.startswith(f"/{ent.model_name}/"):
                active_entity_name = ent.name
                break
    else:
        ctx["sidebar_entities"] = []
    
    ctx["active_entity_name"] = active_entity_name
    return ctx
