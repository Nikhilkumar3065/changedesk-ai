from django import forms
from django.conf import settings

from .models import ClientSite


class ClientSiteForm(forms.ModelForm):

    github_repo = forms.ChoiceField(
        label="GitHub Repository"
    )

    class Meta:

        model = ClientSite

        fields = [
            'client_name',
            'client_email',
            'site_name',
            'github_repo',
            'github_branch',
            'live_url',
        ]

        labels = {
            'github_branch': 'GitHub Branch',
            'live_url': 'Live Website URL',
        }

    def __init__(self, *args, workspace, **kwargs):

        super().__init__(*args, **kwargs)

        self.workspace = workspace

        allowed_repositories = (
            settings.DEMO_SITE_REPOSITORIES.get(
                workspace.id, []
            )
        )

        self.fields['github_repo'].choices = [
            ('', '-- Select Repository --')
        ] + [
            (repo, repo)
            for repo in allowed_repositories
        ]

        self.fields['github_branch'].initial = 'main'

        if self.instance.pk:

            # Repository cannot be changed after registration

            self.fields['github_repo'].disabled = True

    def clean_github_repo(self):

        repository = self.cleaned_data['github_repo']

        allowed = settings.DEMO_SITE_REPOSITORIES.get(
            self.workspace.id, []
        )

        if repository not in allowed:

            raise forms.ValidationError(
                "This repository is not assigned to your agency."
            )

        existing = ClientSite.objects.filter(
            workspace=self.workspace,
            github_owner=settings.DEMO_GITHUB_OWNER,
            github_repo=repository
        )

        if self.instance.pk:

            existing = existing.exclude(
                pk=self.instance.pk
            )

        if existing.exists():

            raise forms.ValidationError(
                "This repository is already registered."
            )

        return repository

    def clean_github_branch(self):

        branch = self.cleaned_data['github_branch'].strip()

        if branch != 'main':

            raise forms.ValidationError(
                "Our demo websites use the main branch."
            )

        return branch

    def clean_live_url(self):

        live_url = self.cleaned_data['live_url']

        repository = self.cleaned_data.get('github_repo')

        if repository:

            owner = settings.DEMO_GITHUB_OWNER.lower()

            expected_url = (
                f"https://{owner}.github.io/{repository}/"
            )

            if live_url.rstrip('/') != expected_url.rstrip('/'):

                raise forms.ValidationError(
                    f"Expected website URL: {expected_url}"
                )

            return expected_url

        return live_url