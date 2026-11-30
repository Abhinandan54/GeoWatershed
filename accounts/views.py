from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import (
    LoginForm,
    ProfileUpdateForm,
    RegistrationForm,
    get_user_display_name,
    sync_user_full_name,
)

REMEMBER_ME_EXPIRY_SECONDS = 60 * 60 * 24 * 14  # 14 days


def register_view(request):
    """Register a new user and redirect to the login page on success."""
    if request.user.is_authenticated:
        return redirect('core:dashboard')

    if request.method == 'POST':
        form = RegistrationForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(
                request,
                'Registration successful! You can now log in with your credentials.',
            )
            return redirect('accounts:login')
        messages.error(request, 'Please correct the errors highlighted below.')
    else:
        form = RegistrationForm()

    return render(request, 'accounts/register.html', {'form': form})


def login_view(request):
    """Authenticate a user and redirect to the protected dashboard."""
    if request.user.is_authenticated:
        return redirect('core:dashboard')

    next_url = request.POST.get('next') or request.GET.get('next', '')

    if request.method == 'POST':
        form = LoginForm(request.POST)
        if form.is_valid():
            username = form.cleaned_data['username'].strip()
            password = form.cleaned_data['password']
            user = authenticate(request, username=username, password=password)

            if user is not None and user.is_active:
                login(request, user)
                if form.cleaned_data.get('remember_me'):
                    request.session.set_expiry(REMEMBER_ME_EXPIRY_SECONDS)
                else:
                    # Expire session when the browser closes
                    request.session.set_expiry(0)

                messages.success(
                    request,
                    f'Welcome back, {get_user_display_name(user)}!',
                )
                if next_url and url_has_allowed_host_and_scheme(
                    url=next_url,
                    allowed_hosts={request.get_host()},
                    require_https=request.is_secure(),
                ):
                    return redirect(next_url)
                return redirect('core:dashboard')

            messages.error(request, 'Invalid username or password. Please try again.')
    else:
        form = LoginForm()

    return render(
        request,
        'accounts/login.html',
        {'form': form, 'next_url': next_url},
    )


@require_POST
def logout_view(request):
    """Log out the current user via POST and redirect to the login page."""
    logout(request)
    messages.info(request, 'You have been securely logged out.')
    return redirect('accounts:login')


@login_required
def profile_view(request):
    """Display and safely update the logged-in user's profile."""
    display_name = get_user_display_name(request.user)

    if request.method == 'POST':
        form = ProfileUpdateForm(request.POST)
        if form.is_valid():
            sync_user_full_name(request.user, form.cleaned_data['full_name'])
            request.user.email = form.cleaned_data['email']
            request.user.save(update_fields=['email'])
            messages.success(request, 'Your profile has been updated successfully.')
            return redirect('accounts:profile')
        messages.error(request, 'Please fix the validation errors below.')
    else:
        form = ProfileUpdateForm(
            initial={
                'full_name': display_name,
                'email': request.user.email,
            }
        )

    context = {
        'form': form,
        'display_name': display_name,
        'active_nav': 'profile',
    }
    return render(request, 'accounts/profile.html', context)
