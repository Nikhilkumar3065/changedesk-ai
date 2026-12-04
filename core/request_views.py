from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_http_methods

from .models import ChangeRequest, ClientSite,ChangePlan
from .permissions import permission_required
from .request_forms import ChangeRequestForm
from django.db import transaction
from django.utils import timezone

from .services.planning_service import (
    generate_change_plan,
    PlanningError,
)


# ==========================================
# Create Change Request
# ==========================================

@permission_required('create_request')
@require_http_methods(['GET', 'POST'])
def create_request(request):

    workspace = request.workspace

    if request.method == 'POST':

        form = ChangeRequestForm(
            request.POST,
            workspace=workspace
        )

        if form.is_valid():

            change_request = form.save(commit=False)

            change_request.workspace = workspace

            change_request.created_by = request.user

            change_request.source = 'form'

            change_request.status = 'plan_pending'

            change_request.save()

            messages.success(
                request,
                f'Change Request #{change_request.pk} '
                'submitted successfully.'
            )

            return redirect('request_list')

    else:

        form = ChangeRequestForm(
            workspace=workspace
        )

    return render(
        request,
        'core/request_form.html',
        {
            'form': form,
            'workspace': workspace,
            'membership': request.membership,
        }
    )


# ==========================================
# Change Request Listing
# ==========================================

@permission_required('view_requests')
@require_http_methods(['GET'])
def request_list(request):

    workspace = request.workspace

    change_requests = ChangeRequest.objects.filter(
        workspace=workspace
    ).select_related(
        'site',
        'created_by'
    ).order_by('-created_at')

    websites = ClientSite.objects.filter(
        workspace=workspace
    ).order_by('site_name')

    selected_site = request.GET.get('site', '')

    selected_status = request.GET.get('status', '')

    selected_source = request.GET.get('source', '')

    # Website filter

    allowed_site_ids = {
        str(site.pk) for site in websites
    }

    if selected_site:

        if selected_site in allowed_site_ids:

            change_requests = change_requests.filter(
                site_id=selected_site
            )

        else:

            change_requests = change_requests.none()

    # Status filter

    valid_statuses = dict(
        ChangeRequest.STATUS_CHOICES
    )

    if selected_status in valid_statuses:

        change_requests = change_requests.filter(
            status=selected_status
        )

    # Source filter

    valid_sources = dict(
        ChangeRequest.SOURCE_CHOICES
    )

    if selected_source in valid_sources:

        change_requests = change_requests.filter(
            source=selected_source
        )

    return render(
        request,
        'core/request_list.html',
        {
            'change_requests': change_requests,
            'websites': websites,
            'status_choices': ChangeRequest.STATUS_CHOICES,
            'source_choices': ChangeRequest.SOURCE_CHOICES,
            'selected_site': selected_site,
            'selected_status': selected_status,
            'selected_source': selected_source,
            'workspace': workspace,
            'membership': request.membership,
        }
    )


# ==========================================
# Change Request Details
# ==========================================

@permission_required('view_requests')
@require_http_methods(['GET'])
def request_detail(request, request_id):

    change_request = get_object_or_404(

        ChangeRequest.objects.select_related(

            'site',

            'created_by'

        ),

        pk=request_id,

        workspace=request.workspace

    )

    latest_plan = ChangePlan.objects.filter(

        workspace=request.workspace,

        change_request=change_request

    ).order_by(

        '-version_number'

    ).first()

    return render(

        request,

        'core/request_detail.html',

        {

            'change_request': change_request,

            'latest_plan': latest_plan,

            'workspace': request.workspace,

            'membership': request.membership,

        }

    )
# ==========================================
# Editor Plan Approval Actions
# ==========================================

@permission_required('approve_plan')
@require_http_methods(['POST'])
def plan_action(request, request_id):

    action = request.POST.get('action', '')

    submitted_plan_id = request.POST.get('plan_id', '')

    if action not in (
        'approve',
        'reject',
        'regenerate',
        'generate',
    ):

        messages.error(
            request,
            'Invalid plan action.'
        )

        return redirect(
            'request_detail',
            request_id=request_id
        )

    with transaction.atomic():

        change_request = get_object_or_404(

            ChangeRequest.objects.select_for_update(),

            pk=request_id,

            workspace=request.workspace,

        )

        latest_plan = ChangePlan.objects.filter(

            workspace=request.workspace,

            change_request=change_request,

        ).order_by(
            '-version_number'
        ).first()

        # Prevent modification of approved plans

        if ChangePlan.objects.filter(

            workspace=request.workspace,

            change_request=change_request,

            status='approved',

        ).exists():

            messages.error(
                request,
                'An approved plan cannot be modified.'
            )

            return redirect(
                'request_detail',
                request_id=request_id
            )

        # Validate actions on existing draft plans

        if action in (
            'approve',
            'reject',
            'regenerate',
        ):

            if (

                not latest_plan

                or latest_plan.status != 'draft'

                or change_request.status != 'plan_ready'

                or str(latest_plan.pk) != submitted_plan_id

            ):

                messages.error(
                    request,
                    'This plan is no longer available for review.'
                )

                return redirect(
                    'request_detail',
                    request_id=request_id
                )

        # ==========================================
        # Approve Plan
        # ==========================================

        if action == 'approve':

            if not ClientSite.objects.filter(

                pk=change_request.site_id,

                workspace=request.workspace,

                is_active=True,

            ).exists():

                messages.error(
                    request,
                    'The client website is unavailable.'
                )

                return redirect(
                    'request_detail',
                    request_id=request_id
                )

            if (

                not change_request.target_page

                or not latest_plan.target_files

                or not latest_plan.planned_changes

            ):

                messages.error(
                    request,
                    'The change plan is incomplete.'
                )

                return redirect(
                    'request_detail',
                    request_id=request_id
                )

            latest_plan.status = 'approved'

            latest_plan.approved_by = request.user

            latest_plan.approved_at = timezone.now()

            latest_plan.save(
                update_fields=[
                    'status',
                    'approved_by',
                    'approved_at',
                ]
            )

            change_request.status = 'approved'

            change_request.save(
                update_fields=[
                    'status',
                    'updated_at',
                ]
            )

            messages.success(
                request,
                'Change plan approved successfully.'
            )

            return redirect(
                'request_detail',
                request_id=request_id
            )

        # ==========================================
        # Reject Plan
        # ==========================================

        if action == 'reject':

            latest_plan.status = 'rejected'

            latest_plan.save(
                update_fields=['status']
            )

            change_request.status = 'plan_pending'

            change_request.save(
                update_fields=[
                    'status',
                    'updated_at',
                ]
            )

            messages.success(
                request,
                'Plan rejected. No website files were modified.'
            )

            return redirect(
                'request_detail',
                request_id=request_id
            )

        # ==========================================
        # Regenerate Plan
        # ==========================================

        if action == 'regenerate':

            latest_plan.status = 'superseded'

            latest_plan.save(
                update_fields=['status']
            )

            change_request.status = 'plan_pending'

            change_request.save(
                update_fields=[
                    'status',
                    'updated_at',
                ]
            )

        # Validate planning status

        if (

            change_request.status != 'plan_pending'

            or not change_request.site_id

            or not change_request.target_page

        ):

            messages.error(
                request,
                'This request is not ready for planning.'
            )

            return redirect(
                'request_detail',
                request_id=request_id
            )

    # Generate outside the database transaction
    # to avoid holding locks during Gemini API calls.

    try:

        change_request.refresh_from_db()

        plan = generate_change_plan(
            change_request
        )

        if plan is None:

            messages.warning(
                request,
                'Additional client clarification is required.'
            )

        else:

            messages.success(

                request,

                f'Change plan version '
                f'{plan.version_number} '
                'generated successfully.'

            )

    except PlanningError as error:

        messages.error(
            request,
            str(error)
        )

    except Exception:

        messages.error(

            request,

            'Unable to generate the AI plan. '
            'Please try again.'

        )

    return redirect(

        'request_detail',

        request_id=request_id

    )