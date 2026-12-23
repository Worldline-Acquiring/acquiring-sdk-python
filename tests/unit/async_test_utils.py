"""
Helpers for the tests of the asynchronous API.
"""
import asyncio
import contextlib
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

from worldline.acquiring.sdk.aio.async_communicator import AsyncCommunicator
from worldline.acquiring.sdk.aio.authentication.async_authenticator import AsyncAuthenticator
from worldline.acquiring.sdk.aio.communication.async_connection import AsyncChunks, AsyncConnection
from worldline.acquiring.sdk.aio.communication.async_default_connection import AsyncDefaultConnection
from worldline.acquiring.sdk.communication.metadata_provider import MetadataProvider
from worldline.acquiring.sdk.communicator_configuration import CommunicatorConfiguration
from worldline.acquiring.sdk.json.default_marshaller import DefaultMarshaller
from worldline.acquiring.sdk.log.body_obfuscator import BodyObfuscator
from worldline.acquiring.sdk.log.communicator_logger import CommunicatorLogger
from worldline.acquiring.sdk.log.header_obfuscator import HeaderObfuscator

DEFAULT_TIMEOUT = 5  # long enough for a slow machine; tests that need a timeout to expire ask for a short one

PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")


class AsyncTestCase(unittest.IsolatedAsyncioTestCase):
    """
    The base class of the tests of the asynchronous API.
    The proxy variables of the environment are removed, as the tests only talk to servers on this machine.
    """

    def setUp(self) -> None:
        saved = {name: os.environ.pop(name) for name in list(os.environ) if name.upper() in PROXY_VARIABLES}
        self.addCleanup(os.environ.update, saved)


class RecordedRequest(object):
    """A request as the server received it"""

    def __init__(self, method: str, path: str, headers: Sequence[Tuple[str, str]], body: bytes):
        self.method = method
        self.path = path
        self.header_list = list(headers)
        self.headers: Dict[str, str] = {name.lower(): value for name, value in headers}
        self.body = body

    @property
    def text(self) -> str:
        return self.body.decode("utf-8")


class MockResponse(object):
    """
    The response a mock server sends.

    :param body: the body as bytes, or as a sequence of chunks that are written one by one
    :param chunk_wait: a function that is called after each chunk, with the index of the chunk, to slow down the response
    :param delay: the seconds to wait before anything is sent
    """

    def __init__(self, status: int = 200, headers: Sequence[Tuple[str, str]] = (("Content-Type", "application/json"),),
                 body: Union[bytes, str, Sequence[bytes]] = b"", delay: float = 0,
                 chunk_wait: Optional[Callable[[int], None]] = None):
        self.status = status
        self.headers = list(headers)
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.chunks: List[bytes] = [body] if isinstance(body, bytes) else list(body)
        self.delay = delay
        self.chunk_wait = chunk_wait


class QuickServer(ThreadingHTTPServer):
    """The default backlog of five connections is too small for tests that open many connections at once"""
    request_queue_size = 128
    daemon_threads = True


class MockServer(object):
    """A threaded HTTP server on this machine that records the requests and answers them with the given function."""

    def __init__(self, responder: Callable[[RecordedRequest], MockResponse]):
        self.responder = responder
        self.requests: List[RecordedRequest] = []
        self.connections = 0
        self.open_connections = 0
        self.max_open_connections = 0
        self.active_requests = 0
        self.max_active_requests = 0
        self.__lock = threading.Lock()
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def setup(self):
                super().setup()
                with server.lock:
                    server.connections += 1
                    server.open_connections += 1
                    server.max_open_connections = max(server.max_open_connections, server.open_connections)

            def finish(self):
                try:
                    super().finish()
                finally:
                    with server.lock:
                        server.open_connections -= 1

            def log_message(self, *args):
                pass

            def handle_one_request(self):
                try:
                    super().handle_one_request()
                except (ConnectionError, TimeoutError):
                    self.close_connection = True

            def __read_body(self) -> bytes:
                if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
                    body = b""
                    while True:
                        size = int(self.rfile.readline().strip().split(b";")[0], 16)
                        if size == 0:
                            while self.rfile.readline() not in (b"\r\n", b"\n", b""):
                                pass
                            return body
                        body += self.rfile.read(size)
                        self.rfile.readline()
                return self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))

            def __serve(self):
                body = self.__read_body()
                request = RecordedRequest(self.command, self.path, self.headers.items(), body)
                with server.lock:
                    server.requests.append(request)
                    server.active_requests += 1
                    server.max_active_requests = max(server.max_active_requests, server.active_requests)
                try:
                    response = server.responder(request)
                    if response.delay:
                        time.sleep(response.delay)
                    self.send_response(response.status)
                    for name, value in response.headers:
                        self.send_header(name, value)
                    if response.status >= 200 and response.status not in (204, 304):
                        self.send_header("Content-Length", str(sum(len(chunk) for chunk in response.chunks)))
                    self.end_headers()
                    for index, chunk in enumerate(response.chunks):
                        self.wfile.write(chunk)
                        self.wfile.flush()
                        if response.chunk_wait is not None:
                            response.chunk_wait(index)
                except (ConnectionError, TimeoutError):
                    self.close_connection = True
                finally:
                    with server.lock:
                        server.active_requests -= 1

            do_GET = do_POST = do_PUT = do_DELETE = __serve

        self.__server = QuickServer(("127.0.0.1", 0), Handler)
        self.__thread = threading.Thread(target=self.__server.serve_forever, args=(0.05,), daemon=True)

    @property
    def lock(self) -> threading.Lock:
        return self.__lock

    @property
    def port(self) -> int:
        return self.__server.server_address[1]

    @property
    def address(self) -> str:
        return "http://127.0.0.1:" + str(self.port)

    def start(self) -> 'MockServer':
        self.__thread.start()
        return self

    def stop(self) -> None:
        self.__server.shutdown()
        self.__server.server_close()
        self.__thread.join(5)


@contextlib.contextmanager
def serve(responder: Union[Callable[[RecordedRequest], MockResponse], MockResponse, None] = None):
    """
    Context manager that starts a mock server on this machine and yields it.
    The server answers each request with the given response, or with the result of the given function; by default with an empty 200 response.
    """
    if responder is None:
        responder = MockResponse()
    if isinstance(responder, MockResponse):
        response = responder
        responder = lambda request: response  # noqa: E731
    server = MockServer(responder).start()
    try:
        yield server
    finally:
        server.stop()


def json_response(body: str, status: int = 200, **kwargs) -> MockResponse:
    return MockResponse(status=status, headers=(("Content-Type", "application/json"),), body=body, **kwargs)


class MockAsyncAuthenticator(AsyncAuthenticator):
    async def get_authorization(self, http_method, resource_uri, request_headers) -> str:
        return "Test"


def create_async_communicator(address: str, connect_timeout: float = DEFAULT_TIMEOUT, socket_timeout: float = DEFAULT_TIMEOUT,
                              max_connections: int = CommunicatorConfiguration.DEFAULT_MAX_CONNECTIONS,
                              authenticator: Optional[AsyncAuthenticator] = None) -> AsyncCommunicator:
    connection = AsyncDefaultConnection(connect_timeout, socket_timeout, max_connections)
    if authenticator is None:
        authenticator = MockAsyncAuthenticator()
    return AsyncCommunicator(address, connection, authenticator, MetadataProvider("Worldline"), DefaultMarshaller.instance())


class FakeChunks(AsyncChunks):
    """The body of a fake response; it records whether it was closed"""

    def __init__(self, chunks: Sequence[bytes] = (b"{}",)):
        self.chunks = list(chunks)
        self.closed = 0

    async def __anext__(self) -> bytes:
        if not self.chunks:
            raise StopAsyncIteration
        return self.chunks.pop(0)

    async def aclose(self) -> None:
        self.closed += 1


class HangingChunks(FakeChunks):
    """A body that never arrives"""

    def __init__(self):
        super().__init__()
        self.started = asyncio.Event()

    async def __anext__(self) -> bytes:
        self.started.set()
        await asyncio.Event().wait()
        raise AssertionError("not reachable")


class FakeConnection(AsyncConnection):
    """A connection that records the calls and returns the prepared response"""

    def __init__(self, status: int = 200, headers: Optional[dict] = None, chunks: Optional[FakeChunks] = None):
        self.status = status
        self.headers = {"Content-Type": "application/json"} if headers is None else headers
        self.chunks = chunks if chunks is not None else FakeChunks()
        self.calls: List[Tuple] = []
        self.closed = 0
        self.logger = None
        self.body_obfuscator = None
        self.header_obfuscator = None

    async def __respond(self, *call):
        self.calls.append(call)
        return self.status, self.headers, self.chunks

    async def get(self, url, request_headers):
        return await self.__respond("GET", url, list(request_headers), None)

    async def delete(self, url, request_headers):
        return await self.__respond("DELETE", url, list(request_headers), None)

    async def post(self, url, request_headers, body):
        return await self.__respond("POST", url, list(request_headers), body)

    async def put(self, url, request_headers, body):
        return await self.__respond("PUT", url, list(request_headers), body)

    async def aclose(self) -> None:
        self.closed += 1

    def enable_logging(self, communicator_logger: CommunicatorLogger) -> None:
        self.logger = communicator_logger

    def disable_logging(self) -> None:
        self.logger = None

    def set_body_obfuscator(self, body_obfuscator: BodyObfuscator) -> None:
        self.body_obfuscator = body_obfuscator

    def set_header_obfuscator(self, header_obfuscator: HeaderObfuscator) -> None:
        self.header_obfuscator = header_obfuscator


class RecordingLogger(CommunicatorLogger):
    """The same as the logger of the tests of the synchronous API: the entries are tuples of a message and an optional error"""

    def __init__(self):
        CommunicatorLogger.__init__(self)
        self.entries = []

    def log_request(self, request_log_message):
        self.entries.append((request_log_message, None))

    def log_response(self, response_log_message):
        self.entries.append((response_log_message, None))

    def log(self, message, thrown=None):
        self.entries.append((message, thrown))


async def read_all(chunks) -> bytes:
    """Reads all chunks of an AsyncChunks"""
    body = b""
    async for chunk in chunks:
        body += chunk
    return body


async def wait_until(condition: Callable[[], bool], timeout: float = 5.0) -> bool:
    """Waits until the condition holds, without blocking the event loop"""
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            return False
        await asyncio.sleep(0.01)
    return True
