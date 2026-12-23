import asyncio
import io
import math
import ssl
import threading
import uuid
import weakref
from datetime import datetime
from typing import Any, AsyncIterator, Callable, Dict, Iterator, Mapping, Optional, Sequence, Set, Tuple
from urllib.parse import urlparse

import httpx

from .async_connection import AsyncChunks, AsyncConnection, AsyncResponse

from worldline.acquiring.sdk.communication.communication_exception import CommunicationException
from worldline.acquiring.sdk.communication.connection import RequestBody, URI
from worldline.acquiring.sdk.communication.multipart_form_data_object import MultipartFormDataObject
from worldline.acquiring.sdk.communication.request_header import RequestHeader
from worldline.acquiring.sdk.communication.response_header import get_header_value
from worldline.acquiring.sdk.communicator_configuration import CommunicatorConfiguration
from worldline.acquiring.sdk.proxy_configuration import ProxyConfiguration
from worldline.acquiring.sdk.log.body_obfuscator import BodyObfuscator
from worldline.acquiring.sdk.log.communicator_logger import CommunicatorLogger
from worldline.acquiring.sdk.log.header_obfuscator import HeaderObfuscator
from worldline.acquiring.sdk.log.request_log_message import RequestLogMessage
from worldline.acquiring.sdk.log.response_log_message import ResponseLogMessage

CHARSET = "UTF-8"

# The size of the chunks of a response body
CHUNK_SIZE = 8192

# The size of the chunks of a file that is uploaded
UPLOAD_CHUNK_SIZE = 65536

# The number of seconds an idle connection is kept in the pool; None keeps idle connections until the server closes them
DEFAULT_KEEPALIVE_EXPIRY = 5.0

# The number of seconds a request waits for a free connection of the pool; None waits without limit
DEFAULT_POOL_TIMEOUT = 180.0

CONNECTION_CLOSED_MESSAGE = "The connection has been closed"


class ResponseHeaders(Mapping[str, str]):
    """
    The headers of a response: case-insensitive, and with the names as the server sent them.
    The values of a header that occurs more than once are joined with a comma.
    """

    def __init__(self, raw_headers: Sequence[Tuple[bytes, bytes]]):
        self.__headers: Dict[str, Tuple[str, str]] = {}
        for raw_name, raw_value in raw_headers:
            name = raw_name.decode("latin-1")
            value = raw_value.decode("latin-1")
            existing = self.__headers.get(name.lower())
            if existing is None:
                self.__headers[name.lower()] = (name, value)
            else:
                self.__headers[name.lower()] = (existing[0], existing[1] + ", " + value)

    def __getitem__(self, name: str) -> str:
        return self.__headers[name.lower()][1]

    def __iter__(self) -> Iterator[str]:
        return (name for name, _ in self.__headers.values())

    def __len__(self) -> int:
        return len(self.__headers)

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and name.lower() in self.__headers

    def __repr__(self) -> str:
        return "ResponseHeaders(" + repr(dict(self.items())) + ")"


class _StreamChunks(AsyncChunks):
    """The chunks of a response whose body is read from the connection while it is consumed"""

    def __init__(self, response: httpx.Response, on_error: Callable[[Exception], None]):
        self.__response = response
        self.__iterator = response.aiter_bytes(CHUNK_SIZE)
        self.__on_error = on_error
        self.__closed = False

    async def __anext__(self) -> bytes:
        if self.__closed:
            raise StopAsyncIteration
        try:
            return await self.__iterator.__anext__()
        except StopAsyncIteration:
            await self.aclose()
            raise
        except httpx.RequestError as exception:
            await self.aclose()
            self.__on_error(exception)
            raise CommunicationException(exception) from exception
        except BaseException:
            # also when the task is cancelled: the connection must not stay in use
            await self.aclose()
            raise

    async def aclose(self) -> None:
        if self.__closed:
            return
        self.__closed = True
        try:
            await self.__iterator.aclose()
        finally:
            await self.__response.aclose()


class _BufferedChunks(AsyncChunks):
    """The chunks of a response whose body has been read completely"""

    def __init__(self, content: bytes):
        self.__chunks = [content[i:i + CHUNK_SIZE] for i in range(0, len(content), CHUNK_SIZE)]
        self.__index = 0

    async def __anext__(self) -> bytes:
        if self.__index >= len(self.__chunks):
            raise StopAsyncIteration
        chunk = self.__chunks[self.__index]
        self.__index += 1
        return chunk

    async def aclose(self) -> None:
        self.__index = len(self.__chunks)


class _MultipartBody:
    """
    The body of a multipart request. Its parts are produced while the body is sent, so a file is read in chunks
    and is never held in memory as a whole. A file on disk is read in a thread, so the event loop is not blocked.
    """

    def __init__(self, multipart: MultipartFormDataObject):
        for uploadable_file in multipart.files.values():
            content = uploadable_file.content
            if not isinstance(content, (str, bytes, bytearray)) and not hasattr(content, 'read'):
                raise TypeError("Unsupported content for an uploadable file: " + type(content).__name__)
        self.__multipart = multipart

    @staticmethod
    def __quote(value: str) -> str:
        return value.replace('"', '%22').replace('\r', '%0D').replace('\n', '%0A')

    def __value_head(self, name: str) -> bytes:
        return ('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n'
                % (self.__multipart.boundary, self.__quote(name))).encode(CHARSET)

    def __file_head(self, name: str, uploadable_file: Any) -> bytes:
        return ('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: %s\r\n\r\n'
                % (self.__multipart.boundary, self.__quote(name), self.__quote(uploadable_file.file_name),
                   uploadable_file.content_type)).encode(CHARSET)

    def __closing(self) -> bytes:
        return ("--%s--\r\n" % self.__multipart.boundary).encode(CHARSET)

    @staticmethod
    def __length_of(uploadable_file: Any) -> Optional[int]:
        if uploadable_file.content_length >= 0:
            return uploadable_file.content_length
        content = uploadable_file.content
        if isinstance(content, (bytes, bytearray)):
            return len(content)
        if isinstance(content, str):
            return len(content.encode(CHARSET))
        if isinstance(content, io.BytesIO):
            return content.getbuffer().nbytes - content.tell()
        return None

    @property
    def content_length(self) -> Optional[int]:
        """:return: The length of the whole body, or None if the length of a file is not known"""
        total = len(self.__closing())
        for name, value in self.__multipart.values.items():
            total += len(self.__value_head(name)) + len(value.encode(CHARSET)) + 2
        for name, uploadable_file in self.__multipart.files.items():
            length = self.__length_of(uploadable_file)
            if length is None:
                return None
            total += len(self.__file_head(name, uploadable_file)) + length + 2
        return total

    @staticmethod
    async def __read_content(content: Any) -> AsyncIterator[bytes]:
        """Reads the content of an uploadable file in chunks: a string, a bytes object, an io.BytesIO or any other file object"""
        if isinstance(content, str):
            content = content.encode(CHARSET)
        if isinstance(content, (bytes, bytearray)):
            for start in range(0, len(content), UPLOAD_CHUNK_SIZE):
                yield bytes(content[start:start + UPLOAD_CHUNK_SIZE])
        elif hasattr(content, 'read'):
            in_memory = hasattr(content, 'getvalue')
            while True:
                if in_memory:
                    data = content.read(UPLOAD_CHUNK_SIZE)  # in memory, no need to leave the event loop
                else:
                    # a file on disk: do not block the event loop while it is read
                    data = await asyncio.to_thread(content.read, UPLOAD_CHUNK_SIZE)
                if not data:
                    break
                yield data.encode(CHARSET) if isinstance(data, str) else bytes(data)
        else:
            raise TypeError("Unsupported content for an uploadable file: " + type(content).__name__)

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for name, value in self.__multipart.values.items():
            yield self.__value_head(name)
            yield value.encode(CHARSET)
            yield b"\r\n"
        for name, uploadable_file in self.__multipart.files.items():
            yield self.__file_head(name, uploadable_file)
            async for chunk in self.__read_content(uploadable_file.content):
                yield chunk
            yield b"\r\n"
        yield self.__closing()


class AsyncDefaultConnection(AsyncConnection):
    """
    Provides an asynchronous HTTP request interface, based on httpx.
    Instances can be shared by any number of concurrent tasks.

    :param connect_timeout: timeout in seconds before a pending connection is dropped
    :param socket_timeout: timeout in seconds before dropping an established connection.
     This is the time the server is allowed for a response
    :param max_connections: the maximum number of connections in the connection pool.
     Requests wait for a free connection when all connections are in use,
     so only start as many requests at the same time as you want to keep open,
     and always consume or close the body of a response, or its connection stays in use.
    :param proxy_configuration: ProxyConfiguration object that contains data about proxy settings if present.
     It should be writeable as string and have a scheme attribute.
    :param ssl_context: the SSL context for HTTPS connections; the default of httpx when None
    :param keepalive_expiry: the number of seconds an idle connection is kept in the pool.
     None keeps idle connections until the server closes them.
    :param pool_timeout: the number of seconds a request waits for a free connection of the pool
     before it fails with a CommunicationException. None waits without limit.

    Use the methods get, delete, post and put to perform the corresponding HTTP request.

    URI, headers and body should be given on a per-request basis.

    Use aclose, or async with, to release the connections. A connection can be used with
    more than one event loop, for example by successive calls of asyncio.run. Each loop has its
    own connection pool.

    Closing is final: aclose cancels the requests that are still waiting for their response, in
    all event loops, and releases the pool of the running loop. Every later request raises a RuntimeError.
    """

    def __init__(self, connect_timeout: float, socket_timeout: float,
                 max_connections: int = CommunicatorConfiguration.DEFAULT_MAX_CONNECTIONS,
                 proxy_configuration: Optional[ProxyConfiguration] = None,
                 *, ssl_context: Optional[ssl.SSLContext] = None,
                 keepalive_expiry: Optional[float] = DEFAULT_KEEPALIVE_EXPIRY,
                 pool_timeout: Optional[float] = DEFAULT_POOL_TIMEOUT):
        self.logger: Optional[CommunicatorLogger] = None
        # timeouts are in seconds
        self.__connect_timeout = connect_timeout if connect_timeout >= 0 else None
        self.__socket_timeout = socket_timeout if socket_timeout >= 0 else None
        self.__max_connections = max_connections
        self.__proxy = str(proxy_configuration) if proxy_configuration else None
        self.__ssl_context = ssl_context
        self.__keepalive_expiry = keepalive_expiry
        self.__pool_timeout = pool_timeout if pool_timeout is None or pool_timeout >= 0 else None
        self.__closed = False
        # guards the attributes below, which are used by tasks of different event loops
        self.__lock = threading.Lock()
        # one future for each request that waits for its response, per event loop: closing the connection completes them
        self.__sending: 'weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Set[asyncio.Future]]' = weakref.WeakKeyDictionary()
        # the tasks that release the responses of abandoned requests: the event loop only keeps a weak reference to a task
        self.__releasing: 'Set[asyncio.Task]' = set()
        # httpx clients are bound to the event loop they were first used in
        self.__clients: 'weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient]' = weakref.WeakKeyDictionary()

        self.__body_obfuscator = BodyObfuscator.default_body_obfuscator()
        self.__header_obfuscator = HeaderObfuscator.default_header_obfuscator()

    @property
    def connect_timeout(self) -> Optional[float]:
        """Connection timeout in seconds"""
        return self.__connect_timeout

    @property
    def socket_timeout(self) -> Optional[float]:
        """Socket timeout in seconds"""
        return self.__socket_timeout

    @property
    def max_connections(self) -> int:
        """The maximum number of connections in the connection pool"""
        return self.__max_connections

    @property
    def ssl_context(self) -> Optional[ssl.SSLContext]:
        """The SSL context for HTTPS connections; None if the default of httpx is used"""
        return self.__ssl_context

    @property
    def pool_timeout(self) -> Optional[float]:
        """The number of seconds a request waits for a free connection of the pool; None if it waits without limit"""
        return self.__pool_timeout

    def __client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        client = self.__clients.get(loop)
        if client is None or client.is_closed:
            client = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=self.__connect_timeout,
                                      read=self.__socket_timeout,
                                      write=self.__socket_timeout,
                                      pool=self.__pool_timeout),
                limits=httpx.Limits(max_connections=self.__max_connections,
                                    max_keepalive_connections=self.__max_connections,
                                    keepalive_expiry=self.__keepalive_expiry),
                proxy=self.__proxy,
                verify=self.__ssl_context if self.__ssl_context is not None else True,
                follow_redirects=False,
                trust_env=True,
                http2=False)
            self.__clients[loop] = client
        return client

    async def get(self, url: URI, request_headers: Sequence[RequestHeader]) -> AsyncResponse:
        """Perform a request to the server given by url

        :param url: the url to the server, given as a parsed url
        :param request_headers: a sequence containing RequestHeader objects representing the request headers
        """
        return await self._request('GET', url, request_headers)

    async def delete(self, url: URI, request_headers: Sequence[RequestHeader]) -> AsyncResponse:
        """Perform a request to the server given by url

        :param url: the url to the server, given as a parsed url
        :param request_headers: a sequence containing RequestHeader objects representing the request headers
        """
        return await self._request('DELETE', url, request_headers)

    async def post(self, url: URI, request_headers: Sequence[RequestHeader], body: RequestBody) -> AsyncResponse:
        """Perform a request to the server given by url

        :param url: the url to the server, given as a parsed url
        :param request_headers: a sequence containing RequestHeader objects representing the request headers
        :param body: the request body
        """
        return await self._request('POST', url, request_headers, body)

    async def put(self, url: URI, request_headers: Sequence[RequestHeader], body: RequestBody) -> AsyncResponse:
        """Perform a request to the server given by url

        :param url: the url to the server, given as a parsed url
        :param request_headers: a sequence containing RequestHeader objects representing the request headers
        :param body: the request body
        """
        return await self._request('PUT', url, request_headers, body)

    @staticmethod
    def __build_request(client: httpx.AsyncClient, method: str, url: str,
                        headers: Dict[str, str], body: RequestBody) -> httpx.Request:
        if isinstance(body, MultipartFormDataObject):
            headers = dict(headers)
            names = {name.lower() for name in headers}
            if "content-type" not in names:
                headers["Content-Type"] = body.content_type
            multipart_body = _MultipartBody(body)
            content_length = multipart_body.content_length
            if content_length is not None and "content-length" not in names:
                headers["Content-Length"] = str(content_length)
            # the body is written while it is sent; without a length, httpx sends it in chunks
            return client.build_request(method, url, headers=headers, content=multipart_body)
        return client.build_request(method, url, headers=headers, content=body)

    async def __send(self, client: httpx.AsyncClient, request: httpx.Request) -> httpx.Response:
        """
        Sends the request, and returns its response when the status and the headers are received.
        The request runs as a task of its own, and the caller waits for that task or for the closing of the connection, whichever comes first.
        So a call that waits when the connection is closed fails with a RuntimeError, and the request is cancelled.
        A cancellation of the caller is never caught: it propagates, and the request is cancelled as well.
        """
        loop = asyncio.get_running_loop()
        closing = loop.create_future()
        with self.__lock:
            if self.__closed:
                raise RuntimeError(CONNECTION_CLOSED_MESSAGE)
            self.__sending.setdefault(loop, set()).add(closing)
        sending = asyncio.ensure_future(client.send(request, stream=True))
        returned = False
        try:
            await asyncio.wait((sending, closing), return_when=asyncio.FIRST_COMPLETED)
            if not sending.done():
                raise RuntimeError(CONNECTION_CLOSED_MESSAGE)
            response = sending.result()
            returned = True
            return response
        finally:
            with self.__lock:
                self.__sending[loop].discard(closing)
            if not returned:
                # the request is over for the caller: stop it, or release the response that it got in the meantime
                sending.cancel()
                sending.add_done_callback(self.__discard_response)

    def __discard_response(self, sending: 'asyncio.Future[httpx.Response]') -> None:
        if sending.cancelled() or sending.exception() is not None:
            return
        releasing = asyncio.ensure_future(sending.result().aclose())
        with self.__lock:
            self.__releasing.add(releasing)
        releasing.add_done_callback(self.__released)

    def __released(self, releasing: 'asyncio.Task') -> None:
        with self.__lock:
            self.__releasing.discard(releasing)
        if not releasing.cancelled():
            releasing.exception()  # nobody waits for this task, and a failure to close an abandoned response is of no use to anyone

    @staticmethod
    def __complete(future: 'asyncio.Future[None]') -> None:
        if not future.done():
            future.set_result(None)

    async def _request(self, method: str, url: URI, headers: Sequence[RequestHeader],
                       body: RequestBody = None) -> AsyncResponse:
        """
        Perform a request to the server given by url

        :param url: the url to the server, given as a parsed url
        :param headers: a sequence containing RequestHeader objects representing the request headers
        :param body: the request body
        """
        if not isinstance(url, str):
            url = url.geturl()

        # convert the sequence of RequestHeader objects to a dictionary of key:value pairs if necessary
        request_headers: Dict[str, str] = {}
        if headers:
            if isinstance(headers, dict):
                request_headers = {name: value for name, value in headers.items() if value is not None}
            else:
                request_headers = {param.name: param.value for param in headers if param.value is not None}

        if self.__closed:
            raise RuntimeError(CONNECTION_CLOSED_MESSAGE)
        client = self.__client()
        request = self.__build_request(client, method, url, request_headers, body)
        request_id = str(uuid.uuid4())
        start_time = datetime.now()
        self._log_request(request_id, request, body)
        try:
            response = await self.__send(client, request)
            try:
                chunks = await self.__to_chunks(request_id, start_time, response)
            except BaseException:
                await response.aclose()
                raise
        except httpx.RequestError as exception:
            self._log_error(request_id, exception, start_time)
            raise CommunicationException(exception) from exception
        except Exception as exception:
            self._log_error(request_id, exception, start_time)
            raise
        return response.status_code, ResponseHeaders(response.headers.raw), chunks

    async def __to_chunks(self, request_id: str, start_time: datetime, response: httpx.Response) -> AsyncChunks:
        """
        Logs the response if logging is enabled, and returns its body.
        A body that is logged is read completely first (as the synchronous connection does), any other body is streamed.
        """
        def on_error(exception: Exception) -> None:
            self._log_error(request_id, exception, start_time)

        if self.logger is None:
            return _StreamChunks(response, on_error)

        headers = ResponseHeaders(response.headers.raw)
        content = None
        if not self.__is_binary(headers):
            content = await response.aread()
        self._log_response(request_id, start_time, response.status_code, headers, content)
        if content is None:
            return _StreamChunks(response, on_error)
        return _BufferedChunks(content)

    def _log_request(self, request_id: str, request: httpx.Request, body: RequestBody) -> None:
        """Log the request if logging is enabled at the moment of logging"""
        logger = self.logger
        if logger is None:
            return
        try:
            local_path = request.url.raw_path.decode("ascii")
            message = RequestLogMessage(request_id=request_id,
                                        method=request.method,
                                        uri=local_path,
                                        body_obfuscator=self.__body_obfuscator,
                                        header_obfuscator=self.__header_obfuscator)
            headers = ResponseHeaders(request.headers.raw)
            for name in headers:
                if name.lower() == "host":
                    # httpx puts the host in the headers of the request; the synchronous connection does not log it
                    continue
                message.add_header(name, headers[name])
            if body:
                content = headers['Content-Type']
                if content != "application/json":
                    message.set_body(body, content, CHARSET)
                else:
                    message.set_body(body, content)
            logger.log_request(message)
        except Exception as exception:
            logger.log("An error occurred trying to log request '{}'".format(request_id), exception)

    def _log_response(self, request_id: str, start_time: datetime, status_code: int,
                      headers: Mapping[str, str], content: Optional[bytes]) -> None:
        """Log the response if logging is enabled at the moment of logging"""
        logger = self.logger
        if logger is None:
            return
        duration = math.ceil((datetime.now() - start_time).total_seconds() * 1000)
        try:
            message = ResponseLogMessage(request_id=request_id,
                                         status_code=status_code,
                                         duration=duration,
                                         body_obfuscator=self.__body_obfuscator,
                                         header_obfuscator=self.__header_obfuscator)
            for name in headers:
                message.add_header(name, headers[name])
            if content is None:
                body = "<binary content>"
            else:
                # The response is always encoded UTF8
                # When this is not specified anywhere, the response body will be encoded in the wrong way
                body = content.decode(CHARSET, errors="replace")
            if body:
                message.set_body(body, headers['Content-Type'])
            logger.log_response(message)
        except Exception as exception:
            logger.log("An error occurred trying to log response '{}'".format(request_id), exception)

    def _log_error(self, request_id: str, error: Exception, start_time: datetime) -> None:
        """Log communication errors when logging is enabled"""
        logger = self.logger
        if logger:
            duration = math.ceil((datetime.now() - start_time).total_seconds() * 1000)
            logger.log("Error occurred for outgoing request (requestId='{}', {} s)".format(request_id, duration), error)

    @staticmethod
    def __is_binary(headers: Mapping[str, str]) -> bool:
        content_type = get_header_value(headers, "Content-Type")
        if content_type is None:
            return False
        content_type = content_type.lower()
        return not (content_type.startswith("text/") or "json" in content_type or "xml" in content_type)

    def set_body_obfuscator(self, body_obfuscator: BodyObfuscator) -> None:
        self.__body_obfuscator = body_obfuscator

    def set_header_obfuscator(self, header_obfuscator: HeaderObfuscator) -> None:
        self.__header_obfuscator = header_obfuscator

    def enable_logging(self, communicator_logger: CommunicatorLogger) -> None:
        self.logger = communicator_logger

    def disable_logging(self) -> None:
        self.logger = None

    async def aclose(self) -> None:
        """
        Closes the connection for good: the requests that are waiting for their response are cancelled, the connection pool
        of the running event loop is released, and every later request raises a RuntimeError.
        """
        loop = asyncio.get_running_loop()
        with self.__lock:
            self.__closed = True
            waiting = [(future_loop, list(futures)) for future_loop, futures in self.__sending.items()]
        for future_loop, futures in waiting:
            for future in futures:
                if future_loop is loop:
                    AsyncDefaultConnection.__complete(future)
                else:
                    future_loop.call_soon_threadsafe(AsyncDefaultConnection.__complete, future)
        client = self.__clients.pop(loop, None)
        if client is not None:
            await client.aclose()
