from my_practice.models import LoginThrottle
from my_practice.models.two_factor import TwoFactorDevice

LoginThrottle.objects.all().delete()
TwoFactorDevice.objects.filter(user__username="admin").update(last_used_step=0)
print("cleared")
