"""Verified TLS for Python.org installations without a populated default CA file."""
import ssl


def tls_context():
    import certifi
    context = ssl.create_default_context()
    # Add maintained public roots to the system/configured store. Never disable
    # hostname or certificate validation, and retain custom trusted authorities.
    context.load_verify_locations(cafile=certifi.where())
    return context
