import json
import re
import secrets
from datetime import timedelta
from functools import wraps
from urllib.parse import urlencode, quote
from urllib.request import urlopen
from django.conf import settings
from django.contrib.auth import authenticate, login as password_login
from django.core.cache import cache
from django.db import transaction
from django.middleware.csrf import rotate_token
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from .models import Challenge


def normalized(value):
    return "".join(str(int(c)) if c.isdecimal() else c for c in value.strip())


def send_code(phone, code):
    if not settings.SMS_KEY or not settings.SMS_TEMPLATE:
        raise ValueError("SMS configuration missing")
    url = f"https://api.kavenegar.com/v1/{quote(settings.SMS_KEY, safe='')}/verify/lookup.json"
    data = urlencode({"receptor": phone, "template": settings.SMS_TEMPLATE, "token": code}).encode()
    with urlopen(url, data=data, timeout=6) as result:
        if json.load(result)["return"]["status"] != 200:
            raise ValueError("SMS delivery failed")


def is_manager(request):
    if request.user.is_authenticated and request.user.get_username() == settings.MANAGER_USERNAME:
        return True
    return bool(settings.MANAGER_PHONE and request.session.get("manager") == settings.MANAGER_PHONE)


def manager_only(view):
    @never_cache
    @wraps(view)
    def protected(request, *args, **kwargs):
        if not is_manager(request):
            return redirect("login")
        return view(request, *args, **kwargs)
    return protected


@never_cache
@require_http_methods(["GET","POST"])
def login(request):
    if is_manager(request):
        return redirect("dashboard")
    error = ""
    if request.method == "POST":
        now = timezone.now()
        if request.POST.get("action") == "password":
            key = "manager-password:" + request.META.get("REMOTE_ADDR", "")
            if cache.get(key, 0) >= 8:
                error = "چند دقیقه دیگر دوباره تلاش کنید."
            else:
                user = authenticate(request, username=request.POST.get("username"), password=request.POST.get("password"))
                if user is not None and user.get_username() == settings.MANAGER_USERNAME:
                    cache.delete(key)
                    password_login(request, user)
                    return redirect("dashboard")
                if not cache.add(key, 1, 300):
                    cache.incr(key)
                error = "نام کاربری یا رمز عبور صحیح نیست."
        elif request.POST.get("action") == "verify":
            nonce = request.session.get("nonce", "")
            code = normalized(request.POST.get("code", ""))
            with transaction.atomic():
                challenge = Challenge.objects.filter(pk=1).first()
                if nonce and challenge and challenge.issued > now-timedelta(minutes=3) and challenge.attempts < 5:
                    challenge.attempts += 1
                    challenge.save(update_fields=["attempts"])
                    digest = salted_hmac("manager-otp", nonce + code).hexdigest()
                    if constant_time_compare(digest, challenge.digest):
                        challenge.digest = ""
                        challenge.save(update_fields=["digest"])
                        request.session.flush()
                        request.session["manager"] = settings.MANAGER_PHONE
                        rotate_token(request)
                        return redirect("dashboard")
            error = "کد معتبر نیست یا زمان استفاده از آن گذشته است."
        else:
            phone = normalized(request.POST.get("phone",""))
            if not re.fullmatch(r"09[0-9]{9}", phone) or phone != settings.MANAGER_PHONE:
                error = "امکان ارسال کد برای این شماره وجود ندارد."
            else:
                nonce = secrets.token_hex(16)
                code = f"{secrets.randbelow(1000000):06d}"
                with transaction.atomic():
                    previous = Challenge.objects.filter(pk=1).first()
                    if previous and previous.issued > now-timedelta(seconds=60):
                        error = "برای ارسال مجدد یک دقیقه صبر کنید."
                    else:
                        Challenge.objects.update_or_create(pk=1, defaults={
                            "issued":now, "attempts":0, "digest":salted_hmac("manager-otp", nonce + code).hexdigest()})
                if not error:
                    try:
                        send_code(phone, code)
                    except (OSError, ValueError, KeyError):
                        error = "ارسال پیامک انجام نشد. تنظیمات پیامک را بررسی کنید و دوباره تلاش کنید."
                    else:
                        request.session["nonce"] = nonce
                        return redirect("login")
    return render(request,"ledger/login.html",{"sms_enabled":bool(settings.MANAGER_PHONE), "waiting":bool(request.session.get("nonce")), "error":error})


@require_POST
def logout(request):
    request.session.flush()
    return redirect("login")
