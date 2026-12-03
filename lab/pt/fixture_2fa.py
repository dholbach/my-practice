from django.contrib.auth import get_user_model
from django.utils import timezone

from my_practice.models.two_factor import TwoFactorDevice

# A fixed, published example secret: the lab holds demo data only, and a constant keeps a real
# secret out of logs. The harness is given the same value as PT_TOTP_SECRET.
LAB_SECRET = "JBSWY3DPEHPK3PXP"

User = get_user_model()
admin = User.objects.get(username="admin")
TwoFactorDevice.objects.filter(user=admin).delete()
TwoFactorDevice.objects.create(user=admin, secret=LAB_SECRET, confirmed_at=timezone.now())
print("admin has a confirmed two-factor device")
