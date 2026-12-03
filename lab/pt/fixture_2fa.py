from django.contrib.auth import get_user_model
from django.utils import timezone

from my_practice.models.two_factor import TwoFactorDevice
from my_practice.utils.two_factor import generate_secret

User = get_user_model()
admin = User.objects.get(username="admin")
TwoFactorDevice.objects.filter(user=admin).delete()
secret = generate_secret()
TwoFactorDevice.objects.create(user=admin, secret=secret, confirmed_at=timezone.now())
print("SECRET", secret)
