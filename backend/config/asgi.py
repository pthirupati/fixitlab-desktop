import os
from channels.routing import ProtocolTypeRouter, URLRouter
from channels.security.websocket import AllowedHostsOriginValidator
from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

django_asgi_app = get_asgi_application()

# Import AFTER django setup to avoid AppRegistryNotReady
from apps.terminal.middleware import JWTAuthMiddleware
import apps.terminal.routing
from desktop.guard import LocalGuardWebsocket  # inert outside the desktop app

application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": LocalGuardWebsocket(AllowedHostsOriginValidator(
        JWTAuthMiddleware(
            URLRouter(
                apps.terminal.routing.websocket_urlpatterns
            )
        )
    )),
})
