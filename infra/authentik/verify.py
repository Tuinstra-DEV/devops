"""Check a running authentik against the settings in this folder.

Run after every start, update or change (see docs/playbooks/authentik.md):

    docker compose exec -T worker ak shell -c "$(cat verify.py)"

On a first start authentik applies its blueprints in parallel, and two of them
can deadlock in PostgreSQL. It retries only once an hour, so retry here.
"""
import sys
import time
from datetime import timedelta
from pathlib import Path

from django.utils.timezone import now

from authentik.admin.models import SystemSettings
from authentik.blueprints.models import BlueprintInstance
from authentik.blueprints.v1.tasks import apply_blueprint, blueprints_find
from authentik.brands.models import Brand
from authentik.core.models import Application
from authentik.events.models import Event
from authentik.flows.models import Flow
from authentik.lib.utils.time import timedelta_from_string
from authentik.outposts.models import OutpostServiceConnection
from authentik.policies.models import PolicyBinding
from authentik.providers.oauth2.models import OAuth2Provider


# The look of the login pages. authentik only notices a change in a blueprint
# itself, not in the style sheet that login.yaml reads.
LOGIN, STYLE = "tuinstra/login.yaml", Path("/blueprints/tuinstra/login.css").read_text().strip()


def pending():
    """Files that are missing in the database, failed, or changed since."""
    known = {b.path: b for b in BlueprintInstance.objects.filter(enabled=True)}
    disabled = set(BlueprintInstance.objects.filter(enabled=False).values_list("path", flat=True))
    names = []
    for file in blueprints_find():
        if file.path in disabled or (
            file.meta and file.meta.labels.get("blueprints.goauthentik.io/instantiate") == "false"
        ):
            continue
        instance = known.get(file.path)
        old_style = file.path == LOGIN and not Brand.objects.filter(
            default=True, branding_custom_css=STYLE
        ).exists()
        if old_style or not instance or instance.status != "successful" or instance.last_applied_hash != file.hash:
            names.append((file.path, instance))
    return names


deadline = time.monotonic() + 240
retry_at = time.monotonic() + 45
while (waiting := pending()) and time.monotonic() < deadline:
    if time.monotonic() > retry_at:
        for _, item in waiting:
            if item:
                apply_blueprint.send_with_options(args=(item.pk,), rel_obj=item)
                time.sleep(5)
        retry_at = time.monotonic() + 45
    time.sleep(3)

problems = [f"blueprint not applied: {path}" for path, _ in pending()]

brand = Brand.objects.filter(default=True).select_related("flow_authentication").first()
if not brand or not brand.flow_authentication or brand.flow_authentication.slug != "passkey-login":
    problems.append("the default login is not the passkey login")
megafoon = OAuth2Provider.objects.filter(name="megafoon").select_related("authentication_flow").first()
if not megafoon or not megafoon.authentication_flow or megafoon.authentication_flow.slug != "megafoon-login":
    problems.append("Megafoon does not have its own login page")
# A login page of a project differs in looks only.
steps = {
    flow.slug: list(flow.flowstagebinding_set.order_by("order").values_list("stage__name", flat=True))
    for flow in Flow.objects.filter(slug__in=("passkey-login", "megafoon-login"))
}
if steps.get("megafoon-login") != ["passkey-login-validate", "passkey-login-session"] or steps[
    "megafoon-login"
] != steps.get("passkey-login"):
    problems.append("the login of Megafoon does not ask the same as the default login")
if brand and brand.flow_recovery_id:
    problems.append("a public recovery flow is switched on")
for slug in ("default-authentication-flow", "default-password-change"):
    if not PolicyBinding.objects.filter(
        target__flow__slug=slug, policy__name="deny-password-flows", enabled=True
    ).exists():
        problems.append(f"password flow is open: {slug}")
for application in Application.objects.all():
    if not PolicyBinding.objects.filter(
        target=application, group__isnull=False, enabled=True, negate=False
    ).exists():
        problems.append(f"application is open to every account: {application.slug}")
for provider in OAuth2Provider.objects.all():
    if not provider.signing_key_id:
        problems.append(f"provider has no signing key: {provider.name}")
if OutpostServiceConnection.objects.exists():
    problems.append("authentik is connected to a Docker or Kubernetes host")

# These settings cannot be in a blueprint. Gravatar would tell an outside company who logs in.
SystemSettings.objects.exclude(avatars="initials").update(avatars="initials")
# The privacy page of Megafoon promises a year at most.
year = timedelta(days=365)
if timedelta_from_string(SystemSettings.objects.get().event_retention) > year:
    problems.append("events, with the address of the visitor, are kept for more than 365 days")
if Event.objects.filter(expiring=False).exists() or Event.objects.filter(expires__gt=now() + year).exists():
    problems.append("some events stay for more than 365 days, although the setting is right")

for problem in problems:
    print(f"VERIFY FAILED: {problem}")
if problems:
    sys.exit(1)
print("VERIFY OK")
