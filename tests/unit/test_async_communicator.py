import asyncio
import json
import unittest
from typing import List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from tests.unit.async_test_utils import (AsyncTestCase, FakeChunks, FakeConnection, HangingChunks, MockAsyncAuthenticator,
                                         RecordingLogger)

from worldline.acquiring.sdk.aio.async_communicator import AsyncCommunicator
from worldline.acquiring.sdk.aio.authentication.async_authenticator import AsyncAuthenticator
from worldline.acquiring.sdk.communication.communication_exception import CommunicationException
from worldline.acquiring.sdk.communication.metadata_provider import MetadataProvider
from worldline.acquiring.sdk.communication.multipart_form_data_object import MultipartFormDataObject
from worldline.acquiring.sdk.communication.multipart_form_data_request import MultipartFormDataRequest
from worldline.acquiring.sdk.communication.not_found_exception import NotFoundException
from worldline.acquiring.sdk.communication.request_param import RequestParam
from worldline.acquiring.sdk.communication.response_exception import ResponseException
from worldline.acquiring.sdk.domain.data_object import DataObject
from worldline.acquiring.sdk.json.default_marshaller import DefaultMarshaller
from worldline.acquiring.sdk.log.communicator_logger import CommunicatorLogger
from worldline.acquiring.sdk.log.body_obfuscator import BodyObfuscator
from worldline.acquiring.sdk.log.header_obfuscator import HeaderObfuscator

ENDPOINT = "https://api.preprod.acquiring.worldline-solutions.com"


class RecordingAuthenticator(AsyncAuthenticator):
    def __init__(self):
        self.calls = []

    async def get_authorization(self, http_method, resource_uri, request_headers) -> str:
        self.calls.append((http_method, resource_uri, [header.name for header in request_headers]))
        return "Recorded"


class Body(DataObject):
    def __init__(self, value: str = "x"):
        self.value = value

    def to_dictionary(self) -> dict:
        return {"value": self.value}

    def from_dictionary(self, dictionary: dict) -> 'Body':
        self.value = dictionary.get("value")
        return self


class MultipartRequest(MultipartFormDataRequest):
    def __init__(self):
        self.multipart = MultipartFormDataObject()
        self.multipart.add_value("name", "value")

    def to_multipart_form_data_object(self) -> MultipartFormDataObject:
        return self.multipart


def create_communicator(connection: Optional[FakeConnection] = None, authenticator: Optional[AsyncAuthenticator] = None) -> AsyncCommunicator:
    return AsyncCommunicator(urlparse(ENDPOINT),
                             connection if connection is not None else FakeConnection(),
                             authenticator if authenticator is not None else MockAsyncAuthenticator(),
                             MetadataProvider("Worldline"),
                             DefaultMarshaller.instance())


def header_values(headers) -> dict:
    return {header.name: header.value for header in headers}


class AsyncCommunicatorTest(AsyncTestCase):
    """Tests that AsyncCommunicator builds requests and handles responses in the same way as the synchronous Communicator"""

    async def test_arguments_are_required(self):
        connection, authenticator, marshaller = FakeConnection(), MockAsyncAuthenticator(), DefaultMarshaller.instance()
        metadata_provider = MetadataProvider("Worldline")
        for index, message in enumerate(["api_endpoint", "connection", "authenticator", "metadata_provider", "marshaller"]):
            arguments = [ENDPOINT, connection, authenticator, metadata_provider, marshaller]
            arguments[index] = None
            with self.assertRaises(ValueError) as context:
                AsyncCommunicator(*arguments)
            self.assertEqual(message + " is required", str(context.exception))

    async def test_invalid_endpoints(self):
        for endpoint in ["ftp://localhost", "https://", "https://localhost/path", "https://user@localhost", "https://localhost?a=b"]:
            with self.assertRaises(ValueError, msg=endpoint):
                AsyncCommunicator(endpoint, FakeConnection(), MockAsyncAuthenticator(), MetadataProvider("Worldline"), DefaultMarshaller.instance())

    async def test_the_endpoint_can_be_a_string(self):
        communicator = AsyncCommunicator(ENDPOINT, FakeConnection(), MockAsyncAuthenticator(), MetadataProvider("Worldline"),
                                         DefaultMarshaller.instance())
        self.assertEqual(ENDPOINT + "/v1/ping", communicator._to_absolute_uri("/v1/ping", None).geturl())

    async def test_marshaller(self):
        self.assertIs(DefaultMarshaller.instance(), create_communicator().marshaller)

    async def test_to_absolute_uri(self):
        communicator = create_communicator()
        uri1 = communicator._to_absolute_uri("v1/merchant/20000/convertamount", [])
        uri2 = communicator._to_absolute_uri("/v1/merchant/20000/convertamount", [])
        self.assertEqual(ENDPOINT + "/v1/merchant/20000/convertamount", uri1.geturl())
        self.assertEqual(ENDPOINT + "/v1/merchant/20000/convertamount", uri2.geturl())

    async def test_to_absolute_uri_with_request_parameters(self):
        communicator = create_communicator()
        parameters = [RequestParam("amount", "1000"), RequestParam("source", "EUR"), RequestParam("target", "a b&c")]
        uri1 = communicator._to_absolute_uri("v1/merchant/20000/convertamount", parameters)
        uri2 = communicator._to_absolute_uri("/v1/merchant/20000/convertamount", parameters)
        expected = ENDPOINT + "/v1/merchant/20000/convertamount?amount=1000&source=EUR&target=a%20b%26c"
        self.assertEqual(expected, uri1.geturl())
        self.assertEqual(expected, uri2.geturl())

    async def test_the_connection_gets_the_absolute_uri(self):
        connection = FakeConnection()
        await create_communicator(connection).get("/v1/ping", None, None, DataObject, None)
        self.assertEqual(ENDPOINT + "/v1/ping", connection.calls[0][1].geturl())

    async def test_the_methods_use_the_matching_connection_methods(self):
        connection = FakeConnection()
        communicator = create_communicator(connection)
        await communicator.get("/v1/a", None, None, Body, None)
        await communicator.delete("/v1/b", None, None, Body, None)
        await communicator.post("/v1/c", None, None, Body(), Body, None)
        await communicator.put("/v1/d", None, None, Body(), Body, None)
        self.assertEqual([("GET", "/v1/a"), ("DELETE", "/v1/b"), ("POST", "/v1/c"), ("PUT", "/v1/d")],
                         [(call[0], call[1].path) for call in connection.calls])

    async def test_generic_headers(self):
        connection = FakeConnection()
        authenticator = RecordingAuthenticator()
        await create_communicator(connection, authenticator).get("/v1/ping", None, None, Body, None)

        headers = header_values(connection.calls[0][2])
        self.assertEqual({"X-WL-ServerMetaInfo", "Date", "Trace-Id", "Authorization"}, set(headers))
        self.assertEqual("Recorded", headers["Authorization"])
        self.assertTrue(headers["Date"].endswith(" GMT"))
        # the authorization is requested last, so it can use the other headers
        self.assertEqual("GET", authenticator.calls[0][0])
        self.assertEqual("/v1/ping", authenticator.calls[0][1].path)
        self.assertEqual(["X-WL-ServerMetaInfo", "Date", "Trace-Id"], authenticator.calls[0][2])

    async def test_each_call_gets_its_own_trace_id(self):
        connection = FakeConnection()
        communicator = create_communicator(connection)
        await communicator.get("/v1/ping", None, None, Body, None)
        await communicator.get("/v1/ping", None, None, Body, None)
        trace_ids = [header_values(call[2])["Trace-Id"] for call in connection.calls]
        self.assertEqual(2, len(set(trace_ids)))

    async def test_a_json_body_is_marshalled(self):
        connection = FakeConnection()
        await create_communicator(connection).post("/v1/c", None, None, Body("zoë"), Body, None)
        method, uri, headers, body = connection.calls[0]
        self.assertEqual("application/json", header_values(headers)["Content-Type"])
        self.assertEqual({"value": "zoë"}, json.loads(body))

    async def test_a_multipart_body(self):
        connection = FakeConnection()
        communicator = create_communicator(connection)
        multipart = MultipartFormDataObject()
        await communicator.post("/v1/c", None, None, multipart, Body, None)
        request = MultipartRequest()
        await communicator.put("/v1/d", None, None, request, Body, None)

        self.assertIs(multipart, connection.calls[0][3])
        self.assertEqual(multipart.content_type, header_values(connection.calls[0][2])["Content-Type"])
        self.assertIs(request.multipart, connection.calls[1][3])
        self.assertEqual(request.multipart.content_type, header_values(connection.calls[1][2])["Content-Type"])

    async def test_a_request_without_a_body_has_no_content_type(self):
        connection = FakeConnection()
        await create_communicator(connection).post("/v1/c", None, None, None, Body, None)
        self.assertNotIn("Content-Type", header_values(connection.calls[0][2]))
        self.assertIsNone(connection.calls[0][3])

    async def test_the_given_request_headers_are_sent(self):
        from worldline.acquiring.sdk.communication.request_header import RequestHeader
        connection = FakeConnection()
        await create_communicator(connection).get("/v1/ping", [RequestHeader("X-Test", "value")], None, Body, None)
        self.assertEqual("value", header_values(connection.calls[0][2])["X-Test"])

    async def test_an_authenticator_error_stops_the_call(self):
        class FailingAuthenticator(AsyncAuthenticator):
            async def get_authorization(self, http_method, resource_uri, request_headers) -> str:
                raise RuntimeError("no token")

        connection = FakeConnection()
        with self.assertRaises(RuntimeError):
            await create_communicator(connection, FailingAuthenticator()).get("/v1/ping", None, None, Body, None)
        self.assertEqual([], connection.calls)

    async def test_a_response_is_unmarshalled(self):
        connection = FakeConnection(chunks=FakeChunks([b'{"value": ', b'"z\xc3', b'\xabe"}']))
        response = await create_communicator(connection).get("/v1/ping", None, None, Body, None)
        self.assertEqual("zëe", response.value)

    async def test_a_response_without_content(self):
        connection = FakeConnection(status=204, headers={}, chunks=FakeChunks([]))
        self.assertIsNone(await create_communicator(connection).delete("/v1/void", None, None, None, None))

    async def test_the_body_is_closed_after_a_response(self):
        connection = FakeConnection()
        await create_communicator(connection).get("/v1/ping", None, None, Body, None)
        self.assertEqual(1, connection.chunks.closed)

    async def test_the_body_is_closed_when_it_cannot_be_read(self):
        connection = FakeConnection(chunks=FakeChunks([b"\xff\xfe"]))
        with self.assertRaises(UnicodeDecodeError):
            await create_communicator(connection).get("/v1/ping", None, None, Body, None)
        self.assertEqual(1, connection.chunks.closed)

    async def test_an_error_response_with_json(self):
        connection = FakeConnection(status=400, headers={"Content-Type": "application/json", "X-Test": "1"},
                                    chunks=FakeChunks([b'{"errorId": "1"}']))
        with self.assertRaises(ResponseException) as context:
            await create_communicator(connection).post("/v1/c", None, None, Body(), Body, None)
        exception = context.exception
        self.assertEqual(400, exception.status_code)
        self.assertEqual('{"errorId": "1"}', exception.body)
        self.assertEqual("1", exception.get_header_value("x-test"))
        self.assertEqual(1, connection.chunks.closed)

    async def test_an_error_response_without_content_type(self):
        connection = FakeConnection(status=500, headers={}, chunks=FakeChunks([b"{}"]))
        with self.assertRaises(ResponseException) as context:
            await create_communicator(connection).get("/v1/ping", None, None, Body, None)
        self.assertEqual(500, context.exception.status_code)

    async def test_a_problem_json_error_response(self):
        connection = FakeConnection(status=400, headers={"Content-Type": "application/problem+json; charset=utf-8"},
                                    chunks=FakeChunks([b"{}"]))
        with self.assertRaises(ResponseException):
            await create_communicator(connection).get("/v1/ping", None, None, Body, None)

    async def test_a_not_found_response_that_is_not_json(self):
        connection = FakeConnection(status=404, headers={"Content-Type": "text/html"}, chunks=FakeChunks([b"Not Found"]))
        with self.assertRaises(NotFoundException) as context:
            await create_communicator(connection).get("/v1/missing", None, None, Body, None)
        self.assertIn("/v1/missing", str(context.exception))
        self.assertEqual(404, context.exception.cause.status_code)
        self.assertEqual(1, connection.chunks.closed)

    async def test_another_error_response_that_is_not_json(self):
        connection = FakeConnection(status=502, headers={"Content-Type": "text/html"}, chunks=FakeChunks([b"Bad Gateway"]))
        with self.assertRaises(CommunicationException) as context:
            await create_communicator(connection).get("/v1/ping", None, None, Body, None)
        self.assertNotIsInstance(context.exception, NotFoundException)
        self.assertEqual(502, context.exception.cause.status_code)

    async def test_an_error_response_without_a_body_is_a_response_exception_whatever_its_content_type(self):
        # there is nothing to show of a response without a body, so it is not wrapped as the response of a server that does not speak the API
        for status in (404, 502):
            connection = FakeConnection(status=status, headers={"Content-Type": "text/html"}, chunks=FakeChunks([b""]))
            with self.assertRaises(ResponseException, msg=str(status)) as context:
                await create_communicator(connection).get("/v1/ping", None, None, Body, None)
            self.assertNotIsInstance(context.exception, (CommunicationException, NotFoundException))
            self.assertEqual(status, context.exception.status_code)
            self.assertEqual("", context.exception.body)

    async def test_statuses_outside_the_2xx_range_are_errors(self):
        for status in (100, 199, 300, 304, 399, 400, 401, 403, 404, 409, 429, 500, 503):
            connection = FakeConnection(status=status, chunks=FakeChunks([b"{}"]))
            with self.assertRaises(ResponseException, msg=str(status)) as context:
                await create_communicator(connection).get("/v1/ping", None, None, Body, None)
            self.assertEqual(status, context.exception.status_code)

    async def test_all_statuses_in_the_2xx_range_are_successful(self):
        for status in (200, 201, 202, 204, 299):
            connection = FakeConnection(status=status, chunks=FakeChunks([b"{}"]))
            await create_communicator(connection).get("/v1/ping", None, None, Body, None)

    async def test_a_binary_response_is_returned_open(self):
        connection = FakeConnection(headers={"Content-Type": "application/pdf"}, chunks=FakeChunks([b"%PDF", b"-1.7"]))
        headers, chunks = await create_communicator(connection).get_with_binary_response("/v1/doc", None, None, None)
        self.assertEqual("application/pdf", headers["Content-Type"])
        self.assertIs(connection.chunks, chunks)
        self.assertEqual(0, connection.chunks.closed)
        self.assertEqual([b"%PDF", b"-1.7"], [chunk async for chunk in chunks])

    async def test_binary_responses_for_all_methods(self):
        connection = FakeConnection(chunks=FakeChunks([b"x"]))
        communicator = create_communicator(connection)
        await communicator.delete_with_binary_response("/v1/a", None, None, None)
        await communicator.post_with_binary_response("/v1/b", None, None, Body(), None)
        await communicator.put_with_binary_response("/v1/c", None, None, Body(), None)
        self.assertEqual(["DELETE", "POST", "PUT"], [call[0] for call in connection.calls])

    async def test_a_binary_error_response_is_raised_and_closed(self):
        connection = FakeConnection(status=404, headers={"Content-Type": "text/html"}, chunks=FakeChunks([b"Not Found"]))
        with self.assertRaises(NotFoundException):
            await create_communicator(connection).get_with_binary_response("/v1/doc", None, None, None)
        self.assertEqual(1, connection.chunks.closed)

    async def test_a_binary_json_error_response(self):
        connection = FakeConnection(status=400, chunks=FakeChunks([b'{"errorId": "1"}']))
        with self.assertRaises(ResponseException) as context:
            await create_communicator(connection).get_with_binary_response("/v1/doc", None, None, None)
        self.assertEqual('{"errorId": "1"}', context.exception.body)
        self.assertEqual(1, connection.chunks.closed)

    async def test_cancelling_a_call_closes_the_body(self):
        chunks = HangingChunks()
        connection = FakeConnection(chunks=chunks)
        task = asyncio.ensure_future(create_communicator(connection).get("/v1/ping", None, None, Body, None))
        await asyncio.wait_for(chunks.started.wait(), 5)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(1, chunks.closed)

    async def test_cancelling_a_binary_error_call_closes_the_body(self):
        chunks = HangingChunks()
        connection = FakeConnection(status=500, chunks=chunks)
        task = asyncio.ensure_future(create_communicator(connection).get_with_binary_response("/v1/doc", None, None, None))
        await asyncio.wait_for(chunks.started.wait(), 5)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(1, chunks.closed)

    async def test_concurrent_calls_do_not_mix_up_their_responses(self):
        class EchoConnection(FakeConnection):
            async def get(self, url, request_headers):
                await asyncio.sleep(0.01 * (hash(url.path) % 5))
                body = ('{"value": "%s"}' % url.path).encode("ascii")
                return 200, {"Content-Type": "application/json"}, FakeChunks([body])

        communicator = create_communicator(EchoConnection())
        responses = await asyncio.gather(*[communicator.get("/v1/call%d" % index, None, None, Body, None) for index in range(50)])
        self.assertEqual(["/v1/call%d" % index for index in range(50)], [response.value for response in responses])

    async def test_the_communicator_delegates_logging_and_obfuscation_to_the_connection(self):
        connection = FakeConnection()
        communicator = create_communicator(connection)
        logger, body_obfuscator, header_obfuscator = RecordingLogger(), BodyObfuscator(), HeaderObfuscator()

        communicator.enable_logging(logger)
        communicator.set_body_obfuscator(body_obfuscator)
        communicator.set_header_obfuscator(header_obfuscator)
        self.assertIs(logger, connection.logger)
        self.assertIs(body_obfuscator, connection.body_obfuscator)
        self.assertIs(header_obfuscator, connection.header_obfuscator)
        communicator.disable_logging()
        self.assertIsNone(connection.logger)

    async def test_aclose_closes_the_connection(self):
        connection = FakeConnection()
        communicator = create_communicator(connection)
        await communicator.aclose()
        self.assertEqual(1, connection.closed)

    async def test_async_with_closes_the_connection(self):
        connection = FakeConnection()
        async with create_communicator(connection) as communicator:
            await communicator.get("/v1/ping", None, None, Body, None)
            self.assertEqual(0, connection.closed)
        self.assertEqual(1, connection.closed)

    async def test_async_with_closes_the_connection_after_an_error(self):
        connection = FakeConnection(status=500)
        with self.assertRaises(ResponseException):
            async with create_communicator(connection) as communicator:
                await communicator.get("/v1/ping", None, None, Body, None)
        self.assertEqual(1, connection.closed)


if __name__ == '__main__':
    unittest.main()
