#The visitor's address. Every request reaches the app through nginx, so REMOTE_ADDR is
#always nginx itself; nginx writes the real one into X-Real-IP (and overwrites anything
#the visitor sent). X-Forwarded-For starts with whatever the visitor typed: never use it.

import ipaddress


def client_ip(request):
    for raw in (request.META.get('HTTP_X_REAL_IP', ''), request.META.get('REMOTE_ADDR', '')):
        try:
            return str(ipaddress.ip_address(raw.strip()))
        except ValueError:
            continue
    return None


def lock_ip(request):
    #For the sign-in lock: one home or phone has a whole IPv6 /64, so it counts as one.
    ip = client_ip(request)
    if ip and ':' in ip:
        addr = ipaddress.ip_address(ip)
        if addr.ipv4_mapped:
            return str(addr.ipv4_mapped)
        return str(ipaddress.ip_network(f'{ip}/64', strict = False).network_address)
    return ip
