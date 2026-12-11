from django.conf import settings


def site_settings(request):
    return {
        "social_links": getattr(settings, "INVITEORA_SOCIAL_LINKS", {}),
    }
