from django import template

register = template.Library()

@register.filter
def replace(value, arg):
    """Replaces all values of arg from the given string with a space"""
    if isinstance(value, str):
        return value.replace(arg, " ")
    return value

@register.filter
def getattribute(value, arg):
    """Gets an attribute of an object dynamically from a string name"""
    if hasattr(value, str(arg)):
        return getattr(value, arg)
    return None

