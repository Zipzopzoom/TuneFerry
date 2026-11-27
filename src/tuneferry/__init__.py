"""TuneFerry - synchronize and convert a music library to a digital audio player."""

# The version comes from the git tag; setuptools-scm writes _version.py on install/build.
try:
    from ._version import version as __version__
except ImportError:  # running from a source tree that was never installed
    try:
        from importlib.metadata import version as _dist_version

        __version__ = _dist_version("tuneferry")
    except Exception:
        __version__ = "0+unknown"
