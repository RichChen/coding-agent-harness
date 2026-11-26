"""I-39: record daemon and container kernel versions without touching resume identity."""
import asyncio

from src.execution.docker import DockerExecutionBackend, daemon_environment

INFO = {"OSType": "linux", "ServerVersion": "27.3.1", "KernelVersion": "5.15.167.4-microsoft-standard-WSL2",
        "OperatingSystem": "Docker Desktop", "CgroupVersion": "2", "MemoryLimit": True}


def test_daemon_environment_whitelists_version_fields():
    env = daemon_environment(dict(INFO, Secret="x"))
    assert env == dict(daemon_version="27.3.1", daemon_kernel_version="5.15.167.4-microsoft-standard-WSL2",
                       daemon_operating_system="Docker Desktop", cgroup_version="2",
                       container_kernel_version=None)
    assert daemon_environment({})["daemon_version"] is None


def test_kernel_probe_records_uname_and_never_raises(monkeypatch):
    backend = DockerExecutionBackend()
    backend.environment = daemon_environment(INFO)

    async def ok(*args, **kwargs):
        assert args[0] == "exec" and "os.uname().release" in args[-1]
        return 0, b"5.15.167.4-microsoft-standard-WSL2\n", b""
    monkeypatch.setattr(backend, "_control", ok)
    asyncio.run(backend._probe_kernel())
    assert backend.environment["container_kernel_version"] == "5.15.167.4-microsoft-standard-WSL2"

    async def boom(*args, **kwargs):
        raise OSError("gone")
    monkeypatch.setattr(backend, "_control", boom)
    asyncio.run(backend._probe_kernel())
    assert backend.environment["container_kernel_probe_error"] == "OSError"


def test_environment_is_not_part_of_capabilities():
    backend = DockerExecutionBackend()
    before = dict(backend.capabilities)
    backend.environment = daemon_environment(INFO)
    backend.environment["container_kernel_version"] = "6.1"
    # capabilities feed runtime_fingerprint and the resume manifest; they must not change.
    assert backend.capabilities == before
    assert not {"daemon_version", "container_kernel_version", "environment"} & set(before)
