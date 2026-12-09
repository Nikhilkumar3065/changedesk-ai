from django.urls import path
from django.contrib.auth import views as auth_views

from . import views
from . import team_views
from . import site_views
from . import settings_views
from . import request_views
from . import run_log_views
from . import preview_views
from . import validation_views

urlpatterns = [
    path("requests/<int:request_id>/run-ai/", request_views.queue_ai, name="queue_ai"),
    path("requests/<int:request_id>/status/", request_views.workflow_status, name="workflow_status"),
    path("requests/sync-inbox/", request_views.queue_inbox_sync, name="queue_inbox_sync"),
    path("requests/sync-inbox/<int:job_id>/", request_views.inbox_sync_status, name="inbox_sync_status"),

    path(
        '',
        views.home,
        name='home'
    ),
    path('analytics/', views.analytics, name='analytics'),

    path(
        'signup/',
        views.signup,
        name='signup'
    ),

    path(
        'login/',
        auth_views.LoginView.as_view(
            template_name='core/login.html'
        ),
        name='login'
    ),

    path(
        'logout/',
        auth_views.LogoutView.as_view(),
        name='logout'
    ),

    path(
        'team/',
        team_views.team_members,
        name='team_members'
    ),

    path(
        'invite/<str:token>/',
        team_views.accept_invitation,
        name='accept_invitation'
    ),

    path(
        'sites/',
        site_views.client_sites,
        name='client_sites'
    ),

    path(
        'sites/add/',
        site_views.site_form,
        name='add_site'
    ),

    path(
        'sites/<int:site_id>/edit/',
        site_views.site_form,
        name='edit_site'
    ),
    path('sites/<int:site_id>/health/', site_views.site_health_report, name='site_health_report'),
    path(
        'sites/<int:site_id>/health/scans/<int:scan_id>/',
        site_views.site_health_report, name='site_health_history',
    ),
    path('sites/<int:site_id>/health/check/', site_views.site_health_check, name='site_health_check'),

    # Agency Settings

    path(
        'settings/',
        settings_views.agency_settings,
        name='agency_settings'
    ),

    # Change Requests

    path(
        'requests/',
        request_views.request_list,
        name='request_list'
    ),

    path(
        'requests/new/',
        request_views.create_request,
        name='create_request'
    ),

    path(
        'requests/<int:request_id>/',
        request_views.request_detail,
        name='request_detail'
    ),
    path(
        'requests/<int:request_id>/health-draft/<str:action>/',
        request_views.health_draft_action, name='health_draft_action',
    ),
    path(
    'requests/<int:request_id>/plan-action/',
    request_views.plan_action,
    name='plan_action'
    ),

    path(
    'requests/<int:request_id>/run-log/',
    run_log_views.run_log,
    name='run_log'
    ),
    path(
    "runs/<int:run_id>/preview/",
    preview_views.generate_preview,
    name="generate_preview",
    ),
    path(
    "runs/<int:run_id>/validation/",
    validation_views.validation_detail,
    name="validation_detail",
    ),

    path(
        "screenshots/<int:screenshot_id>/",
        validation_views.serve_screenshot,
        name="serve_screenshot",
    ),
    path(
    "runs/<int:run_id>/review/",
    validation_views.validation_detail,
    {"review_mode": True},
    name="review_detail",
    ),
    path(
        "runs/<int:run_id>/approve/",
        validation_views.approve_review,
        name="approve_review",
    ),
    path(
        "runs/<int:run_id>/send-back/",
        validation_views.send_back_review,
        name="send_back_review",
    ),
    path(
        "runs/<int:run_id>/merge/",
        validation_views.merge_approved_review,
        name="merge_approved_review",
    ),
    path(
        "deployments/<int:deployment_id>/verify/",
        validation_views.verify_deployment,
        name="verify_deployment",
    ),
    path(
        "deployments/<int:deployment_id>/rollback/",
        validation_views.rollback_deployment,
        name="rollback_deployment",
    ),

]
