from django import forms

from .models import AIExecutionSettings


class GitHubSettingsForm(forms.Form):

    github_owner = forms.RegexField(
        regex=r'^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$',
        max_length=39,
        label='GitHub owner',
    )

    github_token = forms.CharField(
        label='Personal access token',
        required=False,
        max_length=512,
        widget=forms.PasswordInput(
            attrs={'autocomplete': 'new-password'}
        ),
        help_text='Leave blank to keep the existing token for the same owner.',
    )


class GmailSettingsForm(forms.Form):

    email_address = forms.EmailField(
        label='Gmail inbox address'
    )

    app_password = forms.CharField(
        label='Gmail application password',
        required=False,
        max_length=128,
        widget=forms.PasswordInput(
            attrs={'autocomplete': 'new-password'}
        ),
        help_text='Leave blank to keep the existing password for the same inbox.',
    )

    def clean_email_address(self):

        email = self.cleaned_data['email_address'].lower()

        local, domain = email.rsplit('@', 1)

        if domain != 'gmail.com' or '+' in local:

            raise forms.ValidationError(
                'Use a dedicated @gmail.com test inbox, not an alias.'
            )

        return local.replace('.', '') + '@gmail.com'

    def clean_app_password(self):

        return ''.join(
            self.cleaned_data['app_password'].split()
        )


class AIExecutionSettingsForm(forms.ModelForm):

    class Meta:

        model = AIExecutionSettings

        fields = [
            'max_tool_calls',
            'max_ai_rounds',
            'max_execution_seconds',
            'max_output_tokens',
            'max_estimated_cost',
            'max_auto_fix_attempts',
            'max_concurrent_runs_per_site',
        ]

        labels = {
            'max_tool_calls':
                'Maximum tool calls',

            'max_ai_rounds':
                'Maximum AI interaction rounds',

            'max_execution_seconds':
                'Maximum execution time (seconds)',

            'max_output_tokens':
                'Maximum cumulative output tokens',

            'max_estimated_cost':
                'Maximum estimated cost (USD)',

            'max_auto_fix_attempts':
                'Automatic validation repair attempts (0 or 1)',

            'max_concurrent_runs_per_site':
                'Concurrent AI runs per website',
        }