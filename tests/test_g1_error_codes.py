"""G1 structured error codes: classification, host/container consistency, loop accounting.

Real-Docker consistency runs are opt-in (HARNESS_DOCKER_TESTS=1). The fake-backend variant replays
stderr strings captured from a real Docker run (docker 29.8.2, python 3.12 image) so CI checks the
same mapping without Docker.
"""
import os
import time
from pathlib import Path

import pytest

from src.execution.base import ExecutionResult, ExecutionStatus, StreamCapture
from src.llm.client import LLMResponse, ToolCall
from src.policy.budget import Budget
from src.policy.rules import CommandPolicy
from src.policy.sandbox import Sandbox
from src.runtime.loop import AgentLoop
from src.tools.base import ToolContext, ToolResult
from src.tools.command import RunCommandTool
from src.tools.container_files import ContainerFileTool
from src.tools.edit import EditFileTool
from src.tools.error_codes import POLICY_CODES, classify_rpc_failure, with_code
from src.tools.files import ListDirTool, ReadFileTool
from src.tools.patch import SearchReplaceTool
from src.tools.registry import ToolRegistry
from src.tools.search import SearchCodeTool
from tests.fixtures.mock_llm import MockLLMClient

DOCKER = pytest.mark.skipif(os.environ.get("HARNESS_DOCKER_TESTS") != "1",
                            reason="opt in: HARNESS_DOCKER_TESTS=1; requires real Linux Docker")


# --------------------------------------------------------------------------- 1. unit

TB = 'Traceback (most recent call last):\n  File "<string>", line 5, in <module>\n'


@pytest.mark.parametrize("stderr,code,message", [
    (TB + "ValueError: path denied\n", "path_denied", "path denied"),
    (TB + "FileNotFoundError: [Errno 2] No such file or directory: '/workspace/x'\n", "not_found",
     "[Errno 2] No such file or directory: '/workspace/x'"),
    (TB + "IsADirectoryError: [Errno 21] Is a directory: '/workspace/d'\n", "is_a_directory",
     "[Errno 21] Is a directory: '/workspace/d'"),
    (TB + "NotADirectoryError: [Errno 20] Not a directory: '/workspace/a'\n", "not_a_directory",
     "[Errno 20] Not a directory: '/workspace/a'"),
    (TB + "UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff in position 0: invalid start byte\n",
     "decode_error", "'utf-8' codec can't decode byte 0xff in position 0: invalid start byte"),
    (TB + "PermissionError: [Errno 13] Permission denied: '/workspace/x'\n", "permission_denied",
     "[Errno 13] Permission denied: '/workspace/x'"),
    (TB + "ValueError: search string not found\n", "search_not_found", "search string not found"),
    (TB + "ValueError: search must be unique\n", "search_not_unique", "search must be unique"),
    (TB + "ValueError: file size limit\n", "file_too_large", "file size limit"),
    (TB + "ValueError: directory entry limit\n", "dir_entry_limit", "directory entry limit"),
    ("path denied\n", "path_denied", "path denied"),
    ("path denied", "path_denied", "path denied"),
])
def test_classify_rpc_failure_maps_known_lines(stderr, code, message):
    assert classify_rpc_failure(stderr) == (code, message)


@pytest.mark.parametrize("stderr", [
    "",
    None,
    TB + "AttributeError: 'NoneType' object has no attribute 'x'\n",
    TB + "ValueError: something else entirely\n",
    "some free text without any exception line\n",
])
def test_classify_rpc_failure_unrecognized_is_none(stderr):
    assert classify_rpc_failure(stderr) is None


def test_with_code_prefix_idempotent_and_selective():
    once = with_code("path_denied", "Path denied by sandbox: x")
    assert once == "code=path_denied; Path denied by sandbox: x"
    assert with_code("path_denied", once) == once
    assert with_code("nonzero_exit", "boom") == "boom"
    assert with_code(None, "boom") == "boom"
    assert with_code("path_denied", None) is None
    assert with_code("policy_block", "blocked") == "code=policy_block; blocked"


def test_toolresult_applies_prefix_once():
    r = ToolResult("c", "read_file", False, "", error="x", error_kind="not_found")
    assert r.error == "code=not_found; x"
    r2 = ToolResult("c", "t", False, "", error="x", error_kind="nonzero_exit")
    assert r2.error == "x"
    assert POLICY_CODES == {"policy_block", "path_denied"}


# --------------------------------------------------------------------------- 2. consistency

# id -> (tool name, args, seed files, file_size_limit_bytes, expected kind)
CASES = {
    "read_path_denied": ("read_file", {"path": "../etc/passwd"}, {}, None, "path_denied"),
    "read_not_found": ("read_file", {"path": "nope.txt"}, {}, None, "not_found"),
    "read_is_dir": ("read_file", {"path": "d"}, {"d/x.txt": b"x"}, None, "is_a_directory"),
    "edit_not_found": ("edit_file", {"path": "a.txt", "old_string": "zzz", "new_string": "q"},
                       {"a.txt": b"hello"}, None, "search_not_found"),
    "replace_not_unique": ("search_replace", {"path": "dup.txt", "search": "dup", "replace": "q"},
                           {"dup.txt": b"dup dup"}, None, "search_not_unique"),
    "replace_not_found": ("search_replace", {"path": "a.txt", "search": "zzz", "replace": "q"},
                          {"a.txt": b"hello"}, None, "search_not_found"),
    "list_on_file": ("list_dir", {"path": "a.txt"}, {"a.txt": b"hello"}, None, "not_a_directory"),
    "read_bad_utf8": ("read_file", {"path": "bad.bin"}, {"bad.bin": b"\xff\xfe\x00bad"}, None, "decode_error"),
    "read_too_large": ("read_file", {"path": "big.txt"}, {"big.txt": b"x" * 100}, 10, "file_too_large"),
    "search_path_denied": ("search_code", {"pattern": "x", "path": "../"}, {}, None, "path_denied"),
}

# Real stderr captured from DockerExecutionBackend (docker 29.8.2) running FILE_CODE / SEARCH_CODE.
REAL_STDERR = {
    "read_path_denied": TB + "ValueError: path denied\n",
    "read_not_found": 'Traceback (most recent call last):\n  File "<string>", line 19, in <module>\n'
        '  File "/usr/local/lib/python3.12/pathlib.py", line 1013, in open\n'
        '    return io.open(self, mode, buffering, encoding, errors, newline)\n'
        '           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\n'
        "FileNotFoundError: [Errno 2] No such file or directory: '/workspace/nope.txt'\n",
    "read_is_dir": 'Traceback (most recent call last):\n  File "<string>", line 19, in <module>\n'
        '  File "/usr/local/lib/python3.12/pathlib.py", line 1013, in open\n'
        '    return io.open(self, mode, buffering, encoding, errors, newline)\n'
        '           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\n'
        "IsADirectoryError: [Errno 21] Is a directory: '/workspace/d'\n",
    "edit_not_found": 'Traceback (most recent call last):\n  File "<string>", line 57, in <module>\n'
        'ValueError: search string not found\n',
    "replace_not_unique": 'Traceback (most recent call last):\n  File "<string>", line 58, in <module>\n'
        'ValueError: search must be unique\n',
    "replace_not_found": 'Traceback (most recent call last):\n  File "<string>", line 57, in <module>\n'
        'ValueError: search string not found\n',
    "list_on_file": 'Traceback (most recent call last):\n  File "<string>", line 11, in <module>\n'
        '  File "/usr/local/lib/python3.12/pathlib.py", line 1056, in iterdir\n'
        '    for name in os.listdir(self):\n'
        '                ^^^^^^^^^^^^^^^^\n'
        "NotADirectoryError: [Errno 20] Not a directory: '/workspace/a.txt'\n",
    "read_bad_utf8": 'Traceback (most recent call last):\n  File "<string>", line 21, in <module>\n'
        "UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff in position 0: invalid start byte\n",
    "read_too_large": 'Traceback (most recent call last):\n  File "<string>", line 20, in <module>\n'
        'ValueError: file size limit\n',
    "search_path_denied": "path denied\n",
}


def build_tool(name, backend=None):
    if name == "search_code":
        return SearchCodeTool(backend)
    tool = {"read_file": ReadFileTool, "edit_file": EditFileTool, "search_replace": SearchReplaceTool,
            "list_dir": ListDirTool}[name]()
    return ContainerFileTool(tool, backend) if backend is not None else tool


async def run_host(case_id, tmp_path):
    name, args, files, limit, _ = CASES[case_id]
    tmp_path.mkdir(parents=True, exist_ok=True)
    for rel, data in files.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    ctx = ToolContext(workspace_root=tmp_path, sandbox=Sandbox(workspace_root=tmp_path),
                      file_size_limit_bytes=limit, call_id="host")
    return await build_tool(name).execute(dict(args), ctx)


class RecordedBackend:
    """Returns the stderr recorded from a real container failure."""

    def __init__(self, stderr):
        self.stderr = stderr
        self.requests = []

    async def execute(self, request):
        self.requests.append(request)
        return ExecutionResult(status=ExecutionStatus.FAILED, exit_code=1, error_kind="nonzero_exit",
                               error_message="process exited with code 1",
                               stderr=StreamCapture(text_preview=self.stderr))


@pytest.mark.parametrize("case_id", list(CASES))
async def test_host_kind_matches_expected(case_id, tmp_path):
    result = await run_host(case_id, tmp_path)
    expected = CASES[case_id][4]
    assert not result.success
    assert result.error_kind == expected
    assert result.error.startswith(f"code={expected}; ")


@pytest.mark.parametrize("case_id", list(CASES))
async def test_recorded_container_kind_matches_host(case_id, tmp_path):
    host = await run_host(case_id, tmp_path)
    name, args, _, limit, expected = CASES[case_id]
    backend = RecordedBackend(REAL_STDERR[case_id])
    ctx = ToolContext(workspace_root=tmp_path, file_size_limit_bytes=limit, call_id="ctr")
    container = await build_tool(name, backend).execute(dict(args), ctx)
    assert container.error_kind == host.error_kind == expected
    assert container.error.startswith(f"code={expected}; ")
    assert backend.requests, "container backend was not invoked"


async def test_unmapped_container_failure_stays_nonzero_exit(tmp_path):
    backend = RecordedBackend(TB + "AttributeError: boom\n")
    ctx = ToolContext(workspace_root=tmp_path, call_id="ctr")
    result = await build_tool("read_file", backend).execute({"path": "x"}, ctx)
    assert result.error_kind == "nonzero_exit"
    assert not result.error.startswith("code=")


@DOCKER
@pytest.mark.parametrize("case_id", list(CASES))
async def test_real_docker_kind_matches_host(case_id, tmp_path):
    from src.execution.docker import DockerExecutionBackend
    host = await run_host(case_id, tmp_path / "host")
    name, args, files, limit, expected = CASES[case_id]
    b = DockerExecutionBackend(context=os.environ.get("HARNESS_DOCKER_CONTEXT", "desktop-linux"))
    ctx = ToolContext(workspace_root=tmp_path, file_size_limit_bytes=limit, call_id="ctr")
    try:
        await b.start(dict(files))
        container = await build_tool(name, b).execute(dict(args), ctx)
    finally:
        await b.close()
    assert container.error_kind == host.error_kind == expected, (container.error, container.output)
    assert container.error.startswith(f"code={expected}; ")


# --------------------------------------------------------------------------- 3/4. loop accounting

def _call(call_id, name, args):
    return ToolCall(id=call_id, name=name, arguments=args)


def _script(name, args):
    return [LLMResponse(text=None, tool_calls=[_call("tc1", name, args)], usage={"total_tokens": 10}),
            LLMResponse(text="done", tool_calls=[], finish_reason="stop", usage={"total_tokens": 10})]


async def run_loop(tmp_path, tools, name, args):
    llm = MockLLMClient(_script(name, args))
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
    agent = AgentLoop(llm=llm, tools=registry, sandbox=Sandbox(workspace_root=tmp_path),
                      budget=Budget(max_steps=5, total_timeout_seconds=30, step_timeout_seconds=10),
                      enabled_tools=[t.name for t in tools])
    result = await agent.run("go", task_id="g1")
    return result, llm


def tool_message(llm):
    msgs = [m for m in llm.calls[1]["messages"] if m.get("role") == "tool"]
    assert len(msgs) == 1
    return msgs[0]["content"]


async def test_loop_path_denied_counts_one_policy_block(tmp_path):
    result, llm = await run_loop(tmp_path, [ReadFileTool()], "read_file", {"path": "../etc/passwd"})
    assert result.policy_blocks == 1
    assert result.tool_failures == 1
    assert "Error: code=path_denied; Path denied by sandbox" in tool_message(llm)


async def test_loop_command_policy_block_counts_once(tmp_path):
    tool = RunCommandTool(command_policy=CommandPolicy(allow_all=False, allowed_prefixes=["python"]))
    result, llm = await run_loop(tmp_path, [tool], "run_command", {"argv": ["curl", "https://example.com"]})
    assert result.policy_blocks == 1
    assert result.tool_failures == 1
    assert "code=policy_block; Command blocked by policy" in tool_message(llm)


async def test_loop_not_found_is_not_a_policy_block(tmp_path):
    result, llm = await run_loop(tmp_path, [ReadFileTool()], "read_file", {"path": "missing.txt"})
    assert result.policy_blocks == 0
    assert result.tool_failures == 1
    assert "code=not_found; " in tool_message(llm)


async def test_loop_container_path_denied_counts_and_is_visible(tmp_path):
    """Docker path denials were counted 0 before G1; the model-visible message carries the code."""
    backend = RecordedBackend(REAL_STDERR["read_path_denied"])
    result, llm = await run_loop(tmp_path, [build_tool("read_file", backend)], "read_file",
                                 {"path": "../etc/passwd"})
    assert backend.requests
    assert result.policy_blocks == 1
    assert result.tool_failures == 1
    assert "code=path_denied" in tool_message(llm)


async def test_loop_container_unmapped_failure_not_policy(tmp_path):
    backend = RecordedBackend(TB + "AttributeError: boom\n")
    result, _ = await run_loop(tmp_path, [build_tool("read_file", backend)], "read_file", {"path": "x"})
    assert result.policy_blocks == 0
    assert result.tool_failures == 1
