#Mixin to inject navigation visibility into templates based on user role for the current page
#Usage ->
#    class ProductMappingView(NavigationVisibilityMixin, TemplateView):
#       nav_page_id = 'products'
#       template_name = 'mapping/products.html'

#If the page is 'lock' for this role -> renders access_restricted.html
#If the page is 'hide' for this role -> returns 404
#If the page is 'show' -> proceeds normally

from django.http import Http404, HttpResponse
from django.shortcuts import render

from apps.accounts.context_processors import navigation_visibility


class NavigationVisibilityMixin:
    nav_page_id = None

    def dispatch(self, request, *args, **kwargs) -> HttpResponse:
        response = super().dispatch(request, *args, **kwargs)

        if self.nav_page_id:
            vis = navigation_visibility.get(self.nav_page_id, {}).get(request.user.role, "hide")

            if vis == "hide":
                raise Http404
            elif vis == "lock":
                return render(request, "components/_access_restricted.html", {
                    "page_name" : self.nav_page_id.replace("_", " ").title(),
                    "required_roles" : [
                        role for role, v in navigation_visibility[self.nav_page_id].items() if v == "show"
                    ],
                })                            
        return response    
    
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied


#View mixin that checks role-based permissions for the current page before allowing access
#If a user's role doesnt include the action, return a  403 warning with friendly message
class RequirePermission(LoginRequiredMixin):
    required_permission = None

    def dispatch(self, request, *args, **kwargs) -> HttpResponse:
        #LoginRequiredMixin handles unauthenticated users, we just need to check permissions for authenticated users
        response = super().dispatch(request, *args, **kwargs)

        if self.required_permission and not request.user.can(self.required_permission):
            raise PermissionDenied(
                f"Your role ({request.user.get_role_display()}) "
                f"does not have {self.required_permission}'s permissions. "
                f"Contact your administrator if you need access."
            )
        return response

#Pass if the user has any of the required permissions
class RequiredAnyPermission(LoginRequiredMixin):
    required_permissions = []

    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)

        if self.required_permissions:
            if not any(request.user.can(p) for p in self.required_permissions):
                raise PermissionDenied(
                    f"Your role ({request.user.get_role_display()}) "
                    f"does not have the required permissions."
                )
        return response