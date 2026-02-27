#Template tags for the v2 permission system.
#
#Provides:
#  {% perm_button %}  - Renders a button or a locked placeholder based on user permissions
#  {% nav_access %}   - Returns 'show', 'lock', or 'hide' for sidebar nav items
#
#Usage:
#  {% load permissions %}
#  {% perm_button user "run_import" label="Upload Data" class="btn-p" %}
#  {% nav_access user "clients" as access %}

from django import template
from django.utils.safestring import mark_safe

register = template.Library()

# ── Nav visibility matrix ──
# Maps page IDs to role → visibility ('show', 'lock', 'hide')
NAV_VISIBILITY = {
    'dashboard':        {'superadmin': 'show', 'data_engineer': 'show', 'delivery': 'show', 'mapper': 'show'},
    'analytics':        {'superadmin': 'show', 'data_engineer': 'show', 'delivery': 'show', 'mapper': 'show'},
    'clients':          {'superadmin': 'show', 'data_engineer': 'lock', 'delivery': 'show', 'mapper': 'hide'},
    'imports':          {'superadmin': 'show', 'data_engineer': 'show', 'delivery': 'show', 'mapper': 'hide'},
    'sources':          {'superadmin': 'show', 'data_engineer': 'show', 'delivery': 'show', 'mapper': 'hide'},
    'products':         {'superadmin': 'show', 'data_engineer': 'lock', 'delivery': 'lock', 'mapper': 'show'},
    'mapping':          {'superadmin': 'show', 'data_engineer': 'lock', 'delivery': 'show', 'mapper': 'show'},
    'locations':        {'superadmin': 'show', 'data_engineer': 'lock', 'delivery': 'show', 'mapper': 'show'},
    'categories':       {'superadmin': 'show', 'data_engineer': 'hide', 'delivery': 'hide', 'mapper': 'show'},
    'delivery_tracker': {'superadmin': 'show', 'data_engineer': 'show', 'delivery': 'show', 'mapper': 'hide'},
    'notifications':    {'superadmin': 'show', 'data_engineer': 'hide', 'delivery': 'show', 'mapper': 'hide'},
    'audit':            {'superadmin': 'show', 'data_engineer': 'show', 'delivery': 'show', 'mapper': 'hide'},
    'users':            {'superadmin': 'show', 'data_engineer': 'hide', 'delivery': 'show', 'mapper': 'hide'},
    'settings':         {'superadmin': 'show', 'data_engineer': 'hide', 'delivery': 'hide', 'mapper': 'hide'},
}


@register.simple_tag
def nav_access(user, page_id):
    """Return 'show', 'lock', or 'hide' for a navigation item based on user role."""
    if not hasattr(user, 'role'):
        return 'hide'
    role = user.role or 'client_viewer'
    matrix = NAV_VISIBILITY.get(page_id, {})
    return matrix.get(role, 'hide')


@register.simple_tag
def perm_button(user, action, label="", css_class="", icon="", url=""):
    """
    Render a button or a locked placeholder based on user permissions.

    If user can perform the action: renders a <button> or <a> with the given class.
    If not: renders a .lk (locked) span with a tooltip showing who can.
    """
    if not hasattr(user, 'can'):
        return mark_safe(_locked_html(label, css_class, icon, "No permissions"))

    if user.can(action):
        if url:
            return mark_safe(
                f'<a href="{url}" class="btn-v2 {css_class}">'
                f'{icon + " " if icon else ""}{label}</a>'
            )
        return mark_safe(
            f'<button class="btn-v2 {css_class}">'
            f'{icon + " " if icon else ""}{label}</button>'
        )

    # Find allowed roles
    allowed = []
    if hasattr(user, 'role_permissions'):
        for role, perms in user.role_permissions.items():
            if action in perms and role not in ('client_admin', 'client_viewer'):
                allowed.append(role.replace('_', ' ').title())

    who = ', '.join(allowed) if allowed else 'Admin'
    return mark_safe(_locked_html(label, css_class, icon, who))


def _locked_html(label, css_class, icon, who):
    """Build the locked button HTML."""
    size_class = ''
    if 'btn-sm' in css_class:
        size_class = 'lk-sm'
    elif 'btn-xs' in css_class:
        size_class = 'lk-xs'

    return (
        f'<span class="lk {size_class}">'
        f'{icon + " " if icon else ""}{label}'
        f'<span class="lk-tip">'
        f'<strong>Access Restricted</strong>'
        f'<span class="lk-who">Allowed: {who}</span>'
        f'</span></span>'
    )
