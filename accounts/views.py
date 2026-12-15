from django.shortcuts import render, redirect
from django.contrib.auth import login
from django.contrib.auth.forms import UserCreationForm
from django.db import transaction

from core.rbac import assign_owner_role

def register(request):
    """Register a new user.

    An already-authenticated user has no use for the registration form. The
    navbar correctly shows the signed-in state (``user.is_authenticated`` in
    ``base.html``), but without this guard a logged-in user who follows a stale
    "Register" link -- or revisits ``/accounts/register/`` -- would see the
    form with no way to know they are already signed in. Redirecting them to
    the post-login landing keeps the auth state consistent across the UI.
    """
    if request.user.is_authenticated:
        return redirect('learning_logs:index')
    if request.method != 'POST':
        # Display blank registration form.
        form = UserCreationForm()
    else:
        # Process completed form.
        form = UserCreationForm(data=request.POST)
        if form.is_valid():
            with transaction.atomic():
                new_user = form.save()
                assign_owner_role(new_user)
            # Log the user in and then redirect to home page.
            login(request, new_user)
            return redirect('learning_logs:index')

    # Display a blank or invalid form.
    context = {'form': form}
    return render(request, 'registration/register.html', context)

