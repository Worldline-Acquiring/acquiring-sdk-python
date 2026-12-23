from abc import ABC, abstractmethod
from typing import AsyncIterator, Mapping, Sequence, Tuple

from worldline.acquiring.sdk.communication.connection import RequestBody, URI
from worldline.acquiring.sdk.communication.request_header import RequestHeader
from worldline.acquiring.sdk.log.logging_capable import LoggingCapable
from worldline.acquiring.sdk.log.obfuscation_capable import ObfuscationCapable


class AsyncChunks(ABC, AsyncIterator[bytes]):
    """
    The body of a response as an asynchronous iterator of chunks of bytes.

    The response stays open until the body has been consumed completely or until it is closed.
    Always consume the chunks or close them, either with aclose or with async with, or the connection
    that carries the response is not released. Closing more than once is harmless.
    """

    def __aiter__(self) -> 'AsyncChunks':
        return self

    @abstractmethod
    async def __anext__(self) -> bytes:
        raise NotImplementedError

    @abstractmethod
    async def aclose(self) -> None:
        """
        Releases the response and the connection it uses. Closing more than once is harmless.
        """
        raise NotImplementedError

    async def __aenter__(self) -> 'AsyncChunks':
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.aclose()


AsyncResponse = Tuple[int, Mapping[str, str], AsyncChunks]


class AsyncConnection(LoggingCapable, ObfuscationCapable, ABC):
    """
    Represents an asynchronous connection to the Worldline Acquiring platform server.
    """

    @abstractmethod
    async def get(self, url: URI, request_headers: Sequence[RequestHeader]) -> AsyncResponse:
        """
        Send a GET request to the Worldline Acquiring platform and return the response.

        :param url: The URI to call, including any necessary query parameters.
        :param request_headers: An optional sequence of request headers.
        :return: The response from the Worldline Acquiring platform as a tuple with
         the status code, headers and the body as AsyncChunks
        :raise CommunicationException: when an exception occurred communicating
         with the Worldline Acquiring platform
        """
        raise NotImplementedError

    @abstractmethod
    async def delete(self, url: URI, request_headers: Sequence[RequestHeader]) -> AsyncResponse:
        """
        Send a DELETE request to the Worldline Acquiring platform and return the response.

        :param url: The URI to call, including any necessary query parameters.
        :param request_headers: An optional sequence of request headers.
        :return: The response from the Worldline Acquiring platform as a tuple with
         the status code, headers and the body as AsyncChunks
        :raise CommunicationException: when an exception occurred communicating
         with the Worldline Acquiring platform
        """
        raise NotImplementedError

    @abstractmethod
    async def post(self, url: URI, request_headers: Sequence[RequestHeader], body: RequestBody) -> AsyncResponse:
        """
        Send a POST request to the Worldline Acquiring platform and return the response.

        :param url: The URI to call, including any necessary query parameters.
        :param request_headers: An optional sequence of request headers.
        :param body: The optional body to send.
        :return: The response from the Worldline Acquiring platform as a tuple with
         the status code, headers and the body as AsyncChunks
        :raise CommunicationException: when an exception occurred communicating
         with the Worldline Acquiring platform
        """
        raise NotImplementedError

    @abstractmethod
    async def put(self, url: URI, request_headers: Sequence[RequestHeader], body: RequestBody) -> AsyncResponse:
        """
        Send a PUT request to the Worldline Acquiring platform and return the response.

        :param url: The URI to call, including any necessary query parameters.
        :param request_headers: An optional sequence of request headers.
        :param body: The optional body to send.
        :return: The response from the Worldline Acquiring platform as a tuple with
         the status code, headers and the body as AsyncChunks
        :raise CommunicationException: when an exception occurred communicating
         with the Worldline Acquiring platform
        """
        raise NotImplementedError

    async def aclose(self) -> None:
        """
        Releases any system resources associated with this object.
        """
        pass

    async def __aenter__(self) -> 'AsyncConnection':
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.aclose()
