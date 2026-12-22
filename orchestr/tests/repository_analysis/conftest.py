import pytest


@pytest.fixture
def outside_link():
    """Exercise real links even on Windows without the symlink privilege."""
    def create(link, target, directory):
        try:
            link.symlink_to(target, target_is_directory=directory)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
            if directory:
                import _winapi
                _winapi.CreateJunction(str(target), str(link))
            else:
                link.hardlink_to(target)
    return create
