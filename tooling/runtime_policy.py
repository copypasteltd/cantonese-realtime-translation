"""Explicit runtime lock; importing product code must not launch content services."""
import os

def require_runtime_authorization():
    if os.environ.get('CANTO_RUNTIME_AUTHORIZED') != '1':
        raise SystemExit('CODE BUILD ONLY: services are stopped. Explicit user authorization and CANTO_RUNTIME_AUTHORIZED=1 are required before starting content services.')
