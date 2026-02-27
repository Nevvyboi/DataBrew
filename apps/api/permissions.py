from rest_framework.permissions import BasePermission


class IsTenantMember(BasePermission):
    """
    API access scoped to the user's tenant.
    Internal staff can access any tenant's data via ?tenant=slug.
    Client users can only access their own tenant's data.
    """
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        return getattr(request, 'tenant', None) is not None or request.user.is_internal


class IsInternalUser(BasePermission):
    """Only internal DataBrew staff."""
    def has_permission(self, request, view):
        return (
            request.user.is_authenticated
            and request.user.is_internal
        )
