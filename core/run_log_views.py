from django.shortcuts import render, get_object_or_404
from django.http import Http404
from django.views.decorators.http import require_http_methods

from .permissions import permission_required, scoped_change_requests
from .services.notification_service import live_notification_status
from .services.workflow_service import latest_plan_job, latest_workflow_run, request_workflow_progress

from .models import (
    AIRun,
    ToolCallLog,
    FileChange,
)


# ==========================================
# AI Run Log
# ==========================================

@permission_required("view_requests")
@require_http_methods(["GET"])
def run_log(request, request_id):

    change_request = get_object_or_404(

        scoped_change_requests(request.workspace).select_related("site"),

        pk=request_id,

        workspace=request.workspace,

    )

    # Retrieve execution history for this request only

    run_history = AIRun.objects.filter(

        workspace=request.workspace,

        change_request=change_request,

        change_plan__workspace=request.workspace,

        change_plan__change_request=change_request,

    ).select_related(

        "change_plan"

    ).order_by("-attempt_number")

    selected_run_id = request.GET.get("run")

    if selected_run_id:

        try:

            selected_run_id = int(selected_run_id)

        except (TypeError, ValueError):

            raise Http404("Invalid AI run.")

        run = get_object_or_404(

            run_history,

            pk=selected_run_id,

        )

    else:

        run = run_history.first()

    tool_calls = []

    file_changes = []

    if run:

        tool_calls = ToolCallLog.objects.filter(

            workspace=request.workspace,

            ai_run=run,

        ).order_by("created_at")

        file_changes = FileChange.objects.filter(

            workspace=request.workspace,

            ai_run=run,

        ).order_by("file_path")

    return render(

        request,

        "core/run_log.html",

        {

            "workspace": request.workspace,

            "membership": request.membership,

            "change_request": change_request,

            "run": run,

            "run_history": run_history,

            "tool_calls": tool_calls,
            "live_notification": live_notification_status(change_request, run) if run else None,

            "file_changes": file_changes,
            **request_workflow_progress(change_request, latest_workflow_run(change_request), latest_plan_job(change_request)),

        }

    )
