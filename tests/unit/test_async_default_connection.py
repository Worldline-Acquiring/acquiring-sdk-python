import asyncio
import base64
import email
import io
import os
import socket
import ssl
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import httpx

from tests.unit.async_test_utils import AsyncTestCase, MockResponse, json_response, read_all, serve, wait_until

from worldline.acquiring.sdk.aio.communication.async_default_connection import AsyncDefaultConnection
from worldline.acquiring.sdk.communication.communication_exception import CommunicationException
from worldline.acquiring.sdk.communication.multipart_form_data_object import MultipartFormDataObject
from worldline.acquiring.sdk.communication.request_header import RequestHeader
from worldline.acquiring.sdk.communicator_configuration import CommunicatorConfiguration
from worldline.acquiring.sdk.domain.uploadable_file import UploadableFile
from worldline.acquiring.sdk.proxy_configuration import ProxyConfiguration


def unused_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def parse_multipart(content_type: str, body: bytes):
    """The parts of a multipart body as a list of (name, file name, content type, content)"""
    message = email.message_from_bytes(b"Content-Type: " + content_type.encode("ascii") + b"\r\n\r\n" + body)
    assert message.is_multipart(), "the body is not multipart"
    parts = []
    for part in message.get_payload():
        parts.append((part.get_param("name", header="content-disposition"),
                      part.get_filename(),
                      part.get("Content-Type"),
                      part.get_payload(decode=True)))
    return parts


class AsyncDefaultConnectionTest(AsyncTestCase):
    """Tests that AsyncDefaultConnection sends requests and returns responses as the synchronous DefaultConnection does"""

    async def test_timeouts_and_max_connections(self):
        connection = AsyncDefaultConnection(connect_timeout=1.5, socket_timeout=2.5, max_connections=7)
        self.assertEqual(1.5, connection.connect_timeout)
        self.assertEqual(2.5, connection.socket_timeout)
        self.assertEqual(7, connection.max_connections)

    async def test_default_max_connections(self):
        connection = AsyncDefaultConnection(connect_timeout=1, socket_timeout=1)
        self.assertEqual(CommunicatorConfiguration.DEFAULT_MAX_CONNECTIONS, connection.max_connections)

    async def test_negative_timeouts_mean_no_timeout(self):
        connection = AsyncDefaultConnection(connect_timeout=-1, socket_timeout=-1)
        self.assertIsNone(connection.connect_timeout)
        self.assertIsNone(connection.socket_timeout)

    async def test_get(self):
        with serve(json_response('{"result": "OK"}')) as server:
            async with AsyncDefaultConnection(5, 5) as connection:
                status, headers, chunks = await connection.get(server.address + "/v1/get?source=EUR&target=USD",
                                                               [RequestHeader("X-Test", "value"), RequestHeader("X-Skipped", None)])
                body = await read_all(chunks)

        self.assertEqual(200, status)
        self.assertEqual(b'{"result": "OK"}', body)
        self.assertEqual("application/json", headers["Content-Type"])
        self.assertEqual("application/json", headers["content-type"])
        self.assertIn("CONTENT-TYPE", headers)
        self.assertIn("Content-Type", list(headers))
        self.assertEqual(1, len(server.requests))
        request = server.requests[0]
        self.assertEqual("GET", request.method)
        self.assertEqual("/v1/get?source=EUR&target=USD", request.path)
        self.assertEqual("value", request.headers["x-test"])
        self.assertNotIn("x-skipped", request.headers)
        self.assertEqual(b"", request.body)

    async def test_accepts_a_parsed_url_and_headers_as_a_dictionary(self):
        with serve(json_response("{}")) as server:
            async with AsyncDefaultConnection(5, 5) as connection:
                status, _, chunks = await connection.get(urlparse(server.address + "/v1/get"), {"X-Test": "value", "X-Skipped": None})
                await read_all(chunks)

        self.assertEqual(200, status)
        self.assertEqual("value", server.requests[0].headers["x-test"])
        self.assertNotIn("x-skipped", server.requests[0].headers)

    async def test_delete(self):
        with serve(MockResponse(status=204, headers=())) as server:
            async with AsyncDefaultConnection(5, 5) as connection:
                status, headers, chunks = await connection.delete(server.address + "/v1/void", None)
                body = await read_all(chunks)

        self.assertEqual(204, status)
        self.assertEqual(b"", body)
        self.assertEqual("DELETE", server.requests[0].method)
        self.assertEqual("/v1/void", server.requests[0].path)

    async def test_post_and_put_send_the_body_as_utf8(self):
        with serve(json_response("{}", status=201)) as server:
            async with AsyncDefaultConnection(5, 5) as connection:
                for send in (connection.post, connection.put):
                    status, _, chunks = await send(server.address + "/v1/created",
                                                   [RequestHeader("Content-Type", "application/json")], '{"name": "Zoë"}')
                    await read_all(chunks)
                    self.assertEqual(201, status)

        self.assertEqual(["POST", "PUT"], [request.method for request in server.requests])
        for request in server.requests:
            self.assertEqual('{"name": "Zoë"}'.encode("utf-8"), request.body)
            self.assertEqual("application/json", request.headers["content-type"])

    async def test_post_without_body(self):
        with serve(json_response("{}")) as server:
            async with AsyncDefaultConnection(5, 5) as connection:
                _, _, chunks = await connection.post(server.address + "/v1/post", None, None)
                await read_all(chunks)

        self.assertEqual(b"", server.requests[0].body)

    async def test_error_statuses_are_returned_and_not_raised(self):
        with serve(json_response('{"errorId": "1"}', status=400)) as server:
            async with AsyncDefaultConnection(5, 5) as connection:
                status, _, chunks = await connection.get(server.address + "/v1/get", None)
                body = await read_all(chunks)

        self.assertEqual(400, status)
        self.assertEqual(b'{"errorId": "1"}', body)

    async def test_redirects_are_not_followed(self):
        with serve(MockResponse(status=302, headers=(("Location", "/v1/elsewhere"),))) as server:
            async with AsyncDefaultConnection(5, 5) as connection:
                status, headers, chunks = await connection.get(server.address + "/v1/get", None)
                await read_all(chunks)

        self.assertEqual(302, status)
        self.assertEqual("/v1/elsewhere", headers["Location"])
        self.assertEqual(1, len(server.requests))

    async def test_headers_that_occur_more_than_once_are_joined(self):
        with serve(MockResponse(headers=(("X-Twice", "a"), ("x-twice", "b"), ("Content-Type", "text/plain")), body="x")) as server:
            async with AsyncDefaultConnection(5, 5) as connection:
                _, headers, chunks = await connection.get(server.address + "/v1/get", None)
                await read_all(chunks)

        self.assertEqual("a, b", headers["X-Twice"])
        self.assertEqual(1, [name.lower() for name in headers].count("x-twice"))

    async def test_connection_refused(self):
        async with AsyncDefaultConnection(5, 5) as connection:
            with self.assertRaises(CommunicationException):
                await connection.get("http://127.0.0.1:" + str(unused_port()) + "/v1/get", None)

    async def test_read_timeout(self):
        with serve(MockResponse(delay=1.0)) as server:
            async with AsyncDefaultConnection(5, 0.1) as connection:
                started = time.monotonic()
                with self.assertRaises(CommunicationException):
                    await connection.get(server.address + "/v1/get", None)
                self.assertLess(time.monotonic() - started, 0.9)

    async def test_requests_wait_for_a_free_connection(self):
        """With one connection in the pool, concurrent requests are handled one at a time and none of them fails"""
        with serve(MockResponse(delay=0.02)) as server:
            async with AsyncDefaultConnection(5, 5, max_connections=1) as connection:
                async def call():
                    status, _, chunks = await connection.get(server.address + "/v1/get", None)
                    await read_all(chunks)
                    return status

                statuses = await asyncio.gather(*[call() for _ in range(8)])

        self.assertEqual([200] * 8, statuses)
        self.assertEqual(1, server.max_open_connections)

    async def test_pool_size_limits_the_open_connections(self):
        with serve(MockResponse(delay=0.05)) as server:
            async with AsyncDefaultConnection(5, 5, max_connections=3) as connection:
                async def call():
                    _, _, chunks = await connection.get(server.address + "/v1/get", None)
                    await read_all(chunks)

                await asyncio.gather(*[call() for _ in range(12)])

        self.assertEqual(12, len(server.requests))
        self.assertGreater(server.max_open_connections, 1)
        self.assertLessEqual(server.max_open_connections, 3)

    async def test_connections_are_reused(self):
        with serve(json_response("{}")) as server:
            async with AsyncDefaultConnection(5, 5) as connection:
                for _ in range(3):
                    _, _, chunks = await connection.get(server.address + "/v1/get", None)
                    await read_all(chunks)

        self.assertEqual(3, len(server.requests))
        self.assertEqual(1, server.connections)

    async def test_idle_connections_are_kept_for_a_while(self):
        with serve(json_response("{}")) as server:
            async with AsyncDefaultConnection(5, 5) as connection:
                for _ in range(2):
                    _, _, chunks = await connection.get(server.address + "/v1/get", None)
                    await read_all(chunks)
                    await asyncio.sleep(0.3)

        self.assertEqual(1, server.connections)

    async def test_idle_connections_expire(self):
        with serve(json_response("{}")) as server:
            async with AsyncDefaultConnection(5, 5, keepalive_expiry=0.1) as connection:
                for _ in range(2):
                    _, _, chunks = await connection.get(server.address + "/v1/get", None)
                    await read_all(chunks)
                    await asyncio.sleep(0.3)

        self.assertEqual(2, server.connections)

    async def test_aclose_releases_the_connections(self):
        with serve(json_response("{}")) as server:
            connection = AsyncDefaultConnection(5, 5)
            _, _, chunks = await connection.get(server.address + "/v1/get", None)
            await read_all(chunks)
            self.assertEqual(1, server.open_connections)

            await connection.aclose()
            await connection.aclose()

            for _ in range(100):
                if server.open_connections == 0:
                    break
                await asyncio.sleep(0.02)
            self.assertEqual(0, server.open_connections)

            # closing is final
            with self.assertRaises(RuntimeError):
                await connection.get(server.address + "/v1/get", None)
            self.assertEqual(1, server.connections)

    async def test_aclose_without_use(self):
        connection = AsyncDefaultConnection(5, 5)
        await connection.aclose()

    async def test_the_connection_can_be_used_by_successive_event_loops(self):
        with serve(json_response("{}")) as server:
            connection = AsyncDefaultConnection(5, 5)
            results = []

            async def call():
                # each loop has a pool of its own
                status, _, chunks = await connection.get(server.address + "/v1/get", None)
                await read_all(chunks)
                return status

            def run_in_new_loop():
                results.append(asyncio.run(call()))

            for _ in range(2):
                thread = threading.Thread(target=run_in_new_loop)
                thread.start()
                await asyncio.get_running_loop().run_in_executor(None, thread.join)

            self.assertEqual([200, 200], results)

            # closing is final, in whichever loop it is done
            await connection.aclose()
            with self.assertRaises(RuntimeError):
                await connection.get(server.address + "/v1/get", None)
            self.assertEqual(2, len(server.requests))

    async def test_proxy_without_credentials(self):
        with serve(json_response('{"proxied": true}')) as proxy:
            proxy_configuration = ProxyConfiguration("127.0.0.1", proxy.port)
            async with AsyncDefaultConnection(5, 5, proxy_configuration=proxy_configuration) as connection:
                status, _, chunks = await connection.get("http://target.invalid/v1/get?a=b", None)
                body = await read_all(chunks)

        self.assertEqual(200, status)
        self.assertEqual(b'{"proxied": true}', body)
        self.assertEqual(1, len(proxy.requests))
        self.assertEqual("http://target.invalid/v1/get?a=b", proxy.requests[0].path)
        self.assertEqual("target.invalid", proxy.requests[0].headers["host"])
        self.assertNotIn("proxy-authorization", proxy.requests[0].headers)

    async def test_proxy_with_credentials(self):
        with serve(json_response('{"proxied": true}')) as proxy:
            proxy_configuration = ProxyConfiguration("127.0.0.1", proxy.port, username="user", password="pass")
            async with AsyncDefaultConnection(5, 5, proxy_configuration=proxy_configuration) as connection:
                status, _, chunks = await connection.get("http://target.invalid/v1/get", None)
                await read_all(chunks)

        self.assertEqual(200, status)
        expected = "Basic " + base64.b64encode(b"user:pass").decode("ascii")
        self.assertEqual(expected, proxy.requests[0].headers["proxy-authorization"])

    async def test_nonexistent_proxy(self):
        proxy_configuration = ProxyConfiguration("127.0.0.1", unused_port())
        async with AsyncDefaultConnection(5, 5, proxy_configuration=proxy_configuration) as connection:
            with self.assertRaises(CommunicationException):
                await connection.get("http://target.invalid/v1/get", None)

    async def test_ssl_context(self):
        """The SSL context that is given is the one that is used for HTTPS"""
        used = []

        class RecordingContext(ssl.SSLContext):
            def wrap_bio(self, *args, **kwargs):
                used.append(True)
                return super().wrap_bio(*args, **kwargs)

            def wrap_socket(self, *args, **kwargs):
                used.append(True)
                return super().wrap_socket(*args, **kwargs)

        context = RecordingContext(ssl.PROTOCOL_TLS_CLIENT)
        # the server speaks plain HTTP, so the handshake fails; it has started with the given context
        with serve(json_response("{}")) as server:
            async with AsyncDefaultConnection(5, 5, ssl_context=context) as connection:
                with self.assertRaises(CommunicationException):
                    await connection.get("https://127.0.0.1:" + str(server.port) + "/v1/get", None)

        self.assertTrue(used)

    async def test_multipart_values_and_files(self):
        multipart = MultipartFormDataObject()
        multipart.add_value("name", "Zoë")
        multipart.add_file("bytes", UploadableFile("a.bin", b"\x00\x01\xff", "application/octet-stream"))
        multipart.add_file("text", UploadableFile("b.txt", "Zoë text", "text/plain"))
        multipart.add_file("memory", UploadableFile("c.txt", io.BytesIO(b"in memory"), "text/plain"))
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "d.txt")
            with open(path, "wb") as written:
                written.write(b"on disk")
            with open(path, "rb") as opened:
                multipart.add_file("disk", UploadableFile("d.txt", opened, "text/plain"))

                with serve(json_response("{}")) as server:
                    async with AsyncDefaultConnection(5, 5) as connection:
                        headers = [RequestHeader("Content-Type", multipart.content_type)]
                        status, _, chunks = await connection.post(server.address + "/v1/upload", headers, multipart)
                        await read_all(chunks)

        self.assertEqual(200, status)
        request = server.requests[0]
        self.assertEqual(multipart.content_type, request.headers["content-type"])
        parts = {name: (file_name, content_type, content) for name, file_name, content_type, content in
                 parse_multipart(request.headers["content-type"], request.body)}
        self.assertEqual(["name", "bytes", "text", "memory", "disk"], list(parts))
        self.assertEqual((None, None, "Zoë".encode("utf-8")), parts["name"])
        self.assertEqual(("a.bin", "application/octet-stream", b"\x00\x01\xff"), parts["bytes"])
        self.assertEqual(("b.txt", "text/plain", "Zoë text".encode("utf-8")), parts["text"])
        self.assertEqual(("c.txt", "text/plain", b"in memory"), parts["memory"])
        self.assertEqual(("d.txt", "text/plain", b"on disk"), parts["disk"])

    async def test_multipart_with_only_values_is_not_a_url_encoded_form(self):
        multipart = MultipartFormDataObject()
        multipart.add_value("one", "1")
        multipart.add_value("two", "2")
        with serve(json_response("{}")) as server:
            async with AsyncDefaultConnection(5, 5) as connection:
                _, _, chunks = await connection.post(server.address + "/v1/upload", None, multipart)
                await read_all(chunks)

        request = server.requests[0]
        self.assertEqual(multipart.content_type, request.headers["content-type"])
        parts = parse_multipart(request.headers["content-type"], request.body)
        self.assertEqual([("one", None, None, b"1"), ("two", None, None, b"2")], parts)

    async def test_multipart_without_parts(self):
        multipart = MultipartFormDataObject()
        with serve(json_response("{}")) as server:
            async with AsyncDefaultConnection(5, 5) as connection:
                _, _, chunks = await connection.post(server.address + "/v1/upload", None, multipart)
                await read_all(chunks)

        self.assertEqual(("--" + multipart.boundary + "--\r\n").encode("ascii"), server.requests[0].body)

    async def test_multipart_with_unsupported_content(self):
        multipart = MultipartFormDataObject()
        multipart.add_file("file", UploadableFile("a.txt", 12345, "text/plain"))
        async with AsyncDefaultConnection(5, 5) as connection:
            with self.assertRaises(TypeError):
                await connection.post("http://localhost:1/v1/upload", None, multipart)

    async def test_multipart_content_is_read_without_blocking_the_event_loop(self):
        """A file on disk is read in a thread, so the event loop keeps running while it is read"""
        read_in = []

        class SlowFile(object):
            done = False

            def read(self, size=-1):
                read_in.append(threading.current_thread())
                time.sleep(0.2)
                if self.done:
                    return b""
                self.done = True
                return b"slow"

        multipart = MultipartFormDataObject()
        multipart.add_file("file", UploadableFile("a.txt", SlowFile(), "text/plain"))
        ticks = []

        async def ticker():
            while True:
                ticks.append(time.monotonic())
                await asyncio.sleep(0.01)

        with serve(json_response("{}")) as server:
            async with AsyncDefaultConnection(5, 5) as connection:
                heartbeat = asyncio.ensure_future(ticker())
                try:
                    _, _, chunks = await connection.post(server.address + "/v1/upload", None, multipart)
                    await read_all(chunks)
                finally:
                    heartbeat.cancel()

        self.assertIsNot(threading.main_thread(), read_in[0])
        self.assertGreater(len(ticks), 5)
        self.assertIn(b"slow", server.requests[0].body)

    async def test_a_closed_connection_rejects_requests(self):
        with serve(json_response("{}")) as server:
            connection = AsyncDefaultConnection(5, 5)
            await connection.aclose()

            for call in (lambda: connection.get(server.address + "/v1/call", None),
                         lambda: connection.delete(server.address + "/v1/call", None),
                         lambda: connection.post(server.address + "/v1/call", None, "{}"),
                         lambda: connection.put(server.address + "/v1/call", None, "{}")):
                with self.assertRaises(RuntimeError):
                    await call()

            self.assertEqual(0, len(server.requests))

    async def test_aclose_cancels_the_requests_that_wait_for_their_response(self):
        """With one connection, the first request is being handled and the others wait for a free connection: none of them is sent after the close"""
        with serve(json_response("{}", delay=1.0)) as server:
            connection = AsyncDefaultConnection(5, 5, max_connections=1)
            calls = [asyncio.ensure_future(connection.post(server.address + "/v1/payment%d" % index, None, "{}")) for index in range(3)]
            await wait_until(lambda: len(server.requests) >= 1)

            await connection.aclose()
            results = await asyncio.gather(*calls, return_exceptions=True)
            await asyncio.sleep(1.5)

            self.assertEqual([RuntimeError] * 3, [type(result) for result in results], results)
            self.assertEqual(1, len(server.requests))

    async def test_a_call_that_is_cancelled_by_its_caller_stays_cancelled_and_releases_its_connection(self):
        """The cancellation is not turned into another error, and the connection is free again for the next call"""
        with serve(json_response("{}", delay=1.0)) as server:
            async with AsyncDefaultConnection(5, 5, max_connections=1) as connection:
                call = asyncio.ensure_future(connection.get(server.address + "/v1/slow", None))
                await wait_until(lambda: len(server.requests) >= 1)

                call.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await call
                self.assertTrue(call.cancelled())

                status, _, chunks = await connection.get(server.address + "/v1/next", None)
                await read_all(chunks)
                self.assertEqual(200, status)

    async def test_aclose_cancels_the_requests_of_other_event_loops(self):
        with serve(json_response("{}", delay=1.0)) as server:
            connection = AsyncDefaultConnection(5, 5, max_connections=1)
            outcomes = []
            started = threading.Event()

            async def call_in_other_loop():
                task = asyncio.ensure_future(connection.get(server.address + "/v1/call", None))
                started.set()
                try:
                    await task
                except BaseException as exception:  # noqa
                    outcomes.append(type(exception))

            thread = threading.Thread(target=lambda: asyncio.run(call_in_other_loop()))
            thread.start()
            started.wait(5)
            await wait_until(lambda: len(server.requests) >= 1)

            await connection.aclose()
            await asyncio.get_running_loop().run_in_executor(None, thread.join)

            self.assertEqual([RuntimeError], outcomes)

    async def test_the_default_pool_timeout_is_3_minutes_and_can_be_changed(self):
        self.assertEqual(180, AsyncDefaultConnection(1, 1).pool_timeout)
        self.assertEqual(7.5, AsyncDefaultConnection(1, 1, pool_timeout=7.5).pool_timeout)
        self.assertIsNone(AsyncDefaultConnection(1, 1, pool_timeout=None).pool_timeout)
        self.assertIsNone(AsyncDefaultConnection(1, 1, pool_timeout=-1).pool_timeout)

    async def test_a_request_that_waits_too_long_for_a_free_connection_fails(self):
        """A body that is not read keeps its connection in use, so the next request waits for it"""
        response = MockResponse(headers=(("Content-Type", "application/pdf"),), body=b"%PDF-1.7")
        with serve(response) as server:
            async with AsyncDefaultConnection(5, 5, max_connections=1, pool_timeout=0.3) as connection:
                _, _, held = await connection.get(server.address + "/v1/document", None)

                started = time.monotonic()
                with self.assertRaises(CommunicationException) as context:
                    await connection.get(server.address + "/v1/other", None)

                self.assertIsInstance(context.exception.cause, httpx.PoolTimeout)
                self.assertLess(time.monotonic() - started, 3)

                # the connection is released with the body, and then a request gets it
                await held.aclose()
                status, _, chunks = await connection.get(server.address + "/v1/other", None)
                await read_all(chunks)
                self.assertEqual(200, status)

    async def test_a_request_that_waits_for_a_connection_does_not_read_its_file(self):
        class CountingFile(object):
            read_bytes = 0

            def read(self, size=-1):
                self.read_bytes += 1
                return b""

        file = CountingFile()
        multipart = MultipartFormDataObject()
        multipart.add_file("file", UploadableFile("a.bin", file, "application/octet-stream"))
        response = MockResponse(headers=(("Content-Type", "application/pdf"),), body=b"%PDF-1.7")
        with serve(response) as server:
            async with AsyncDefaultConnection(5, 5, max_connections=1) as connection:
                _, _, held = await connection.get(server.address + "/v1/document", None)
                waiting = asyncio.ensure_future(connection.post(server.address + "/v1/upload", None, multipart))

                await asyncio.sleep(0.3)
                self.assertFalse(waiting.done())
                self.assertEqual(0, file.read_bytes)

                waiting.cancel()
                await held.aclose()

    async def test_multipart_has_a_content_length_when_the_length_of_every_file_is_known(self):
        class SizedFile(object):
            done = False

            def read(self, size=-1):
                if self.done:
                    return b""
                self.done = True
                return b"sized"

        multipart = MultipartFormDataObject()
        multipart.add_value("name", "Zoë")
        multipart.add_file("bytes", UploadableFile("a.bin", b"\x00\x01", "application/octet-stream"))
        multipart.add_file("text", UploadableFile("b.txt", "text", "text/plain"))
        multipart.add_file("memory", UploadableFile("c.txt", io.BytesIO(b"in memory"), "text/plain"))
        multipart.add_file("declared", UploadableFile("d.txt", SizedFile(), "text/plain", 5))
        with serve(json_response("{}")) as server:
            async with AsyncDefaultConnection(5, 5) as connection:
                _, _, chunks = await connection.post(server.address + "/v1/upload", None, multipart)
                await read_all(chunks)

        request = server.requests[0]
        self.assertEqual(str(len(request.body)), request.headers["content-length"])
        self.assertNotIn("transfer-encoding", request.headers)
        parts = parse_multipart(request.headers["content-type"], request.body)
        self.assertEqual([b"Zo\xc3\xab", b"\x00\x01", b"text", b"in memory", b"sized"], [part[3] for part in parts])

    async def test_multipart_is_sent_in_chunks_when_the_length_of_a_file_is_not_known(self):
        class UnknownLengthFile(object):
            parts = [b"one,", b"two,", b"three"]

            def read(self, size=-1):
                return self.parts.pop(0) if self.parts else b""

        multipart = MultipartFormDataObject()
        multipart.add_file("file", UploadableFile("a.txt", UnknownLengthFile(), "text/plain"))
        with serve(json_response("{}")) as server:
            async with AsyncDefaultConnection(5, 5) as connection:
                _, _, chunks = await connection.post(server.address + "/v1/upload", None, multipart)
                await read_all(chunks)

        request = server.requests[0]
        self.assertEqual("chunked", request.headers["transfer-encoding"].lower())
        self.assertNotIn("content-length", request.headers)
        self.assertEqual([("file", "a.txt", "text/plain", b"one,two,three")], parse_multipart(request.headers["content-type"], request.body))

    async def test_a_large_file_is_read_while_it_is_sent_and_not_ahead_of_the_server(self):
        total = 32 * 1024 * 1024

        class GeneratedFile(object):
            remaining = total
            read_bytes = 0

            def read(self, size=-1):
                size = min(size if size > 0 else self.remaining, self.remaining)
                self.remaining -= size
                self.read_bytes += size
                return b"x" * size

        generated = GeneratedFile()
        observed = {}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers["Content-Length"])
                received = len(self.rfile.read(65536))
                # the server stops reading: when the file would be read in memory, all of it was read by now
                time.sleep(1)
                observed["read_while_waiting"] = generated.read_bytes
                while received < length:
                    received += len(self.rfile.read(min(65536, length - received)))
                observed["received"] = received
                observed["length"] = length
                body = b"{}"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            multipart = MultipartFormDataObject()
            multipart.add_file("file", UploadableFile("big.bin", generated, "application/octet-stream", total))
            async with AsyncDefaultConnection(5, 30) as connection:
                status, _, chunks = await connection.post("http://127.0.0.1:%d/v1/upload" % server.server_address[1], None, multipart)
                await read_all(chunks)
        finally:
            server.shutdown()
            server.server_close()

        self.assertEqual(200, status)
        self.assertEqual(observed["length"], observed["received"])
        self.assertGreater(observed["received"], total)
        self.assertEqual(total, generated.read_bytes)
        self.assertLess(observed["read_while_waiting"], total // 2)


if __name__ == '__main__':
    unittest.main()
