from django.contrib.auth import get_user_model

from my_practice.models import LoginThrottle

User = get_user_model()
for n in range(1, 8):
    u, _ = User.objects.get_or_create(username=f"thr{n}")
    u.set_password("lab-Passw0rd-thr")
    u.is_superuser = u.is_staff = False
    u.save()

LoginThrottle.objects.all().delete()
print("users:", User.objects.filter(username__startswith="thr").count())
