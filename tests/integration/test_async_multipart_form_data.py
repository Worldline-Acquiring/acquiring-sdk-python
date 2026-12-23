"""
These tests verify the multipart/form-data requests that the asynchronous SDK puts on the wire, using a local mock server.
They are the counterpart of the tests in test_multipart_form_data, which use the synchronous SDK, and use the same mock server.
"""
import io
import json
import tempfile
import unittest
from typing import Dict, List, Optional
from urllib.parse import ParseResult

from tests.integration.test_multipart_form_data import (AUTHORIZATION, EchoResponse, MockHttpServer, MockResponse,
                                                        MultipartFormDataObjectWrapper, MultipartPart,
                                                        create_file_and_value_multipart, parse_multipart)

from worldline.acquiring.sdk.aio.async_communicator import AsyncCommunicator
from worldline.acquiring.sdk.aio.authentication.async_authenticator import AsyncAuthenticator
from worldline.acquiring.sdk.aio.communication.async_default_connection import AsyncDefaultConnection
from worldline.acquiring.sdk.communication.metadata_provider import MetadataProvider
from worldline.acquiring.sdk.communication.multipart_form_data_object import MultipartFormDataObject
from worldline.acquiring.sdk.communication.request_header import RequestHeader
from worldline.acquiring.sdk.communication.response_exception import ResponseException
from worldline.acquiring.sdk.domain.uploadable_file import UploadableFile
from worldline.acquiring.sdk.json.default_marshaller import DefaultMarshaller


class AsyncMultipartFormDataTest(unittest.IsolatedAsyncioTestCase):
    """Test multipart/form-data uploads"""

    async def asyncSetUp(self):
        self.server = MockHttpServer()
        self.server.start()
        self.addCleanup(self.server.stop)

        connection = AsyncDefaultConnection(5, 10)
        self.communicator = AsyncCommunicator(self.server.url, connection, StubAsyncAuthenticator(), MetadataProvider('Worldline'),
                                              DefaultMarshaller.instance())
        self.addAsyncCleanup(self.communicator.aclose)

    async def test_multipart_form_data_upload_post_multipart_form_data_object_with_response(self):
        """Test a multipart/form-data POST upload with a response"""
        multipart = create_file_and_value_multipart()

        response = await self.communicator.post('/post', None, None, multipart, EchoResponse, None)

        self.assert_file_and_value_echoed(response.form, response.files)
        self.assert_file_and_value_request('POST', '/post', multipart)

    async def test_multipart_form_data_upload_post_multipart_form_data_request_with_response(self):
        """Test a multipart/form-data POST upload with a response"""
        multipart = create_file_and_value_multipart()

        response = await self.communicator.post('/post', None, None, MultipartFormDataObjectWrapper(multipart), EchoResponse, None)

        self.assert_file_and_value_echoed(response.form, response.files)
        self.assert_file_and_value_request('POST', '/post', multipart)

    async def test_multipart_form_data_upload_post_multipart_form_data_object_with_binary_response(self):
        """Test a multipart/form-data POST upload with a binary response"""
        multipart = create_file_and_value_multipart()

        response = await self.communicator.post_with_binary_response('/post', None, None, multipart, None)

        echo = await read_binary_json_response(response)
        self.assert_file_and_value_echoed(echo['form'], echo['files'])
        self.assert_file_and_value_request('POST', '/post', multipart)

    async def test_multipart_form_data_upload_post_multipart_form_data_request_with_binary_response(self):
        """Test a multipart/form-data POST upload with a binary response"""
        multipart = create_file_and_value_multipart()

        response = await self.communicator.post_with_binary_response('/post', None, None, MultipartFormDataObjectWrapper(multipart), None)

        echo = await read_binary_json_response(response)
        self.assert_file_and_value_echoed(echo['form'], echo['files'])
        self.assert_file_and_value_request('POST', '/post', multipart)

    async def test_multipart_form_data_upload_put_multipart_form_data_object_with_response(self):
        """Test a multipart/form-data PUT upload with a response"""
        multipart = create_file_and_value_multipart()

        response = await self.communicator.put('/put', None, None, multipart, EchoResponse, None)

        self.assert_file_and_value_echoed(response.form, response.files)
        self.assert_file_and_value_request('PUT', '/put', multipart)

    async def test_multipart_form_data_upload_put_multipart_form_data_request_with_response(self):
        """Test a multipart/form-data PUT upload with a response"""
        multipart = create_file_and_value_multipart()

        response = await self.communicator.put('/put', None, None, MultipartFormDataObjectWrapper(multipart), EchoResponse, None)

        self.assert_file_and_value_echoed(response.form, response.files)
        self.assert_file_and_value_request('PUT', '/put', multipart)

    async def test_multipart_form_data_upload_put_multipart_form_data_object_with_binary_response(self):
        """Test a multipart/form-data PUT upload with a binary response"""
        multipart = create_file_and_value_multipart()

        response = await self.communicator.put_with_binary_response('/put', None, None, multipart, None)

        echo = await read_binary_json_response(response)
        self.assert_file_and_value_echoed(echo['form'], echo['files'])
        self.assert_file_and_value_request('PUT', '/put', multipart)

    async def test_multipart_form_data_upload_put_multipart_form_data_request_with_binary_response(self):
        """Test a multipart/form-data PUT upload with a binary response"""
        multipart = create_file_and_value_multipart()

        response = await self.communicator.put_with_binary_response('/put', None, None, MultipartFormDataObjectWrapper(multipart), None)

        echo = await read_binary_json_response(response)
        self.assert_file_and_value_echoed(echo['form'], echo['files'])
        self.assert_file_and_value_request('PUT', '/put', multipart)

    async def test_multipart_form_data_upload_two_files(self):
        multipart = MultipartFormDataObject()
        multipart.add_file('firstFile', UploadableFile('first.txt', 'firstContent', 'text/plain'))
        multipart.add_file('secondFile', UploadableFile('second.txt', 'secondContent', 'text/plain'))

        parts = await self.post_and_take_parts(multipart)

        self.assertEqual(2, len(parts))
        self.assert_file_part(parts, 'firstFile', 'first.txt', 'text/plain', b'firstContent')
        self.assert_file_part(parts, 'secondFile', 'second.txt', 'text/plain', b'secondContent')

    async def test_multipart_form_data_upload_three_files_with_different_types(self):
        multipart = MultipartFormDataObject()
        multipart.add_file('textFile', UploadableFile('file.txt', 'text', 'text/plain'))
        multipart.add_file('jsonFile', UploadableFile('file.json', '{"key": "json"}', 'application/json'))
        multipart.add_file('xmlFile', UploadableFile('file.xml', '<key>xml</key>', 'application/xml'))

        parts = await self.post_and_take_parts(multipart)

        self.assertEqual(3, len(parts))
        self.assert_file_part(parts, 'textFile', 'file.txt', 'text/plain', b'text')
        self.assert_file_part(parts, 'jsonFile', 'file.json', 'application/json', b'{"key": "json"}')
        self.assert_file_part(parts, 'xmlFile', 'file.xml', 'application/xml', b'<key>xml</key>')

    async def test_multipart_form_data_upload_two_values(self):
        multipart = MultipartFormDataObject()
        multipart.add_value('firstKey', 'firstValue')
        multipart.add_value('secondKey', 'secondValue')

        parts = await self.post_and_take_parts(multipart)

        self.assertEqual(2, len(parts))
        self.assert_value_part(parts, 'firstKey', 'firstValue')
        self.assert_value_part(parts, 'secondKey', 'secondValue')

    async def test_multipart_form_data_upload_three_values(self):
        multipart = MultipartFormDataObject()
        multipart.add_value('name', 'John')
        multipart.add_value('age', '30')
        multipart.add_value('city', 'NYC')

        parts = await self.post_and_take_parts(multipart)

        self.assertEqual(3, len(parts))
        self.assert_value_part(parts, 'name', 'John')
        self.assert_value_part(parts, 'age', '30')
        self.assert_value_part(parts, 'city', 'NYC')

    async def test_multipart_form_data_upload_non_ascii_value(self):
        multipart = MultipartFormDataObject()
        multipart.add_value('greeting', 'Hello, Šđčćž €')

        parts = await self.post_and_take_parts(multipart)

        self.assertEqual(1, len(parts))
        self.assert_value_part(parts, 'greeting', 'Hello, Šđčćž €')

    async def test_multipart_form_data_upload_single_file_without_values(self):
        multipart = MultipartFormDataObject()
        multipart.add_file('document', UploadableFile('doc.pdf', 'doc content', 'application/pdf'))

        parts = await self.post_and_take_parts(multipart)

        self.assertEqual(1, len(parts))
        self.assert_file_part(parts, 'document', 'doc.pdf', 'application/pdf', b'doc content')

    async def test_multipart_form_data_upload_single_value_without_files(self):
        multipart = MultipartFormDataObject()
        multipart.add_value('message', 'Hello')

        parts = await self.post_and_take_parts(multipart)

        self.assertEqual(1, len(parts))
        self.assert_value_part(parts, 'message', 'Hello')

    async def test_multipart_form_data_upload_content_types(self):
        for parameter_name, file_name, content_type, content in [
            ('pdf', 'document.pdf', 'application/pdf', 'pdf content'),
            ('image', 'photo.jpg', 'image/jpeg', 'image content'),
            ('data', 'data.json', 'application/json', '{"key": "value"}'),
        ]:
            with self.subTest(parameter_name=parameter_name):
                multipart = MultipartFormDataObject()
                multipart.add_file(parameter_name, UploadableFile(file_name, content, content_type))

                parts = await self.post_and_take_parts(multipart)

                self.assertEqual(1, len(parts))
                self.assert_file_part(parts, parameter_name, file_name, content_type, content.encode('utf-8'))

    async def test_multipart_form_data_upload_binary_file(self):
        content = bytes(i % 256 for i in range(64 * 1024))
        multipart = MultipartFormDataObject()
        multipart.add_file('binary', UploadableFile('data.bin', io.BytesIO(content), 'application/octet-stream'))

        parts = await self.post_and_take_parts(multipart)

        self.assertEqual(1, len(parts))
        self.assert_file_part(parts, 'binary', 'data.bin', 'application/octet-stream', content)

    async def test_multipart_form_data_upload_file_on_disk(self):
        """A file object that is not in memory is read in a thread, so the event loop is not blocked while it is read"""
        content = bytes(i % 256 for i in range(64 * 1024))
        with tempfile.TemporaryFile() as file:
            file.write(content)
            file.seek(0)
            multipart = MultipartFormDataObject()
            multipart.add_file('binary', UploadableFile('data.bin', file, 'application/octet-stream'))

            parts = await self.post_and_take_parts(multipart)

        self.assertEqual(1, len(parts))
        self.assert_file_part(parts, 'binary', 'data.bin', 'application/octet-stream', content)

    async def test_multipart_form_data_upload_json_error_response(self):
        error_body = '{"status": 400, "title": "Bad Request"}'
        self.server.enqueue(MockResponse(400, 'application/json', error_body))

        multipart = MultipartFormDataObject()
        multipart.add_file('file', UploadableFile('file.txt', 'file-content', 'text/plain'))

        with self.assertRaises(ResponseException) as context:
            await self.communicator.post('/post', None, None, multipart, EchoResponse, None)

        self.assertEqual(400, context.exception.status_code)
        self.assertEqual(error_body, context.exception.body)

        parts = self.take_multipart_request('POST', '/post', multipart)
        self.assertEqual(1, len(parts))
        self.assert_file_part(parts, 'file', 'file.txt', 'text/plain', b'file-content')

    async def post_and_take_parts(self, multipart: MultipartFormDataObject) -> Dict[str, MultipartPart]:
        response = await self.communicator.post('/post', None, None, multipart, EchoResponse, None)
        self.assertIsNotNone(response)
        return self.take_multipart_request('POST', '/post', multipart)

    def take_multipart_request(self, expected_method: str, expected_path: str,
                               multipart: MultipartFormDataObject) -> Dict[str, MultipartPart]:
        """Verifies the request line and headers of the received multipart/form-data request, and returns its parts keyed by name"""
        request = self.server.take_request()
        self.assertIsNotNone(request, 'no request was received by the mock server')
        self.assertEqual(expected_method, request.method)
        self.assertEqual(expected_path, request.path)
        self.assertEqual(AUTHORIZATION, request.headers.get('Authorization'))
        self.assertEqual(multipart.content_type, request.headers.get('Content-Type'))
        return parse_multipart(request)

    def assert_file_and_value_echoed(self, form: Dict[str, str], files: Dict[str, str]):
        self.assertEqual({'value': 'Hello World'}, form)
        self.assertEqual({'file': 'file-content'}, files)

    def assert_file_and_value_request(self, expected_method: str, expected_path: str, multipart: MultipartFormDataObject):
        parts = self.take_multipart_request(expected_method, expected_path, multipart)
        self.assertEqual(2, len(parts))
        self.assert_file_part(parts, 'file', 'file.txt', 'text/plain', b'file-content')
        self.assert_value_part(parts, 'value', 'Hello World')

    def assert_file_part(self, parts: Dict[str, MultipartPart], name: str, file_name: str, content_type: str, content: bytes):
        self.assertIn(name, parts)
        part = parts[name]
        self.assertEqual(file_name, part.file_name)
        self.assertEqual(content_type, part.headers.get('content-type'))
        self.assertEqual(content, part.content)

    def assert_value_part(self, parts: Dict[str, MultipartPart], name: str, value: str):
        self.assertIn(name, parts)
        part = parts[name]
        self.assertIsNone(part.file_name, 'value part should not have a filename')
        self.assertEqual(value, part.content.decode('utf-8'))


async def read_binary_json_response(response) -> dict:
    headers, chunks = response
    data = b''
    async with chunks:
        async for chunk in chunks:
            data += chunk
    return json.loads(data.decode('utf-8'))


class StubAsyncAuthenticator(AsyncAuthenticator):
    async def get_authorization(self, http_method: str, resource_uri: ParseResult,
                                request_headers: Optional[List[RequestHeader]]) -> str:
        return AUTHORIZATION


if __name__ == '__main__':
    unittest.main()
