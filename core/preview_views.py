import mimetypes

from django.conf import settings
from django.core import signing
from django.db.models import F

from django.http import (
    FileResponse,
    Http404,
)

from django.shortcuts import (
    render,
    get_object_or_404,
)

from django.views.decorators.http import (
    require_http_methods,
    require_safe,
)

from django.views.decorators.cache import (
    never_cache,
)

from core.models import AIRun
from core.permissions import permission_required
from core.services.validation_context import preview_run_allowed

from core.services.preview_storage import (
    create_preview_bundle,
    resolve_preview_file,
)

from core.services.github_service import (
    GitHubSecurityError,
    GitHubServiceError,
)


# ==========================================
# Reviewer preview generation
# ==========================================

@permission_required("review_changes")
@require_http_methods(["GET", "POST"])
@never_cache
def generate_preview(request, run_id):

    run = get_object_or_404(
        AIRun.objects.select_related("change_request"),
        pk=run_id,
        workspace=request.workspace,
        change_request__workspace=request.workspace,
        change_request__site__workspace=request.workspace,
        change_plan__workspace=request.workspace,
        change_plan__change_request_id=F("change_request_id"),
        change_plan__status="approved",
    )

    if not preview_run_allowed(run):
        raise Http404("Preview unavailable.")

    context = {
        "run": run,
        "preview": None,
        "error": None,
    }

    if request.method == "POST":

        try:

            context["preview"] = create_preview_bundle(
                workspace_id=request.workspace.id,
                run_id=run.id,
            )

        except GitHubSecurityError:

            context["error"] = (
                "Preview authorization failed."
            )

        except (
            GitHubServiceError,
            OSError,
            ValueError,
        ):

            context["error"] = (
                "Unable to generate website preview."
            )

    return render(
        request,
        "core/preview.html",
        context,
    )


# ==========================================
# Isolated static website response
# ==========================================

@require_safe
@never_cache
def serve_preview_asset(
    request,
    token,
    version,
    asset,
):

    try:

        file_path = resolve_preview_file(
            token,
            version,
            asset,
        )

    except (
        signing.BadSignature,
        ValueError,
        OSError,
    ):

        raise Http404(
            "Preview unavailable or expired."
        )

    content_type = {
        ".html": "text/html; charset=utf-8",
        ".htm": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript",
        ".mjs": "application/javascript",
        ".svg": "image/svg+xml",
    }.get(
        file_path.suffix.lower()
    )

    if not content_type:

        content_type = (
            mimetypes.guess_type(
                str(file_path)
            )[0]
            or "application/octet-stream"
        )

    response = FileResponse(
        file_path.open("rb"),
        content_type=content_type,
    )

    # Restrict resource loading to this snapshot.

    resource_source = (
        f"{settings.PREVIEW_ORIGIN}"
        f"/p/{token}/{version}/"
    )

    response["Content-Security-Policy"] = (
        "sandbox allow-scripts; "
        "default-src 'none'; "
        f"script-src {resource_source} 'unsafe-inline'; "
        f"style-src {resource_source} 'unsafe-inline'; "
        f"img-src {resource_source} data:; "
        f"font-src {resource_source} data:; "
        "connect-src 'none'; "
        "object-src 'none'; "
        "worker-src 'none'; "
        "frame-src 'none'; "
        "frame-ancestors 'none'; "
        "form-action 'none'; "
        "base-uri 'none';"
    )

    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Frame-Options"] = "DENY"

    response["Cache-Control"] = (
        "private, no-store"
    )

    response["X-Robots-Tag"] = (
        "noindex, nofollow"
    )

    if file_path.suffix.lower() not in {
        ".html", ".htm", ".svg"
    }:
        response["Access-Control-Allow-Origin"] = "*"

    return response
