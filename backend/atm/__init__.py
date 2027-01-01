import os

# Given to the published images by the release workflow.
__version__ = os.environ.get("ATM_SERVER_VERSION") or "dev"
