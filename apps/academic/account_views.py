from axes.models import AccessAttempt, AccessFailureLog, AccessLog
from axes.utils import reset as reset_attempts
from django.contrib import messages
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_http_methods, require_POST, require_safe
from django.views.decorators.debug import sensitive_post_parameters

from .account_forms import AccountCreateForm, AccountEditForm, AccountPasswordForm
from .school_admin_views import _log, administrator_activity
from .views import _page, authorized_page, user_role


def manageable_accounts(actor):
    accounts = get_user_model().objects.all()
    if actor.is_superuser:
        return accounts
    accounts = accounts.filter(is_superuser=False)
    if actor.role == "ICT":
        accounts = accounts.filter(Q(role__in=["TEACHER", "GUIDANCE"]) | Q(pk=actor.pk))
    return accounts


def account_destination(administrators_only=False, self_service=False):
    if self_service:
        return "academic:my_account"
    return "academic:principal_administrators" if administrators_only else "academic:admin_accounts"


def scope_administrator_form(form):
    form.fields["role"].choices = [(value, label) for value, label in get_user_model().Role.choices if value in {"ADMIN", "ICT"}]
    if form.instance.pk and form.instance.is_superuser:
        form.fields["role"].choices = [(form.instance.role, "Principal / Super Admin (protected)")]
        form.fields["role"].disabled = True


def scoped_accounts(actor, administrators_only):
    accounts = manageable_accounts(actor)
    if administrators_only:
        accounts = accounts.filter(Q(role__in=["ADMIN", "ICT"]) | Q(is_superuser=True))
    return accounts


@authorized_page("administration")
@require_safe
def account_list(request, administrators_only=False):
    if administrators_only and user_role(request.user) != "admin":
        return HttpResponseForbidden("Only the Principal manages administrator accounts.")
    search = request.GET.get("q", "").strip()[:150]
    accounts = get_user_model().objects.order_by("username")
    if administrators_only:
        accounts = accounts.filter(Q(role__in=["ADMIN", "ICT"]) | Q(is_superuser=True))
    if search:
        accounts = accounts.filter(Q(username__icontains=search) | Q(first_name__icontains=search) | Q(last_name__icontains=search) | Q(email__icontains=search))
    page = Paginator(accounts, 30).get_page(request.GET.get("page"))
    page_accounts = list(page)
    manageable_ids = set(manageable_accounts(request.user).filter(pk__in=[account.pk for account in page_accounts]).values_list("pk", flat=True))
    return _page(
        request, "admin_accounts", "principal_accounts" if administrators_only else "admin_accounts", "Administrator Accounts" if administrators_only else "User Accounts",
        "Create and manage school accounts inside EduGuard.",
        account_page=page, search=search, administrators_only=administrators_only,
        account_rows=[(account, account.pk in manageable_ids) for account in page_accounts],
    )


@authorized_page("administration")
@sensitive_post_parameters("password1", "password2")
@require_http_methods(["GET", "POST"])
def account_create(request, administrators_only=False):
    if administrators_only and user_role(request.user) != "admin":
        return HttpResponseForbidden("Only the Principal manages administrator accounts.")
    form = AccountCreateForm(request.POST if request.method == "POST" else None, actor=request.user)
    if administrators_only:
        scope_administrator_form(form)
    if request.method == "POST":
        try:
            with transaction.atomic():
                # Use the same lock order as account editing. Validate recovery-email
                # uniqueness after waiting for another administrator's account save.
                list(get_user_model().objects.select_for_update().order_by("pk").values_list("pk", flat=True))
                if form.is_valid():
                    account = form.save()
                    _log(request, account, created=True, message="Created school account through EduGuard.")
                else:
                    account = None
        except IntegrityError:
            form.add_error(None, "An account with these details was saved by another request. Check existing accounts before trying again.")
        else:
            if account is not None:
                messages.success(request, "User account created successfully.")
                return redirect(account_destination(administrators_only))
    return _page(request, "admin_account_form", "principal_accounts" if administrators_only else "admin_accounts", "Create Administrator Account" if administrators_only else "Create User Account",
                 "Set the school role and initial password.", form=form,
                 back_route=account_destination(administrators_only))


@authorized_page("administration")
@require_http_methods(["GET", "POST"])
def account_edit(request, pk=None, administrators_only=False, self_service=False):
    if administrators_only and user_role(request.user) != "admin":
        return HttpResponseForbidden("Only the Principal manages administrator accounts.")
    if self_service:
        pk = request.user.pk
    with transaction.atomic():
        if request.method == "POST":
            # Serialize account changes, including the last-admin check.
            list(get_user_model().objects.select_for_update().order_by("pk").values_list("pk", flat=True))
        account = get_object_or_404(scoped_accounts(request.user, administrators_only), pk=pk)
        form = AccountEditForm(
            request.POST if request.method == "POST" else None,
            actor=request.user, instance=account,
        )
        if administrators_only:
            scope_administrator_form(form)
        if self_service:
            form.fields["role"].disabled = True
            form.fields["is_active"].disabled = True
        if request.method == "POST" and form.is_valid():
            try:
                with transaction.atomic():
                    account = form.save()
                    _log(request, account, message="Updated school account details, role, or active status through EduGuard.")
            except IntegrityError:
                form.add_error(None, "These account details conflict with another account. Reload and check the username and recovery email before saving again.")
            else:
                messages.success(request, "Account details saved.")
                return redirect(account_destination(administrators_only, self_service))
    active = "my_account" if self_service else "principal_accounts" if administrators_only else "admin_accounts"
    return _page(request, "admin_account_form", active, "My Account" if self_service else "Edit Administrator Account" if administrators_only else "Edit User Account",
                 "Update your profile and recovery email." if self_service else "Update profile, school role, or active status.", form=form, account=account,
                 self_service=self_service, back_route=account_destination(administrators_only, self_service))


@authorized_page("administration")
@sensitive_post_parameters("new_password1", "new_password2")
@require_http_methods(["GET", "POST"])
def account_password(request, pk=None, administrators_only=False, self_service=False):
    if administrators_only and user_role(request.user) != "admin":
        return HttpResponseForbidden("Only the Principal manages administrator accounts.")
    if self_service:
        pk = request.user.pk
    with transaction.atomic():
        # Recheck scope against the locked account before validating and saving.
        accounts = scoped_accounts(request.user, administrators_only)
        if request.method == "POST":
            accounts = accounts.select_for_update()
        account = get_object_or_404(accounts, pk=pk)
        form = AccountPasswordForm(account, request.POST if request.method == "POST" else None)
        if request.method == "POST" and form.is_valid():
            try:
                with transaction.atomic():
                    account = form.save()
                    _log(request, account, message="Administrator set a new account password through EduGuard.")
            except IntegrityError:
                account.refresh_from_db(fields=['password'])
                form.add_error(None, "The password could not be saved. No changes were made. Reload the account and try again.")
            else:
                if account.pk == request.user.pk:
                    update_session_auth_hash(request, account)
                messages.success(request, "Password updated. The new password is required for future sign-ins.")
                return redirect(account_destination(administrators_only, self_service))
    active = "my_account" if self_service else "principal_accounts" if administrators_only else "admin_accounts"
    return _page(request, "admin_account_form", active, "Change My Password" if self_service else "Set Account Password",
                 f"Account: {account.username}", form=form, account=account, password_reset=True,
                 self_service=self_service, back_route=account_destination(administrators_only, self_service))


@authorized_page("administration")
@require_safe
def login_security(request):
    search = request.GET.get("q", "").strip()[:150]
    attempts = AccessAttempt.objects.select_related("expiration").order_by("-attempt_time", "-pk")
    if search:
        attempts = attempts.filter(Q(username__icontains=search) | Q(ip_address__icontains=search))
    page = Paginator(attempts, 25).get_page(request.GET.get("page"))
    if user_role(request.user) == 'ict':
        from .ict_workspace import annotate_lockout_entries
        page.object_list = annotate_lockout_entries(page.object_list, request)
    protected = Q(is_superuser=True)
    if request.user.role == "ICT" and not request.user.is_superuser:
        protected |= Q(role="ADMIN")
    protected_names = set(get_user_model().objects.filter(protected).values_list("username", flat=True))
    protected_names = {name.casefold() for name in protected_names}
    return _page(
        request, "admin_login_security", "admin_security", "Login Security",
        "Review failed sign-ins and reset a specific username/IP combination.",
        attempt_page=page, search=search,
        attempt_rows=[(attempt, bool(attempt.username and attempt.ip_address and (
            request.user.is_superuser or attempt.username.casefold() not in protected_names
        ))) for attempt in page],
        recent_logins=AccessLog.objects.order_by("-attempt_time")[:20],
        recent_failures=AccessFailureLog.objects.order_by("-attempt_time")[:20],
    )


@authorized_page("administration")
@require_POST
def login_unlock(request, pk):
    attempt = get_object_or_404(AccessAttempt, pk=pk)
    if not attempt.username or not attempt.ip_address:
        return HttpResponseBadRequest("A username and IP address are required for a scoped reset.")
    protected = Q(is_superuser=True)
    if request.user.role == "ICT" and not request.user.is_superuser:
        protected |= Q(role="ADMIN")
    if not request.user.is_superuser and get_user_model().objects.filter(protected, username__iexact=attempt.username).exists():
        return HttpResponseForbidden("Only a protected administrator may reset these attempts.")
    with transaction.atomic():
        reset_attempts(ip=attempt.ip_address, username=attempt.username, ip_or_username=False)
        _log(request, attempt, message=f"Reset failed login attempts for {attempt.username} at {attempt.ip_address} through EduGuard.")
    messages.success(request, "Failed attempts reset for the selected username and IP. Other login history is retained.")
    return redirect("academic:admin_login_security")


@authorized_page("administration")
@require_safe
def activity_log(request):
    entries = administrator_activity(request.user)
    page = Paginator(entries, 40).get_page(request.GET.get("page"))
    display = {}
    if user_role(request.user) == 'ict':
        from .ict_workspace import technical_activity_rows
        display['ict_activity_rows'] = technical_activity_rows(page)
    return _page(request, "admin_activity", "admin_activity", "Administrator Activity",
                 "Audit history of account and school-record changes.",
                 activity_page=page, **display)
