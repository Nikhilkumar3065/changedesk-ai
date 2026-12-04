from django import forms

from .models import ChangeRequest, ClientSite


class ChangeRequestForm(forms.ModelForm):

    class Meta:

        model = ChangeRequest

        fields = [
            'site',
            'title',
            'description',
            'requester_email',
            'target_page',
        ]

        labels = {
            'site': 'Client Website',
            'title': 'Request Title',
            'description': 'Request Description',
            'requester_email': 'Requester Email',
            'target_page': 'Target Page (Optional)',
        }

        widgets = {

            'title': forms.TextInput(
                attrs={
                    'placeholder': 'Example: Update contact number'
                }
            ),

            'description': forms.Textarea(
                attrs={
                    'rows': 6,
                    'placeholder': (
                        'Describe the website changes '
                        'requested by the client.'
                    )
                }
            ),

            'requester_email': forms.EmailInput(
                attrs={
                    'placeholder': 'client@example.com'
                }
            ),

            'target_page': forms.TextInput(
                attrs={
                    'placeholder': 'Example: contact.html'
                }
            ),
        }

    def __init__(self, *args, workspace, **kwargs):

        super().__init__(*args, **kwargs)

        self.workspace = workspace

        self.fields['site'].queryset = (
            ClientSite.objects.filter(
                workspace=workspace,
                is_active=True
            ).order_by('site_name')
        )

        self.fields['site'].required = True

        self.fields['requester_email'].required = True

        self.fields['target_page'].required = False

        self.fields['site'].empty_label = (
            'Select a client website'
        )

        self.fields['target_page'].help_text = (
            'Leave blank if you do not know the target page.'
        )

    def clean_site(self):

        site = self.cleaned_data['site']

        if (
            site.workspace_id != self.workspace.pk
            or not site.is_active
        ):

            raise forms.ValidationError(
                'This website is not available in your workspace.'
            )

        return site