"""
The asynchronous API of the SDK.
"""
try:
    import httpx  # noqa: F401
except ImportError as e:
    raise ImportError("The asynchronous client requires the httpx package, which is a dependency of acquiring-sdk-python; "
                      "install it with: pip install httpx") from e
