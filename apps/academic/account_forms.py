from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import SetPasswordForm, UserCreationForm
from django.db.models import Q


User = get_user_model()
ACCOUNT_FIELDS = ["username", "first_name", "last_name", "email", "role", "is_active"]


def style_account_fields(fields):
    for field in fields.values():
        if isinstance(field.widget, forms.CheckboxInput):
            continue
        field.widget.attrs["class"] = "select-input full-width" if isinstance(field.widget, forms.Select) else "text-input"


def can_assign_administrators(actor):
    return bool(actor and (actor.is_superuser or actor.role == User.Role.ADMIN))


def restrict_role_choices(form, actor):
    if not can_assign_administrators(actor):
        form.fields["role"].choices = [(value, label) for value, label in User.Role.choices
                                      if value in {User.Role.TEACHER, User.Role.GUIDANCE}]
        form.fields["role"].help_text = "Only the Principal can assign Principal or ICT Coordinator access."


class RecoveryEmailMixin:
    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This email is already used by another account. Use a unique email for OTP recovery.")
        return email


class AccountCreateForm(RecoveryEmailMixin, UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ACCOUNT_FIELDS

    def __init__(self, *args, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        restrict_role_choices(self, actor)
        self.fields["email"].required = True
        self.fields["email"].help_text = "A unique email address is required for forgot-password OTP."
        style_account_fields(self.fields)


class AccountEditForm(RecoveryEmailMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ACCOUNT_FIELDS

    def __init__(self, *args, actor, **kwargs):
        self.actor = actor
        super().__init__(*args, **kwargs)
        restrict_role_choices(self, actor)
        if not can_assign_administrators(actor) and self.instance.pk == actor.pk:
            self.fields["role"].choices = [(self.instance.role, self.instance.get_role_display())]
            self.fields["role"].disabled = True
        self.fields["email"].required = True
        self.fields["email"].help_text = "A unique email address is required for forgot-password OTP."
        style_account_fields(self.fields)

    def clean_username(self):
        username = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=username).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This username is already in use.")
        return username

    def clean(self):
        data = super().clean()
        if self.instance.is_superuser and data.get("role") and data["role"] != self.instance.role:
            self.add_error("role", "A protected Principal account cannot change roles through this form.")
        if self.instance.pk == self.actor.pk:
            if not data.get("is_active"):
                self.add_error("is_active", "You cannot deactivate your own account.")
            if data.get("role") and data["role"] != self.instance.role:
                self.add_error("role", "You cannot change your own role. Ask another authorized administrator.")
        remains_admin = data.get("is_active") and (self.instance.is_superuser or data.get("role") == "ADMIN")
        if not remains_admin and self.instance.is_active and (self.instance.is_superuser or self.instance.role == "ADMIN"):
            others = User.objects.filter(Q(role="ADMIN") | Q(is_superuser=True), is_active=True).exclude(pk=self.instance.pk)
            if not others.exists():
                raise forms.ValidationError("At least one active administrator must remain.")
        return data


class AccountPasswordForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_account_fields(self.fields)

    def save(self, commit=True):
        user = super().save(commit=False)
        if commit:
            # A password change must not overwrite profile/role updates from another request.
            user.save(update_fields=["password"])
        return user
