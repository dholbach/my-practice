# Run in the lab VM: ./prod.py manage shell < fixture_two_practices.py
# Adds a second practice with its own non-superuser (carol) and one client, so cross-practice
# tests have a user who owns nothing the demo practice owns. Demo data only.
from django.contrib.auth import get_user_model

from my_practice.models import Client, Practice, UserPractice

User = get_user_model()
beta, _ = Practice.objects.get_or_create(
    slug="beta-praxis",
    defaults={"name": "Beta Praxis", "title": "Praxis", "email": "mail@example.com"},
)
carol, created = User.objects.get_or_create(
    username="carol", defaults={"email": "carol@example.com"}
)
carol.is_superuser = carol.is_staff = False
carol.set_password("lab-Passw0rd-carol")
carol.save()
UserPractice.objects.get_or_create(user=carol, practice=beta, defaults={"is_owner": True})
Client.objects.get_or_create(
    client_code="BB-1", defaults={"practice": beta, "full_name": "Anna Beta"}
)
print("practices:", list(Practice.objects.values_list("id", "slug")))
print("carol practices:", list(carol.practices.values_list("slug", flat=True)))
print("clients per practice:", {p.slug: p.clients.count() for p in Practice.objects.all()})
