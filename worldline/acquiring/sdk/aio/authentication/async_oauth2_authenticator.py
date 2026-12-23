import asyncio
import time
import ssl
import weakref
from json import loads
from threading import Lock
from typing import Any, Callable, Coroutine, Optional, Sequence, Tuple
from urllib.parse import ParseResult, quote

from .async_authenticator import AsyncAuthenticator

from worldline.acquiring.sdk.aio.communication.async_connection import AsyncChunks
from worldline.acquiring.sdk.aio.communication.async_default_connection import AsyncDefaultConnection
from worldline.acquiring.sdk.authentication.oauth2_exception import OAuth2Exception
from worldline.acquiring.sdk.authentication.oauth2_scopes import OAuth2Scopes
from worldline.acquiring.sdk.communicator_configuration import CommunicatorConfiguration
from worldline.acquiring.sdk.communication.request_header import RequestHeader


class _TokenType(object):
    """
    The access token for one set of scopes, with the refresh that is currently running for it.
    """

    def __init__(self, path: str, scopes: str):
        self.path = path
        self.scopes = scopes
        # The access token and the moment it expires, in the clock of time.monotonic. The tuple is replaced as a whole,
        # so a reader never sees a token together with the expiration of another token.
        self.__token: Optional[Tuple[str, float]] = None
        # The refresh in progress per event loop. A task can only be awaited on the loop that runs it, so every
        # loop that needs a token while the token is missing or expired gets its own refresh, shared by all its callers.
        self.__refreshes: 'weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Task]' = weakref.WeakKeyDictionary()
        # Only guards the two attributes above while they are read or changed. It is never held while awaiting.
        self.__lock = Lock()

    @property
    def access_token(self) -> Optional[str]:
        """
        :return: The access token if there is one and it has not expired, None otherwise.
        """
        token = self.__token
        if token is not None and token[1] >= time.monotonic():
            return token[0]
        return None

    def store(self, access_token: str, expiration: float) -> None:
        self.__token = (access_token, expiration)

    def refresh_task(self, loop: asyncio.AbstractEventLoop,
                     start: Callable[[], Coroutine[Any, Any, str]]) -> 'asyncio.Task[str]':
        """
        :return: The refresh that is running on the given loop, or a new one if there is none.
         A refresh that has already finished is never returned, so a failed refresh is not repeated to later callers.
        """
        with self.__lock:
            task = self.__refreshes.get(loop)
            if task is None or task.done():
                task = loop.create_task(start())
                self.__refreshes[loop] = task
                task.add_done_callback(lambda finished: self.__refresh_finished(loop, finished))
            return task

    def __refresh_finished(self, loop: asyncio.AbstractEventLoop, task: 'asyncio.Task[str]') -> None:
        with self.__lock:
            if self.__refreshes.get(loop) is task:
                del self.__refreshes[loop]
        if not task.cancelled():
            # Every caller that waited for the refresh has received its outcome. This marks the exception as retrieved,
            # for the case that all of them were cancelled and nobody did.
            task.exception()


class AsyncOAuth2Authenticator(AsyncAuthenticator):
    """
    OAuth2 Authenticator implementation for asynchronous code.

    It keeps one access token per set of scopes and reuses it until it expires. When a token is missing or expired,
    all concurrent callers share a single request for a new token. If that request fails, they all receive its exception
    and the next call makes a new request. A caller that is cancelled while it waits does not cancel the request for the others.

    It can be used from several event loops, one after the other or at the same time in different threads.
    """

    def __init__(self, communicator_configuration: CommunicatorConfiguration, *, ssl_context: Optional[ssl.SSLContext] = None):
        """
        Constructs a new AsyncOAuth2Authenticator instance using the provided CommunicatorConfiguration.

        :param communicator_configuration: The configuration object containing the OAuth2 client id, client secret
         and token URI, connection timeout, and socket timeout. None of these can be None or empty,
         and the timeout values must be positive.
        :param ssl_context: The SSL context for the request of the access token; the default SSL context when None.
         Use the SSL context of the AsyncDefaultConnection of the communicator, so that both trust the same servers.
        """
        AsyncAuthenticator.__init__(self)

        if not communicator_configuration.oauth2_client_id:
            raise ValueError("oauth2_client_id is required")
        if not communicator_configuration.oauth2_client_secret:
            raise ValueError("oauth2_client_secret is required")
        if not communicator_configuration.oauth2_token_uri:
            raise ValueError("oauth2_client_token_uri is required")
        if communicator_configuration.connect_timeout <= 0:
            raise ValueError("connect_timeout must be positive")
        if communicator_configuration.socket_timeout <= 0:
            raise ValueError("socket_timeout must be positive")

        self.__client_id = communicator_configuration.oauth2_client_id
        self.__client_secret = communicator_configuration.oauth2_client_secret
        self.__token_uri = communicator_configuration.oauth2_token_uri
        self.__connect_timeout = communicator_configuration.connect_timeout
        self.__socket_timeout = communicator_configuration.socket_timeout
        self.__proxy_configuration = communicator_configuration.proxy_configuration
        self.__ssl_context = ssl_context

        oauth2_scopes = communicator_configuration.oauth2_scopes
        if oauth2_scopes:
            self.__token_types = [_TokenType("", oauth2_scopes)]
        else:
            # Only a limited amount of scopes may be sent in one request.
            # While at the moment all scopes fit in one request, keep this code so we can easily add more token types if necessary.
            # The empty path will ensure that all paths will match, as each full path ends with an empty string.
            self.__token_types = [_TokenType("", " ".join(sorted(OAuth2Scopes.all())))]

    async def get_authorization(self, http_method: Optional[str], resource_uri: Optional[ParseResult],
                                request_headers: Optional[Sequence[RequestHeader]]) -> str:
        token_type = self.__get_token_type(resource_uri.path)
        access_token = token_type.access_token
        if access_token is None:
            loop = asyncio.get_running_loop()
            refresh = token_type.refresh_task(loop, lambda: self.__get_access_token(token_type))
            # Waiting with asyncio.wait, not awaiting the task itself: cancelling this call stops only this call,
            # the refresh goes on for the others. Each caller then gets the outcome of the refresh, the token or its exception.
            await asyncio.wait((refresh,))
            access_token = refresh.result()
        return "Bearer " + access_token

    async def __get_access_token(self, token_type: _TokenType) -> str:
        async with AsyncDefaultConnection(connect_timeout=self.__connect_timeout,
                                          socket_timeout=self.__socket_timeout,
                                          max_connections=1,
                                          proxy_configuration=self.__proxy_configuration,
                                          ssl_context=self.__ssl_context) as connection:

            request_headers = [RequestHeader("Content-Type", "application/x-www-form-urlencoded")]
            body = "grant_type=client_credentials&client_id=%s&client_secret=%s&scope=%s" \
                   % (quote(self.__client_id, safe=""), quote(self.__client_secret, safe=""), quote(token_type.scopes, safe=""))

            start_time = time.monotonic()

            status, _, chunks = await connection.post(self.__token_uri, request_headers, body)
            response_body = await AsyncOAuth2Authenticator.__collect_chunks(chunks)

        try:
            access_token_response = loads(response_body)
        except ValueError:
            access_token_response = None
        if not isinstance(access_token_response, dict):
            access_token_response = {}

        if status != 200:
            if "error" in access_token_response:
                error_description = access_token_response["error_description"] if "error_description" in access_token_response else None
                raise OAuth2Exception("There was an error while retrieving the OAuth2 access token: %s - %s"
                                      % (access_token_response["error"], error_description))
            raise OAuth2Exception("There was an error while retrieving the OAuth2 access token: unexpected response with status %d"
                                  % status)

        access_token = access_token_response.get("access_token")
        expires_in = access_token_response.get("expires_in")
        if not access_token or isinstance(expires_in, bool) or not isinstance(expires_in, (int, float)):
            raise OAuth2Exception("There was an error while retrieving the OAuth2 access token: "
                                  "the response contains no access_token or no valid expires_in")

        token_type.store(access_token, start_time + expires_in)
        return access_token

    def __get_token_type(self, path: str) -> _TokenType:
        for token_type_entry in self.__token_types:
            path_with_trailing_slash = token_type_entry.path + "/"
            if path.endswith(token_type_entry.path) or path_with_trailing_slash in path:
                return token_type_entry

        raise OAuth2Exception("Scope could not be found for path " + path)

    @staticmethod
    async def __collect_chunks(chunks: AsyncChunks) -> str:
        collected_body = b""
        async with chunks:
            async for chunk in chunks:
                collected_body += chunk
        return collected_body.decode('utf-8')
