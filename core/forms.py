from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .models import WorkspaceMember


# ==========================================
# Agency Signup Form
# ==========================================

class SignupForm(UserCreationForm):

    workspace_name = forms.CharField(
        max_length=150,
        label="Agency Name",
        widget=forms.TextInput(
            attrs={
                'placeholder': 'Enter your agency name'
            }
        )
    )

    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(
            attrs={
                'placeholder': 'Enter your email address'
            }
        )
    )

    class Meta:

        model = User

        fields = [
            'workspace_name',
            'username',
            'email',
            'password1',
            'password2',
        ]


# ==========================================
# Team Invitation Form
# ==========================================

class InvitationForm(forms.Form):

    email = forms.EmailField(
        label="Member Email",
        widget=forms.EmailInput(
            attrs={
                'placeholder': 'Enter member email'
            }
        )
    )

    role = forms.ChoiceField(
        label="Select Member Role",
        choices=[
            ('', '-- Select a Role --'),
            ('admin', 'Admin'),
            ('editor', 'Editor'),
            ('reviewer', 'Reviewer'),
        ],
        required=True
    )

    send_email = forms.BooleanField(
        required=False,
        label="Send invitation by email"
    )

    def clean_email(self):
        return self.cleaned_data['email'].strip().lower()


# ==========================================
# Invited User Registration Form
# ==========================================

class InvitationSignupForm(UserCreationForm):

    class Meta:

        model = User

        fields = [
            'username',
            'password1',
            'password2',
        ]