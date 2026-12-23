import json
import re
import time
import unittest
from typing import List

from tests.unit.async_test_utils import (AsyncTestCase, MockResponse, RecordingLogger, create_async_communicator,
                                         json_response, serve)

import httpx  # after the helpers: without httpx, importing them skips this module

from worldline.acquiring.sdk.communication.communication_exception import CommunicationException
from worldline.acquiring.sdk.communication.not_found_exception import NotFoundException
from worldline.acquiring.sdk.communication.param_request import ParamRequest
from worldline.acquiring.sdk.communication.request_param import RequestParam
from worldline.acquiring.sdk.communication.response_exception import ResponseException
from worldline.acquiring.sdk.domain.data_object import DataObject
from worldline.acquiring.sdk.log.obfuscation_rule import obfuscate_with_fixed_length
from worldline.acquiring.sdk.log.header_obfuscator import HeaderObfuscator

GET_RESPONSE = '{"result": "OK", "convertedAmount": 1180}'
CREATED_RESPONSE = '{"payment": {"id": "000000123410000595980000100001", "status": "CREATED"}}'
BAD_REQUEST_RESPONSE = '{"errorId": "1", "errors": [{"code": "50001111", "message": "Invalid value"}]}'
UNKNOWN_SERVER_ERROR_RESPONSE = '{"errorId": "2", "errors": [{"code": "9999", "message": "Unknown error"}]}'
NOT_FOUND_RESPONSE = "Not Found"
LOCATION = "http://localhost/v1/created/000000123410000595980000100001"


class AsyncDefaultConnectionLoggerTest(AsyncTestCase):
    """Tests that services can operate through AsyncDefaultConnection and that their network traffic is appropriately logged,
    in the same way as DefaultConnection does it
    """

    async def test_get_without_query_params(self):
        logger = RecordingLogger()
        with serve(json_response(GET_RESPONSE)) as server:
            async with create_async_communicator(server.address) as communicator:
                communicator.enable_logging(logger)
                response = await communicator.get('/v1/get', None, None, GenericObject, None)

        self.assertEqual('OK', response.content['result'])
        self.assertEqual("/v1/get", server.requests[0].path)
        self.assertLogsRequestAndResponse(logger, "get_without_query_params")

    async def test_get_with_query_params(self):
        logger = RecordingLogger()
        query_params = TestParamRequest([
            RequestParam("source", "EUR"),
            RequestParam("target", "USD"),
            RequestParam("amount", "1000"),
        ])
        with serve(json_response(GET_RESPONSE)) as server:
            async with create_async_communicator(server.address) as communicator:
                communicator.enable_logging(logger)
                response = await communicator.get('/v1/get', None, query_params, GenericObject, None)

        self.assertIsNotNone(response.content['convertedAmount'])
        self.assertEqual("/v1/get?source=EUR&target=USD&amount=1000", server.requests[0].path)
        self.assertLogsRequestAndResponse(logger, "get_with_query_params")

    async def test_delete_with_void_response(self):
        logger = RecordingLogger()
        with serve(MockResponse(status=204, headers=())) as server:
            async with create_async_communicator(server.address) as communicator:
                communicator.enable_logging(logger)
                await communicator.delete('/v1/void', None, None, None, None)

        self.assertEqual("/v1/void", server.requests[0].path)
        self.assertLogsRequestAndResponse(logger, "delete_with_void_response")

    async def test_post_with_created_response(self):
        logger = RecordingLogger()
        request = create_post_request()
        handler = MockResponse(status=201, headers=(("content-Type", "application/json"), ("Location", LOCATION)), body=CREATED_RESPONSE)
        with serve(handler) as server:
            async with create_async_communicator(server.address) as communicator:
                communicator.enable_logging(logger)
                response = await communicator.post('/v1/created', None, None, request, GenericObject, None)

        self.assertIsNotNone(response.content['payment']['id'])
        self.assertEqual("/v1/created", server.requests[0].path)
        self.assertLogsRequestAndResponse(logger, "post_with_created_response")

    async def test_post_with_bad_request_response(self):
        logger = RecordingLogger()
        request = create_post_request()
        with serve(json_response(BAD_REQUEST_RESPONSE, status=400)) as server:
            async with create_async_communicator(server.address) as communicator:
                communicator.enable_logging(logger)
                with self.assertRaises(ResponseException):
                    await communicator.post('/v1/bad-request', None, None, request, GenericObject, None)

        self.assertEqual("/v1/bad-request", server.requests[0].path)
        self.assertLogsRequestAndResponse(logger, "post_with_bad_request_response")

    async def test_logging_unknown_server_error(self):
        logger = RecordingLogger()
        with serve(json_response(UNKNOWN_SERVER_ERROR_RESPONSE, status=500)) as server:
            async with create_async_communicator(server.address) as communicator:
                communicator.enable_logging(logger)
                with self.assertRaises(ResponseException):
                    await communicator.get('/v1/get', None, None, GenericObject, None)

        self.assertLogsRequestAndResponse(logger, "get_without_query_params", "unknown_server_error")

    async def test_non_json(self):
        logger = RecordingLogger()
        handler = MockResponse(status=404, headers=(("Content-Type", "text/html"),), body=NOT_FOUND_RESPONSE)
        with serve(handler) as server:
            async with create_async_communicator(server.address, socket_timeout=5) as communicator:
                communicator.enable_logging(logger)
                with self.assertRaises(NotFoundException):
                    await communicator.get('/v1/get', None, None, GenericObject, None)

        self.assertLogsRequestAndResponse(logger, "get_without_query_params", "not_found")

    async def test_read_timeout(self):
        """Test that if an exception is thrown before the response is logged due to a timeout, it is logged"""
        logger = RecordingLogger()
        with serve(MockResponse(status=404, headers=(("Content-Type", "text/html"),), body=NOT_FOUND_RESPONSE, delay=0.5)) as server:
            async with create_async_communicator(server.address, socket_timeout=0.05) as communicator:
                communicator.enable_logging(logger)
                with self.assertRaises(CommunicationException):
                    await communicator.get('/v1/get', None, None, GenericObject, None)

        self.assertEqual(2, len(logger.entries))
        request_entry, error_entry = logger.entries
        self.assertIsNotNone(request_entry[0])
        self.assertIsNone(request_entry[1])
        self.assertIsNotNone(error_entry[0])
        self.assertIsNotNone(error_entry[1])
        self.assertRequestAndError(request_entry[0], error_entry[0], "get_without_query_params")
        self.assertIsInstance(error_entry[1], httpx.TimeoutException, "logger should have logged a timeout error")

    async def test_log_request_only(self):
        """Test that a request can be logged separately by disabling log between request and response"""
        logger = RecordingLogger()
        holder = []

        def disable_logging_response(request):
            holder[0].disable_logging()
            return json_response(GET_RESPONSE)

        with serve(disable_logging_response) as server:
            async with create_async_communicator(server.address) as communicator:
                holder.append(communicator)
                communicator.enable_logging(logger)
                response = await communicator.get('/v1/get', None, None, GenericObject, None)

        self.assertEqual("OK", response.content['result'])
        self.assertEqual(1, len(logger.entries))
        request_entry = logger.entries[0]
        self.assertIsNotNone(request_entry[0])
        self.assertIsNone(request_entry[1], "Error '{}' logged that should not have been thrown".format(request_entry[1]))
        self.assertRequest(request_entry[0], "get_without_query_params")

    async def test_log_response_only(self):
        """Test that a response can be logged separately by enabling log between request and response"""
        logger = RecordingLogger()
        holder = []

        def enable_logging_response(request):
            holder[0].enable_logging(logger)
            return json_response(GET_RESPONSE)

        with serve(enable_logging_response) as server:
            async with create_async_communicator(server.address) as communicator:
                holder.append(communicator)
                response = await communicator.get('/v1/get', None, None, GenericObject, None)

        self.assertEqual("OK", response.content['result'])
        self.assertEqual(1, len(logger.entries))
        response_entry = logger.entries[0]
        self.assertIsNotNone(response_entry[0])
        self.assertIsNone(response_entry[1], "Error '{}' logged that should not have been thrown".format(response_entry[1]))
        self.assertResponse(response_entry[0], "get_without_query_params")

    async def test_log_error_only(self):
        """Test that an error can be logged separately by enabling log between request and response"""
        logger = RecordingLogger()
        holder = []

        def enable_logging_late_response(request):  # enables the log of the communicator and waits for a timeout before responding
            holder[0].enable_logging(logger)
            return MockResponse(status=404, headers=(("Content-Type", "text/html"),), body=NOT_FOUND_RESPONSE, delay=0.5)

        with serve(enable_logging_late_response) as server:
            async with create_async_communicator(server.address, socket_timeout=0.05) as communicator:
                holder.append(communicator)
                with self.assertRaises(CommunicationException):
                    await communicator.get('/v1/get', None, None, GenericObject, None)

        self.assertEqual("/v1/get", server.requests[0].path)
        self.assertEqual(1, len(logger.entries))
        error_entry = logger.entries[0]
        self.assertIsNotNone(error_entry[0])
        self.assertIsNotNone(error_entry[1])
        self.assertError(error_entry[0])
        self.assertIsInstance(error_entry[1], httpx.TimeoutException,
                              "logger should have logged a timeout error, logged {} instead".format(error_entry[1]))

    async def test_nothing_is_logged_without_a_logger(self):
        with serve(json_response(GET_RESPONSE)) as server:
            async with create_async_communicator(server.address) as communicator:
                logger = RecordingLogger()
                communicator.enable_logging(logger)
                communicator.disable_logging()
                response = await communicator.get('/v1/get', None, None, GenericObject, None)

        self.assertEqual('OK', response.content['result'])
        self.assertEqual([], logger.entries)

    async def test_non_ascii_bodies_are_logged(self):
        logger = RecordingLogger()
        with serve(json_response('{"comment": "Schröder รถ"}')) as server:
            async with create_async_communicator(server.address) as communicator:
                communicator.enable_logging(logger)
                await communicator.post('/v1/created', None, None, {"comment": "Schröder รถ"}, GenericObject, None)

        request_message, response_message = logger.entries[0][0], logger.entries[1][0]
        self.assertEqual("Schröder รถ", json.loads(request_message.body)["comment"])
        self.assertIn("Schröder รถ", response_message.body)

    async def test_a_binary_response_is_logged_without_its_content(self):
        logger = RecordingLogger()
        content = bytes(range(256)) * 4
        with serve(MockResponse(headers=(("Content-Type", "application/pdf"),), body=content)) as server:
            async with create_async_communicator(server.address) as communicator:
                communicator.enable_logging(logger)
                headers, chunks = await communicator.get_with_binary_response('/v1/binary', None, None, None)
                received = b""
                async for chunk in chunks:
                    received += chunk

        self.assertEqual(content, received)
        self.assertEqual("application/pdf", headers["Content-Type"])
        self.assertEqual(2, len(logger.entries))
        response_message = logger.entries[1][0]
        self.assertEqual(200, response_message.get_status_code())
        self.assertEqual("<binary content>", response_message.body)
        self.assertEqual("application/pdf", response_message.content_type)

    async def test_the_obfuscators_are_used(self):
        logger = RecordingLogger()
        with serve(MockResponse(headers=(("Content-Type", "application/json"), ("X-Secret", "secret")), body="{}")) as server:
            async with create_async_communicator(server.address) as communicator:
                communicator.enable_logging(logger)
                communicator.set_header_obfuscator(HeaderObfuscator({"x-secret": obfuscate_with_fixed_length(3)}))
                await communicator.get('/v1/get', None, None, GenericObject, None)

        request_headers = dict((name.lower(), value) for name, value in logger.entries[0][0].get_header_list())
        response_headers = dict((name.lower(), value) for name, value in logger.entries[1][0].get_header_list())
        self.assertEqual('"********"', request_headers["authorization"])
        self.assertEqual('"***"', response_headers["x-secret"])

    def assertLogsRequestAndResponse(self, logger, request_scenario, response_scenario=None):
        """Assert that the logs of the logger contain both request and response and no errors,
        then check that the request and response match the scenarios"""
        if response_scenario is None:
            response_scenario = request_scenario
        self.assertEqual(2, len(logger.entries))
        request_entry, response_entry = logger.entries
        self.assertIsNotNone(request_entry[0])
        self.assertIsNone(request_entry[1], "Error '{}' logged that should not have been thrown".format(request_entry[1]))
        self.assertIsNotNone(response_entry[0])
        self.assertIsNone(response_entry[1], "Error '{}' logged that should not have been thrown".format(response_entry[1]))
        request_id = self.assertRequest(request_entry[0], request_scenario)
        self.assertResponse(response_entry[0], response_scenario, request_id)

    def assertRequestAndError(self, request_message, error_message, scenario):
        request_id = self.assertRequest(request_message, scenario)
        self.assertError(error_message, request_id)

    def assertRequest(self, request_message, scenario):
        """Assert that the request message is as the scenario expects, and return its request id"""
        request = request_message
        self.assertTrue(request.request_id)
        expected_method, expected_uri, has_body = REQUESTS[scenario]
        self.assertEqual(expected_method, request.method)
        self.assertEqual(expected_uri, request.uri)
        headers = request.get_header_list()
        self.assertHeaderIn(('Authorization', '"********"'), headers)
        self.assertTrue(len([header for header in headers if header[0] == 'Date']))
        self.assertTrue(len([header for header in headers if header[0] == 'X-WL-ServerMetaInfo']))
        self.assertFalse([header for header in headers if header[0].lower() == 'host'])
        if has_body:
            self.assertHeaderIn(('Content-Type', '"application/json"'), headers)
            self.assertEqual('application/json', request.content_type)
            self.assertIsNotNone(request.body)
            self.assertTrue(len(request.body))
        else:
            self.assertIsNone(request.body)
        match = re.match(r"^Outgoing request \(requestId='([-a-zA-Z0-9]+)'\):", request.get_message())
        self.assertIsNotNone(match, "request message '{}' has an unexpected format".format(request.get_message()))
        self.assertEqual(request.request_id, match.group(1))
        return request.request_id

    def assertResponse(self, response_message, scenario, request_id=None):
        """Assert that the response message is as the scenario expects"""
        response = response_message
        status, content_type, has_body, extra_headers = RESPONSES[scenario]
        self.assertIsNotNone(response.get_duration())
        self.assertEqual(status, response.get_status_code())
        self.assertEqual(content_type, response.content_type)
        headers = response.get_header_list()
        self.assertTrue(len([header for header in headers if header[0] == 'Date']))
        for header in extra_headers:
            self.assertHeaderIn(header, headers)
        if content_type is not None:
            self.assertHeaderIn(('Content-Type', '"' + content_type + '"'), headers)
        if has_body is False:
            self.assertIsNone(response.body)
        else:
            self.assertIsNotNone(response.body)
            self.assertTrue(len(response.body))
            if has_body is not True:
                self.assertEqual(has_body, response.body)
        if request_id is not None:
            self.assertEqual(request_id, response.request_id)
        match = re.match(r"^Incoming response \(requestId='([-a-zA-Z0-9]+)', \d+ ms\):", response.get_message())
        self.assertIsNotNone(match, "response message '{}' has an unexpected format".format(response.get_message()))
        self.assertEqual(response.request_id, match.group(1))

    def assertError(self, error_message, request_id=None):
        match = re.match(r"^Error occurred for outgoing request \(requestId='([-a-zA-Z0-9]+)', \d+ s\)", error_message)
        if match is None:
            raise AssertionError("error message '" + error_message + "' has an unexpected format")
        if request_id is not None:
            self.assertEqual(request_id, match.group(1),
                             "request_id '{0}' does not match error_id '{1}'".format(request_id, match.group(1)))

    def assertHeaderIn(self, _tuple, _list):
        self.assertIn((_tuple[0].lower(), _tuple[1]), list(map((lambda el: (el[0].lower(), el[1])), _list)))


# what is expected of the log messages of a scenario: (method, uri, has a body)
REQUESTS = {
    "get_without_query_params": ("GET", "/v1/get", False),
    "get_with_query_params": ("GET", "/v1/get?source=EUR&target=USD&amount=1000", False),
    "delete_with_void_response": ("DELETE", "/v1/void", False),
    "post_with_created_response": ("POST", "/v1/created", True),
    "post_with_bad_request_response": ("POST", "/v1/bad-request", True),
}

# what is expected of the log messages of a scenario: (status, content type, has a body: True, False or the body, headers)
RESPONSES = {
    "get_without_query_params": (200, "application/json", True, []),
    "get_with_query_params": (200, "application/json", True, []),
    "delete_with_void_response": (204, None, False, []),
    "post_with_created_response": (201, "application/json", True, [('Location', '"' + LOCATION + '"')]),
    "post_with_bad_request_response": (400, "application/json", True, []),
    "unknown_server_error": (500, "application/json", True, []),
    "not_found": (404, "text/html", NOT_FOUND_RESPONSE, []),
}


def create_post_request():
    """Creates a commonly used request for testing"""
    return {'card': {'cardSecurityCode': '123', 'cardNumber': '1234567890123456', 'expiryDate': '122024'}}


class GenericObject(DataObject):
    content: dict = {}

    def to_dictionary(self) -> dict:
        return self.content

    def from_dictionary(self, dictionary: dict) -> 'DataObject':
        self.content = dictionary
        return self


class TestParamRequest(ParamRequest):

    def __init__(self, params: List[RequestParam]):
        self.params = params

    def to_request_parameters(self) -> List[RequestParam]:
        return self.params


if __name__ == '__main__':
    unittest.main()
