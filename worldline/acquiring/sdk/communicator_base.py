import uuid

from datetime import datetime, timezone
from typing import Any, cast, List, Mapping, Optional, Union
from urllib.parse import quote, urlparse, ParseResult

from .call_context import CallContext

from worldline.acquiring.sdk.communication.communication_exception import CommunicationException
from worldline.acquiring.sdk.communication.metadata_provider import MetadataProvider
from worldline.acquiring.sdk.communication.multipart_form_data_object import MultipartFormDataObject
from worldline.acquiring.sdk.communication.multipart_form_data_request import MultipartFormDataRequest
from worldline.acquiring.sdk.communication.not_found_exception import NotFoundException
from worldline.acquiring.sdk.communication.param_request import ParamRequest
from worldline.acquiring.sdk.communication.request_header import RequestHeader
from worldline.acquiring.sdk.communication.request_param import RequestParam
from worldline.acquiring.sdk.communication.response_exception import ResponseException
from worldline.acquiring.sdk.communication.response_header import get_header_value
from worldline.acquiring.sdk.json.marshaller import Marshaller


class CommunicatorBase(object):
    """
    The part of a communicator that does not communicate: it builds URIs, headers and request bodies,
    and it turns the status, headers and body of a response into an exception when necessary.

    The synchronous Communicator and the asynchronous AsyncCommunicator share it, so both behave the same.
    It holds no state: the subclasses keep their own fields and pass what is needed to these methods.
    """

    @staticmethod
    def _validate_arguments(api_endpoint: Union[str, ParseResult], connection: Any, authenticator: Any,
                            metadata_provider: MetadataProvider, marshaller: Marshaller) -> ParseResult:
        """
        Checks the arguments of the constructor of a communicator.

        :return: The api_endpoint as a ParseResult
        :raise ValueError: when an argument is missing or invalid
        """
        if api_endpoint is None:
            raise ValueError("api_endpoint is required")
        if isinstance(api_endpoint, str):
            api_endpoint = urlparse(api_endpoint)
        if api_endpoint.scheme.lower() not in ["http", "https"] or not api_endpoint.netloc:
            raise ValueError("invalid api_endpoint: " + str(api_endpoint))
        if api_endpoint.path:
            raise ValueError("api_endpoint should not contain a path")
        if api_endpoint.username is not None or api_endpoint.query or api_endpoint.fragment:
            raise ValueError("api_endpoint should not contain user info, query or fragment")
        if connection is None:
            raise ValueError("connection is required")
        if authenticator is None:
            raise ValueError("authenticator is required")
        if metadata_provider is None:
            raise ValueError("metadata_provider is required")
        if marshaller is None:
            raise ValueError("marshaller is required")
        return api_endpoint

    @staticmethod
    def _to_request_parameter_list(request_parameters: Optional[ParamRequest]) -> Optional[List[RequestParam]]:
        if request_parameters is None:
            return None
        return request_parameters.to_request_parameters()

    @staticmethod
    def _build_absolute_uri(api_endpoint: ParseResult, relative_path: str,
                            request_parameters: Optional[List[RequestParam]]) -> ParseResult:
        if relative_path.startswith("/"):
            absolute_path = relative_path
        else:
            absolute_path = "/" + relative_path
        uri = api_endpoint.geturl() + absolute_path
        separator = "?"
        if request_parameters is not None:
            for nvp in request_parameters:
                uri += separator
                uri += quote(nvp.name) + "=" + quote(cast(str, nvp.value))
                separator = "&"
        # no need to revalidate that uri has a valid scheme and netloc
        return urlparse(uri)

    @staticmethod
    def _prepare_body(request_headers: List[RequestHeader], request_body: Any, marshaller: Marshaller):
        """
        Adds the Content-Type header for the given request body to the given request headers
        and returns the body to send: a multipart form data object, a marshalled string or None.
        """
        body = None
        if isinstance(request_body, MultipartFormDataObject):
            request_headers.append(RequestHeader("Content-Type", request_body.content_type))
            body = request_body
        elif isinstance(request_body, MultipartFormDataRequest):
            multipart = request_body.to_multipart_form_data_object()
            request_headers.append(RequestHeader("Content-Type", multipart.content_type))
            body = multipart
        elif request_body is not None:
            request_headers.append(RequestHeader("Content-Type", "application/json"))
            body = marshaller.marshal(request_body)
        return body

    def _add_generic_headers_before_authorization(self, request_headers: List[RequestHeader],
                                                  metadata_provider: MetadataProvider,
                                                  context: Optional[CallContext]) -> None:
        """
        Adds all generic headers except the authorization header, which uses the other headers
        and therefore has to be added last.
        """
        # add server meta info header
        request_headers.extend(metadata_provider.metadata_headers)
        # add date header
        request_headers.append(RequestHeader("Date", self._get_header_date_string()))
        # add trace id header
        request_headers.append(RequestHeader("Trace-Id", str(uuid.uuid4())))
        # no context specific headers at this time

    @staticmethod
    def _get_header_date_string() -> str:
        """
        Returns the date in the preferred format for the HTTP date header.
        """
        date_format_utc = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
        return date_format_utc

    @staticmethod
    def _update_context(headers: Mapping[str, str], context: Optional[CallContext]) -> None:
        """
        Updates the given call context based on the contents of the given response.
        """
        # no context specific headers at this time
        pass

    @staticmethod
    def _is_error_status(status: int) -> bool:
        # status codes in the 100 or 300 range are not expected
        return status < 200 or status >= 300

    @staticmethod
    def _throw_exception(status: int, body: str, headers: Mapping[str, str], request_path: str) -> None:
        """
        Throws the exception that belongs to the given error response.
        """
        if body and not CommunicatorBase.__is_json(headers):
            cause = ResponseException(status, body, headers)
            if status == 404:
                raise NotFoundException(cause, "The requested resource was not found; invalid path: " + request_path)
            else:
                raise CommunicationException(cause)
        else:
            raise ResponseException(status, body, headers)

    @staticmethod
    def __is_json(headers: Mapping[str, str]) -> bool:
        content_type = get_header_value(headers, "Content-Type")
        if content_type is None:
            return True
        content_type = content_type.lower()
        return ("application/json" == content_type) or \
               ("application/problem+json" == content_type) or \
               (content_type.startswith("application/json")) or \
               (content_type.startswith("application/problem+json"))
