from uuid import uuid4

from django.conf import settings
from django.contrib import messages
from django.db import transaction, IntegrityError
from django.shortcuts import (
    render,
    redirect,
    get_object_or_404,
)
from django.utils.text import slugify
from django.views.decorators.http import (
    require_GET,
    require_http_methods,
)

from .models import ClientSite
from .site_forms import ClientSiteForm
from .permissions import permission_required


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
        }
    )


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
