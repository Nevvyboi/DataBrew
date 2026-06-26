#Notification views -> list, mark-read, unread count API.

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.notifications.models import Notification


@login_required
def notification_list(request):
    #All notifications for the current user, paginated.
    all_notifications = Notification.objects.filter(user = request.user)
    unread_count = all_notifications.filter(is_read = False).count()

    paginator = Paginator(all_notifications, 25)
    page = request.GET.get('page')
    page_obj = paginator.get_page(page)

    return render(request, 'notifications/list.html', {
        'notifications': page_obj,
        'page_obj': page_obj,
        'unread_count': unread_count,
    })


@login_required
@require_POST
def mark_read(request, notification_id):
    #Mark a single notification as read.
    notif = get_object_or_404(Notification, id = notification_id, user = request.user)
    notif.is_read = True
    notif.read_at = timezone.now()
    notif.save(update_fields = ['is_read', 'read_at'])

    if request.headers.get('HX-Request') or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'status': 'ok'})
    return JsonResponse({'status': 'ok'})


@login_required
@require_POST
def mark_all_read(request):
    #Mark all notifications as read for the current user.
    Notification.objects.filter(
        user = request.user,
        is_read = False,
    ).update(is_read = True, read_at = timezone.now())

    if request.headers.get('HX-Request') or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'status': 'ok', 'count': 0})
    return JsonResponse({'status': 'ok', 'count': 0})


@login_required
def unread_count(request):
    #API endpoint returning the unread notification count.
    #Used by the sidebar badge to poll for updates.
    count = Notification.objects.filter(
        user = request.user,
        is_read = False,
    ).count()
    return JsonResponse({'count': count})
