from uuid import uuid4

from django.conf import settings
from django.contrib import messages
from django.http import JsonResponse
from django.db import transaction, IntegrityError
from django.shortcuts import (
    render,
    redirect,
    get_object_or_404,
)
from django.views.decorators.csrf import csrf_protect
from django.utils.text import slugify
from django.views.decorators.http import (
    require_GET,
    require_http_methods,
    require_POST,
)

from .models import ChangeRequest, ClientSite, HealthIssue, HealthScan
from .site_forms import ClientSiteForm
from .permissions import has_permission, permission_required
from .services.health_draft_service import actionable_health_drafts
from .services.health_service import (
    HealthScanError, next_health_scan_at, reserve_health_scan,
)
from .services.planning_service import is_allowed_path


# ==========================================
# List Client Websites
# ==========================================

@permission_required('view_sites')
@require_GET
def client_sites(request):

    sites = ClientSite.objects.filter(
        workspace=request.workspace
    ).order_by('-created_at')

    return render(
        request,
        'core/client_sites.html',
        {
            'sites': sites,
            'workspace': request.workspace,
            'membership': request.membership,
            'can_view_reports': has_permission(request.membership, 'view_reports'),
        }
    )


@permission_required('view_reports')
@require_GET
def site_health_report(request, site_id, scan_id=None):
    site = get_object_or_404(ClientSite, pk=site_id, workspace=request.workspace)
    scans = HealthScan.objects.filter(
        site=site, workspace=request.workspace,
    ).order_by('-started_at', '-pk')
    latest = scans.first()
    status_version = f"{latest.pk}:{latest.status}" if latest else ""
    if request.GET.get("status") == "1":
        response = JsonResponse({"version": status_version})
        response["Cache-Control"] = "no-store"
        return response
    selected = get_object_or_404(scans, pk=scan_id) if scan_id is not None else latest
    issues = list(HealthIssue.objects.filter(
        site=site, workspace=request.workspace, health_scan=selected,
    ).select_related('draft_request').order_by('page_path', 'issue_type', 'pk')) if selected else []
    for issue in issues:
        change = issue.draft_request
        issue.linked_health_request = change if (
            change and change.source == 'health_scan' and change.workspace_id == request.workspace.pk
            and change.site_id == site.pk and has_permission(request.membership, 'view_requests')
        ) else None
    if has_permission(request.membership, 'manage_health_drafts'):
        linked_ids = {issue.linked_health_request.pk for issue in issues if issue.linked_health_request}
        eligible_ids = set(actionable_health_drafts(ChangeRequest.objects.filter(
            pk__in=linked_ids, workspace=request.workspace, site=site,
        )).values_list('pk', flat=True))
        for issue in issues:
            issue.can_delete_health_draft = issue.draft_request_id in eligible_ids
            issue.can_approve_health_draft = (
                issue.can_delete_health_draft and site.is_active and is_allowed_path(issue.page_path)
            )
    last_success = scans.filter(
        status='completed', completed_at__isnull=False,
    ).order_by('-completed_at', '-pk').first()
    return render(request, 'core/site_health_report.html', {
        'site': site,
        'latest': latest,
        'status_version': status_version,
        'selected': selected,
        'last_success': last_success,
        'scans': scans,
        'issues': issues,
        'can_run_scan': site.is_active and has_permission(request.membership, 'run_health_scan'),
        'scan_in_progress': scans.filter(status__in=('pending', 'running')).exists(),
        'next_scan_at': next_health_scan_at(scans),
    })


@permission_required('run_health_scan')
@require_POST
@csrf_protect
def site_health_check(request, site_id):
    site = get_object_or_404(ClientSite, pk=site_id, workspace=request.workspace, is_active=True)
    try:
        reserve_health_scan(request.workspace.pk, site.pk, trigger_type='manual')
    except HealthScanError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, 'Scan queued.')
    return redirect('site_health_report', site_id=site.pk)


# ==========================================
# Add or Edit Client Website
# ==========================================

@permission_required('manage_sites')
@require_http_methods(['GET', 'POST'])
def site_form(request, site_id=None):

    workspace = request.workspace

    site = None

    if site_id is not None:

        site = get_object_or_404(
            ClientSite,
            id=site_id,
            workspace=workspace
        )

    if request.method == 'POST':

        form = ClientSiteForm(
            request.POST,
            workspace=workspace,
            instance=site
        )

        if form.is_valid():

            try:

                with transaction.atomic():

                    client_site = form.save(
                        commit=False
                    )

                    client_site.workspace = workspace

                    client_site.github_owner = (
                        settings.DEMO_GITHUB_OWNER
                    )

                    if site is None:

                        client_site.created_by = (
                            request.user
                        )

                        slug = (
                            slugify(client_site.site_name)[:130]
                            or 'website'
                        )

                        client_site.site_slug = (
                            f"{slug}-{uuid4().hex}"
                        )

                    client_site.save()

                messages.success(
                    request,
                    "Website saved successfully."
                )

                return redirect('client_sites')

            except IntegrityError:

                form.add_error(
                    None,
                    "Unable to save website. "
                    "The repository may already be registered."
                )

    else:

        form = ClientSiteForm(
            workspace=workspace,
            instance=site
        )

    return render(
        request,
        'core/site_form.html',
        {
            'form': form,
            'site': site,
            'workspace': workspace,
            'membership': request.membership,
        }
    )
