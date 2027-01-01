#{{ some_json|script_json }}: JSON text written into a <script>. Loaded for every template
#(config/settings/base.py, TEMPLATES builtins). json.dumps leaves < > & alone, so a product
#called "</script><script>..." would end the script and start its own; this does not let it.

from django import template
from django.utils.safestring import mark_safe

register = template.Library()

_ESCAPES = {ord('<'): '\\u003C', ord('>'): '\\u003E', ord('&'): '\\u0026', 0x2028: '\\u2028', 0x2029: '\\u2029'}


@register.filter(is_safe = False)
def script_json(value):
    if value is None or value == '':
        return 'null'
    return mark_safe(str(value).translate(_ESCAPES))
