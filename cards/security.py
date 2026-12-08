def client_ip(request):
    """The visitor's address, for the login and demo account limits.

    On Railway every request reaches the app from the proxy, so REMOTE_ADDR is
    the proxy's address. Railway's edge puts the visitor's in X-Real-IP,
    overwriting anything the visitor sent. Elsewhere that header can be forged,
    so revisit this if the app moves hosts.
    """
    return request.META.get("HTTP_X_REAL_IP") or request.META.get("REMOTE_ADDR")
