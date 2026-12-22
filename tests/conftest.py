import pytest


@pytest.fixture(autouse=True)
def isolated_folders(monkeypatch, tmp_path_factory):
    """Every test gets its own working-data and private folders (never the real ones)."""
    data = tmp_path_factory.mktemp("data")
    monkeypatch.setenv("PUBS_DATA", str(data))
    monkeypatch.setenv("PUBS_PRIVATE", str(tmp_path_factory.mktemp("private")))
    return data


@pytest.fixture(autouse=True)
def empty_confirmed_papers(monkeypatch, tmp_path_factory):
    """Tests never see the real confirmed papers unless they ask for them."""
    from facility_pubs import papers
    folder = tmp_path_factory.mktemp("papers")
    monkeypatch.setattr(papers, "papers_dir", lambda facility=None: folder)
    return folder


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """A test that forgets to replace a network call can never reach a real server."""
    import socket

    def refused(*args, **kwargs):
        raise AssertionError("tests must not use the network")
    monkeypatch.setattr(socket, "getaddrinfo", refused)
    monkeypatch.setattr(socket.socket, "connect", refused)
