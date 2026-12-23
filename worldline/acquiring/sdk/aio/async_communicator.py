from typing import Any, List, Mapping, Optional, Tuple, Type, Union
from urllib.parse import ParseResult

from .authentication.async_authenticator import AsyncAuthenticator
from .communication.async_connection import AsyncChunks, AsyncConnection, AsyncResponse

from worldline.acquiring.sdk.call_context import CallContext
from worldline.acquiring.sdk.communicator_base import CommunicatorBase
from worldline.acquiring.sdk.communication.metadata_provider import MetadataProvider
from worldline.acquiring.sdk.communication.param_request import ParamRequest
from worldline.acquiring.sdk.communication.request_header import RequestHeader
from worldline.acquiring.sdk.communication.request_param import RequestParam
from worldline.acquiring.sdk.json.marshaller import Marshaller, T
from worldline.acquiring.sdk.log.body_obfuscator import BodyObfuscator
from worldline.acquiring.sdk.log.communicator_logger import CommunicatorLogger
from worldline.acquiring.sdk.log.header_obfuscator import HeaderObfuscator
from worldline.acquiring.sdk.log.logging_capable import LoggingCapable
from worldline.acquiring.sdk.log.obfuscation_capable import ObfuscationCapable


AsyncBinaryResponse = Tuple[Mapping[str, str], AsyncChunks]


class AsyncCommunicator(LoggingCapable, ObfuscationCapable, CommunicatorBase):
    """
    Used to communicate with the Worldline Acquiring platform web services from asynchronous code.

    It contains all the logic to transform a request object to an HTTP request and an HTTP response to a response object.
    It builds requests and turns responses into objects or exceptions in the same way as the synchronous Communicator.
    """

    def __init__(self, api_endpoint: Union[str, ParseResult], connection: AsyncConnection,
                 authenticator: AsyncAuthenticator, metadata_provider: MetadataProvider, marshaller: Marshaller):
        api_endpoint = self._validate_arguments(api_endpoint, connection, authenticator, metadata_provider, marshaller)
        self.__api_endpoint = api_endpoint
        self.__connection = connection
        self.__authenticator = authenticator
        self.__metadata_provider = metadata_provider
        self.__marshaller = marshaller

    async def aclose(self) -> None:
        """
        Releases any system resources associated with this object.
        """
        await self.__connection.aclose()

    async def _get_with_binary_response(self, relative_path: str, request_headers: Optional[List[RequestHeader]],
                                        request_parameters: Optional[ParamRequest],
                                        context: Optional[CallContext]) -> AsyncResponse:
        request_parameter_list = self._to_request_parameter_list(request_parameters)
        uri = self._to_absolute_uri(relative_path, request_parameter_list)
        if request_headers is None:
            request_headers = []
        await self._add_generic_headers("GET", uri, request_headers, context)

        return await self.__connection.get(uri, request_headers)

    async def get_with_binary_response(self, relative_path: str, request_headers: Optional[List[RequestHeader]],
                                       request_parameters: Optional[ParamRequest],
                                       context: Optional[CallContext]) -> AsyncBinaryResponse:
        """
        Corresponds to the HTTP GET method.

        The returned chunks must be consumed or closed, either with aclose or with async with.

        :param relative_path: The path to call, relative to the base URI.
        :param request_headers: An optional list of request headers.
        :param request_parameters: An optional set of request parameters.
        :param context: The optional call context to use.
        :raise CommunicationException: when an exception occurred communicating with the Worldline Acquiring platform
        :raise ResponseException: when an error response was received from the Worldline Acquiring platform
        """
        (status, headers, chunks) = await self._get_with_binary_response(relative_path, request_headers, request_parameters, context)
        return await self._process_binary_response(status, chunks, headers, relative_path, context)

    async def get(self, relative_path: str, request_headers: Optional[List[RequestHeader]],
                  request_parameters: Optional[ParamRequest],
                  response_type: Type[T],
                  context: Optional[CallContext]) -> T:
        """
        Corresponds to the HTTP GET method.

        :param relative_path: The path to call, relative to the base URI.
        :param request_headers: An optional list of request headers.
        :param request_parameters: An optional set of request parameters.
        :param response_type: The type of response to return.
        :param context: The optional call context to use.
        :raise CommunicationException: when an exception occurred communicating with the Worldline Acquiring platform
        :raise ResponseException: when an error response was received from the Worldline Acquiring platform
        """
        (status, headers, chunks) = await self._get_with_binary_response(relative_path, request_headers, request_parameters, context)
        return await self._process_response(status, chunks, headers, relative_path, response_type, context)

    async def _delete_with_binary_response(self, relative_path: str, request_headers: Optional[List[RequestHeader]],
                                           request_parameters: Optional[ParamRequest],
                                           context: Optional[CallContext]) -> AsyncResponse:
        request_parameter_list = self._to_request_parameter_list(request_parameters)
        uri = self._to_absolute_uri(relative_path, request_parameter_list)
        if request_headers is None:
            request_headers = []
        await self._add_generic_headers("DELETE", uri, request_headers, context)

        return await self.__connection.delete(uri, request_headers)

    async def delete_with_binary_response(self, relative_path: str, request_headers: Optional[List[RequestHeader]],
                                          request_parameters: Optional[ParamRequest],
                                          context: Optional[CallContext]) -> AsyncBinaryResponse:
        """
        Corresponds to the HTTP DELETE method.

        The returned chunks must be consumed or closed, either with aclose or with async with.

        :param relative_path: The path to call, relative to the base URI.
        :param request_headers: An optional list of request headers.
        :param request_parameters: An optional set of request parameters.
        :param context: The optional call context to use.
        :raise CommunicationException: when an exception occurred communicating with the Worldline Acquiring platform
        :raise ResponseException: when an error response was received from the Worldline Acquiring platform
        """
        (status, headers, chunks) = await self._delete_with_binary_response(relative_path, request_headers, request_parameters, context)
        return await self._process_binary_response(status, chunks, headers, relative_path, context)

    async def delete(self, relative_path: str, request_headers: Optional[List[RequestHeader]],
                     request_parameters: Optional[ParamRequest],
                     response_type: Type[T],
                     context: Optional[CallContext]) -> T:
        """
        Corresponds to the HTTP DELETE method.

        :param relative_path: The path to call, relative to the base URI.
        :param request_headers: An optional list of request headers.
        :param request_parameters: An optional set of request parameters.
        :param response_type: The type of response to return.
        :param context: The optional call context to use.
        :raise CommunicationException: when an exception occurred communicating with the Worldline Acquiring platform
        :raise ResponseException: when an error response was received from the Worldline Acquiring platform
        """
        (status, headers, chunks) = await self._delete_with_binary_response(relative_path, request_headers, request_parameters, context)
        return await self._process_response(status, chunks, headers, relative_path, response_type, context)

    async def _post_with_binary_response(self, relative_path: str, request_headers: Optional[List[RequestHeader]],
                                         request_parameters: Optional[ParamRequest],
                                         request_body: Any,
                                         context: Optional[CallContext]) -> AsyncResponse:
        request_parameter_list = self._to_request_parameter_list(request_parameters)
        uri = self._to_absolute_uri(relative_path, request_parameter_list)
        if request_headers is None:
            request_headers = []

        body = self._prepare_body(request_headers, request_body, self.__marshaller)

        await self._add_generic_headers("POST", uri, request_headers, context)
        return await self.__connection.post(uri, request_headers, body)

    async def post_with_binary_response(self, relative_path: str, request_headers: Optional[List[RequestHeader]],
                                        request_parameters: Optional[ParamRequest], request_body: Any,
                                        context: Optional[CallContext]) -> AsyncBinaryResponse:
        """
        Corresponds to the HTTP POST method.

        The returned chunks must be consumed or closed, either with aclose or with async with.

        :param relative_path: The path to call, relative to the base URI.
        :param request_headers: An optional list of request headers.
        :param request_parameters: An optional set of request parameters.
        :param request_body: The optional request body to send.
        :param context: The optional call context to use.
        :raise CommunicationException: when an exception occurred communicating with the Worldline Acquiring platform
        :raise ResponseException: when an error response was received from the Worldline Acquiring platform
        """
        (status, headers, chunks) = await self._post_with_binary_response(relative_path, request_headers, request_parameters, request_body, context)
        return await self._process_binary_response(status, chunks, headers, relative_path, context)

    async def post(self, relative_path: str, request_headers: Optional[List[RequestHeader]],
                   request_parameters: Optional[ParamRequest], request_body: Any,
                   response_type: Type[T],
                   context: Optional[CallContext]) -> T:
        """
        Corresponds to the HTTP POST method.

        :param relative_path: The path to call, relative to the base URI.
        :param request_headers: An optional list of request headers.
        :param request_parameters: An optional set of request parameters.
        :param request_body: The optional request body to send.
        :param response_type: The type of response to return.
        :param context: The optional call context to use.
        :raise CommunicationException: when an exception occurred communicating with the Worldline Acquiring platform
        :raise ResponseException: when an error response was received from the Worldline Acquiring platform
        """
        (status, headers, chunks) = await self._post_with_binary_response(relative_path, request_headers, request_parameters, request_body, context)
        return await self._process_response(status, chunks, headers, relative_path, response_type, context)

    async def _put_with_binary_response(self, relative_path: str, request_headers: Optional[List[RequestHeader]],
                                        request_parameters: Optional[ParamRequest], request_body: Any,
                                        context: Optional[CallContext]) -> AsyncResponse:
        request_parameter_list = self._to_request_parameter_list(request_parameters)
        uri = self._to_absolute_uri(relative_path, request_parameter_list)
        if request_headers is None:
            request_headers = []

        body = self._prepare_body(request_headers, request_body, self.__marshaller)

        await self._add_generic_headers("PUT", uri, request_headers, context)
        return await self.__connection.put(uri, request_headers, body)

    async def put_with_binary_response(self, relative_path: str, request_headers: Optional[List[RequestHeader]],
                                       request_parameters: Optional[ParamRequest], request_body: Any,
                                       context: Optional[CallContext]) -> AsyncBinaryResponse:
        """
        Corresponds to the HTTP PUT method.

        The returned chunks must be consumed or closed, either with aclose or with async with.

        :param relative_path: The path to call, relative to the base URI.
        :param request_headers: An optional list of request headers.
        :param request_parameters: An optional set of request parameters.
        :param request_body: The optional request body to send.
        :param context: The optional call context to use.
        :raise CommunicationException: when an exception occurred communicating with the Worldline Acquiring platform
        :raise ResponseException: when an error response was received from the Worldline Acquiring platform
        """
        (status, headers, chunks) = await self._put_with_binary_response(relative_path, request_headers, request_parameters, request_body, context)
        return await self._process_binary_response(status, chunks, headers, relative_path, context)

    async def put(self, relative_path: str, request_headers: Optional[List[RequestHeader]],
                  request_parameters: Optional[ParamRequest], request_body: Any,
                  response_type: Type[T],
                  context: Optional[CallContext]) -> T:
        """
        Corresponds to the HTTP PUT method.

        :param relative_path: The path to call, relative to the base URI.
        :param request_headers: An optional list of request headers.
        :param request_parameters: An optional set of request parameters.
        :param request_body: The optional request body to send.
        :param response_type: The type of response to return.
        :param context: The optional call context to use.
        :raise CommunicationException: when an exception occurred communicating with the Worldline Acquiring platform
        :raise ResponseException: when an error response was received from the Worldline Acquiring platform
        """
        (status, headers, chunks) = await self._put_with_binary_response(relative_path, request_headers, request_parameters, request_body, context)
        return await self._process_response(status, chunks, headers, relative_path, response_type, context)

    @property
    def marshaller(self) -> Marshaller:
        """
        :return: The Marshaller object associated with this communicator. Never None.
        """
        return self.__marshaller

    def _to_absolute_uri(self, relative_path: str, request_parameters: Optional[List[RequestParam]]) -> ParseResult:
        return self._build_absolute_uri(self.__api_endpoint, relative_path, request_parameters)

    async def _add_generic_headers(self, http_method: str, uri: ParseResult, request_headers: List[RequestHeader],
                                   context: Optional[CallContext]) -> None:
        """
        Adds the necessary headers to the given list of headers. This includes
        the authorization header, which uses other headers, so when you need to
        override this method, make sure to call super()._add_generic_headers at the
        end of your overridden method.
        """
        self._add_generic_headers_before_authorization(request_headers, self.__metadata_provider, context)
        # add authorization
        authenticator = self.__authenticator
        authorization = await authenticator.get_authorization(http_method, uri, request_headers)
        request_headers.append(RequestHeader("Authorization", authorization))

    @staticmethod
    async def __collect_chunks(chunks: AsyncChunks) -> str:
        collected_body = b""
        async for chunk in chunks:
            collected_body += chunk
        return collected_body.decode('utf-8')

    async def _process_binary_response(self, status: int, chunks: AsyncChunks, headers: Mapping[str, str],
                                       request_path: str, context: Optional[CallContext]) -> AsyncBinaryResponse:
        try:
            if context is not None:
                self._update_context(headers, context)
            await self._throw_exception_if_necessary_binary(status, chunks, headers, request_path)
        except BaseException:
            # the caller never receives the chunks, so release the connection here
            await chunks.aclose()
            raise
        return headers, chunks

    async def _process_response(self, status: int, chunks: AsyncChunks, headers: Mapping[str, str],
                                request_path: str, response_type: Type[T], context: Optional[CallContext]) -> T:
        try:
            if context is not None:
                self._update_context(headers, context)
            body = await self.__collect_chunks(chunks)
        finally:
            await chunks.aclose()
        self._throw_exception_if_necessary(status, body, headers, request_path)
        return self.__marshaller.unmarshal(body, response_type)

    async def _throw_exception_if_necessary_binary(self, status: int, chunks: AsyncChunks,
                                                   headers: Mapping[str, str], request_path: str) -> None:
        """
        Checks the Response for errors and throws an exception if necessary.
        """
        if self._is_error_status(status):
            body = await self.__collect_chunks(chunks)
            self._throw_exception(status, body, headers, request_path)

    def _throw_exception_if_necessary(self, status: int, body: str, headers: Mapping[str, str], request_path: str) -> None:
        """
        Checks the Response for errors and throws an exception if necessary.
        """
        if self._is_error_status(status):
            self._throw_exception(status, body, headers, request_path)

    def set_body_obfuscator(self, body_obfuscator: BodyObfuscator) -> None:
        # delegate to the connection
        self.__connection.set_body_obfuscator(body_obfuscator)

    def set_header_obfuscator(self, header_obfuscator: HeaderObfuscator) -> None:
        # delegate to the connection
        self.__connection.set_header_obfuscator(header_obfuscator)

    def enable_logging(self, communicator_logger: CommunicatorLogger) -> None:
        # delegate to the connection
        self.__connection.enable_logging(communicator_logger)

    def disable_logging(self) -> None:
        # delegate to the connection
        self.__connection.disable_logging()

    async def __aenter__(self) -> 'AsyncCommunicator':
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.aclose()
