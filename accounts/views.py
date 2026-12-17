from django.contrib.auth import login, logout
from django.contrib.auth.forms import AuthenticationForm
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .forms import SignUpForm
from .models import User


def signup_view(request):
    ref_code = request.GET.get("ref") or request.POST.get("ref_code", "")
    form = SignUpForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        from django.db import transaction

        with transaction.atomic():
            user = form.save(commit=False)
            if ref_code:
                user.referred_by = User.objects.filter(referral_code=ref_code).first()
            user.save()
        login(request, user)
        return redirect("dashboard")
    return render(request, "accounts/signup.html", {"form": form, "ref_code": ref_code})


def login_view(request):
    form = AuthenticationForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        login(request, user)
        if user.is_staff:
            return redirect("analytics")
        from store.models import Vendor

        if Vendor.objects.filter(user=user).exists():
            return redirect("vendor_dashboard")
        return redirect("dashboard")
    return render(request, "accounts/login.html", {"form": form})


@require_POST
def logout_view(request):
    logout(request)
    return redirect("login")
