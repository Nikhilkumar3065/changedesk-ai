from django.urls import path
from django.contrib.auth import views as auth_views

from . import views
from . import team_views
from . import site_views


urlpatterns = [

    path(
        '',
        views.home,
        name='home'
    ),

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

]