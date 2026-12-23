import asyncio
import gc
import ssl
import threading
import time
import unittest
import unittest.mock
import uuid
from urllib.parse import parse_qs, urlparse

from tests.unit.async_test_utils import AsyncTestCase, MockResponse, json_response, serve, wait_until

from worldline.acquiring.sdk.aio.authentication import async_oauth2_authenticator
from worldline.acquiring.sdk.aio.authentication.async_oauth2_authenticator import AsyncOAuth2Authenticator
from worldline.acquiring.sdk.aio.communication.async_default_connection import AsyncDefaultConnection
from worldline.acquiring.sdk.authentication.authorization_type import AuthorizationType
from worldline.acquiring.sdk.authentication.oauth2_exception import OAuth2Exception
from worldline.acquiring.sdk.authentication.oauth2_scopes import OAuth2Scopes
from worldline.acquiring.sdk.communication.communication_exception import CommunicationException
from worldline.acquiring.sdk.communicator_configuration import CommunicatorConfiguration

TOKEN_PATH = "/auth/realms/api/protocol/openid-connect/token"
RESOURCE_URI = urlparse("http://domain/local/anything/operations")

ACCESS_TOKEN = '{"access_token": "accessToken", "expires_in": 300}'
EXPIRED_ACCESS_TOKEN = '{"access_token": "expiredAccessToken", "expires_in": -1}'
INVALID_CLIENT = '{"error": "unauthorized_client", "error_description": "INVALID_CREDENTIALS: Invalid client credentials"}'
INVALID_CLIENT_MESSAGE = ("There was an error while retrieving the OAuth2 access token: "
                          "unauthorized_client - INVALID_CREDENTIALS: Invalid client credentials")


def create_configuration(address: str, **kwargs) -> CommunicatorConfiguration:
    arguments = dict(api_endpoint="https://api.preprod.acquiring.worldline-solutions.com",
                     authorization_type=AuthorizationType.OAUTH2,
                     oauth2_client_id=str(uuid.uuid4()), oauth2_client_secret=str(uuid.uuid4()),
                     oauth2_token_uri=address + TOKEN_PATH,
                     connect_timeout=1, socket_timeout=1)
    arguments.update(kwargs)
    return CommunicatorConfiguration(**arguments)


class MovedClock(object):
    """Replaces the time module of the authenticator, so tests can move its monotonic clock forward"""
    offset = 0.0

    @staticmethod
    def monotonic() -> float:
        return time.monotonic() + MovedClock.offset


async def get_authorization(authenticator: AsyncOAuth2Authenticator) -> str:
    return await authenticator.get_authorization(None, RESOURCE_URI, None)


class AsyncOAuth2AuthenticatorTest(AsyncTestCase):
    """Tests that the AsyncOAuth2Authenticator is capable of providing bearer tokens, also to many concurrent callers"""

    async def test_authentication_success(self):
        with serve(json_response(ACCESS_TOKEN)) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))

            for _ in range(0, 3):
                self.assertEqual("Bearer accessToken", await get_authorization(authenticator))

            self.assertEqual(1, len(server.requests))

    async def test_the_ssl_context_is_used_for_the_request_of_the_access_token(self):
        context = ssl.create_default_context()
        created = []

        class RecordingConnection(AsyncDefaultConnection):
            def __init__(self, *args, **kwargs):
                created.append(kwargs.get("ssl_context"))
                super().__init__(*args, **kwargs)

        with serve(json_response(ACCESS_TOKEN)) as server, \
                unittest.mock.patch.object(async_oauth2_authenticator, "AsyncDefaultConnection", RecordingConnection):
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address), ssl_context=context)

            self.assertEqual("Bearer accessToken", await get_authorization(authenticator))

        self.assertEqual([context], created)

    async def test_without_an_ssl_context_the_default_is_used_for_the_request_of_the_access_token(self):
        created = []

        class RecordingConnection(AsyncDefaultConnection):
            def __init__(self, *args, **kwargs):
                created.append(kwargs.get("ssl_context"))
                super().__init__(*args, **kwargs)

        with serve(json_response(ACCESS_TOKEN)) as server, \
                unittest.mock.patch.object(async_oauth2_authenticator, "AsyncDefaultConnection", RecordingConnection):
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))

            self.assertEqual("Bearer accessToken", await get_authorization(authenticator))

        self.assertEqual([None], created)

    async def test_authentication_invalid_client(self):
        with serve(json_response(INVALID_CLIENT, status=401)) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))

            for _ in range(0, 3):
                with self.assertRaises(OAuth2Exception) as context:
                    await get_authorization(authenticator)

                self.assertEqual(INVALID_CLIENT_MESSAGE, str(context.exception))

            self.assertEqual(3, len(server.requests))

    async def test_authentication_expired_token(self):
        with serve(json_response(EXPIRED_ACCESS_TOKEN)) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))

            for _ in range(0, 3):
                self.assertEqual("Bearer expiredAccessToken", await get_authorization(authenticator))

            self.assertEqual(3, len(server.requests))

    async def test_a_token_is_requested_again_when_it_has_expired(self):
        """The expiration is measured with a monotonic clock; the clock of the authenticator is moved forward here"""
        MovedClock.offset = 0.0
        self.addCleanup(setattr, MovedClock, "offset", 0.0)
        with serve(json_response('{"access_token": "shortLived", "expires_in": 300}')) as server:
            with unittest.mock.patch.object(async_oauth2_authenticator, "time", MovedClock):
                authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))

                self.assertEqual("Bearer shortLived", await get_authorization(authenticator))
                MovedClock.offset = 299
                self.assertEqual("Bearer shortLived", await get_authorization(authenticator))
                self.assertEqual(1, len(server.requests))

                MovedClock.offset = 301
                self.assertEqual("Bearer shortLived", await get_authorization(authenticator))
                self.assertEqual(2, len(server.requests))

    async def test_the_request_for_a_token(self):
        with serve(json_response(ACCESS_TOKEN)) as server:
            configuration = create_configuration(server.address, oauth2_client_id="an id&=", oauth2_client_secret="a secret/+ö")
            await get_authorization(AsyncOAuth2Authenticator(configuration))

        request = server.requests[0]
        self.assertEqual("POST", request.method)
        self.assertEqual(TOKEN_PATH, request.path)
        self.assertEqual("application/x-www-form-urlencoded", request.headers["content-type"])
        form = parse_qs(request.text, strict_parsing=True)
        self.assertEqual(["client_credentials"], form["grant_type"])
        self.assertEqual(["an id&="], form["client_id"])
        self.assertEqual(["a secret/+ö"], form["client_secret"])
        self.assertEqual(" ".join(sorted(OAuth2Scopes.all())), form["scope"][0])

    async def test_the_configured_scopes_are_requested(self):
        with serve(json_response(ACCESS_TOKEN)) as server:
            configuration = create_configuration(server.address, oauth2_scopes="scope1 scope2")
            await get_authorization(AsyncOAuth2Authenticator(configuration))

        self.assertEqual(["scope1 scope2"], parse_qs(server.requests[0].text)["scope"])

    async def test_the_connection_of_the_token_request_is_closed(self):
        """The token is requested on a connection of its own, which is released when the token has arrived"""
        with serve(json_response(ACCESS_TOKEN)) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))
            await get_authorization(authenticator)

            # the server saw the connection of the token request closed again
            self.assertTrue(await wait_until(lambda: server.open_connections == 0))

    async def test_the_token_server_is_slow(self):
        with serve(json_response(ACCESS_TOKEN, delay=1.0)) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address, socket_timeout=0.1))
            with self.assertRaises(CommunicationException):
                await get_authorization(authenticator)

        with serve(json_response(ACCESS_TOKEN)) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))
            self.assertEqual("Bearer accessToken", await get_authorization(authenticator))

    async def test_the_token_server_is_slow_and_then_available_again(self):
        delay = [1.0]
        with serve(lambda request: json_response(ACCESS_TOKEN, delay=delay[0])) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address, socket_timeout=0.1))
            with self.assertRaises(CommunicationException):
                await get_authorization(authenticator)
            delay[0] = 0
            self.assertEqual("Bearer accessToken", await get_authorization(authenticator))

    async def test_invalid_responses(self):
        responses = [
            (200, "{}", "the response contains no access_token or no valid expires_in"),
            (200, '{"access_token": "t"}', "the response contains no access_token or no valid expires_in"),
            (200, '{"expires_in": 300}', "the response contains no access_token or no valid expires_in"),
            (200, '{"access_token": "", "expires_in": 300}', "the response contains no access_token or no valid expires_in"),
            (200, '{"access_token": "t", "expires_in": "300"}', "the response contains no access_token or no valid expires_in"),
            (200, '{"access_token": "t", "expires_in": true}', "the response contains no access_token or no valid expires_in"),
            (200, '{"access_token": "t", "expires_in": null}', "the response contains no access_token or no valid expires_in"),
            (200, "not json", "the response contains no access_token or no valid expires_in"),
            (200, "[1, 2]", "the response contains no access_token or no valid expires_in"),
            (500, "", "unexpected response with status 500"),
            (503, "<html>Service Unavailable</html>", "unexpected response with status 503"),
            (401, "[]", "unexpected response with status 401"),
            (400, '{"error": "invalid_request"}', "invalid_request - None"),
        ]
        current = [responses[0]]
        with serve(lambda request: MockResponse(status=current[0][0], body=current[0][1])) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))
            for status, body, expected in responses:
                current[0] = (status, body, expected)
                with self.assertRaises(OAuth2Exception, msg=body) as context:
                    await get_authorization(authenticator)
                self.assertTrue(str(context.exception).endswith(expected), str(context.exception))
                self.assertTrue(str(context.exception).startswith("There was an error while retrieving the OAuth2 access token: "))
            self.assertEqual(len(responses), len(server.requests))

    async def test_invalid_configurations(self):
        cases = [
            ("oauth2_client_id", "", "oauth2_client_id is required"),
            ("oauth2_client_id", None, "oauth2_client_id is required"),
            ("oauth2_client_secret", "", "oauth2_client_secret is required"),
            ("oauth2_client_secret", None, "oauth2_client_secret is required"),
            ("oauth2_token_uri", "", "oauth2_client_token_uri is required"),
            ("oauth2_token_uri", None, "oauth2_client_token_uri is required"),
            ("connect_timeout", 0, "connect_timeout must be positive"),
            ("connect_timeout", -1, "connect_timeout must be positive"),
            ("socket_timeout", 0, "socket_timeout must be positive"),
            ("socket_timeout", -1, "socket_timeout must be positive"),
        ]
        for name, value, message in cases:
            configuration = create_configuration("http://localhost")
            setattr(configuration, name, value)
            with self.assertRaises(ValueError, msg=message) as context:
                AsyncOAuth2Authenticator(configuration)
            self.assertEqual(message, str(context.exception))

    async def test_concurrent_callers_share_one_request(self):
        with serve(json_response(ACCESS_TOKEN, delay=0.3)) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))

            authorizations = await asyncio.gather(*[get_authorization(authenticator) for _ in range(50)])

            self.assertEqual(["Bearer accessToken"] * 50, authorizations)
            self.assertEqual(1, len(server.requests))

            self.assertEqual("Bearer accessToken", await get_authorization(authenticator))
            self.assertEqual(1, len(server.requests))

    async def test_concurrent_callers_share_one_request_for_an_expired_token(self):
        MovedClock.offset = 0.0
        self.addCleanup(setattr, MovedClock, "offset", 0.0)
        with serve(json_response(ACCESS_TOKEN, delay=0.2)) as server:
            with unittest.mock.patch.object(async_oauth2_authenticator, "time", MovedClock):
                authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))
                await get_authorization(authenticator)
                MovedClock.offset = 301
                self.assertEqual(1, len(server.requests))

                await asyncio.gather(*[get_authorization(authenticator) for _ in range(50)])

                self.assertEqual(2, len(server.requests))

    async def test_concurrent_callers_all_receive_the_failure_and_the_next_call_tries_again(self):
        succeed = [False]

        def responder(request):
            if succeed[0]:
                return json_response(ACCESS_TOKEN)
            return json_response(INVALID_CLIENT, status=401, delay=0.3)

        with serve(responder) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))

            results = await asyncio.gather(*[get_authorization(authenticator) for _ in range(50)], return_exceptions=True)

            self.assertEqual(50, len(results))
            for result in results:
                self.assertIsInstance(result, OAuth2Exception)
                self.assertEqual(INVALID_CLIENT_MESSAGE, str(result))
            self.assertEqual(1, len(server.requests))

            # the failure is not remembered
            succeed[0] = True
            self.assertEqual("Bearer accessToken", await get_authorization(authenticator))
            self.assertEqual(2, len(server.requests))

    async def test_a_cancelled_caller_does_not_cancel_the_request_for_the_others(self):
        with serve(json_response(ACCESS_TOKEN, delay=0.5)) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))

            tasks = [asyncio.ensure_future(get_authorization(authenticator)) for _ in range(5)]
            self.assertTrue(await wait_until(lambda: len(server.requests) == 1))
            tasks[0].cancel()
            tasks[2].cancel()

            results = await asyncio.gather(*tasks, return_exceptions=True)

            self.assertIsInstance(results[0], asyncio.CancelledError)
            self.assertIsInstance(results[2], asyncio.CancelledError)
            self.assertEqual(["Bearer accessToken"] * 3, [results[1], results[3], results[4]])
            self.assertEqual(1, len(server.requests))

    async def test_the_request_goes_on_when_every_caller_is_cancelled(self):
        with serve(json_response(ACCESS_TOKEN, delay=0.3)) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))

            tasks = [asyncio.ensure_future(get_authorization(authenticator)) for _ in range(3)]
            self.assertTrue(await wait_until(lambda: len(server.requests) == 1))
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

            # the token that the request returns is kept, so the next call needs no new request
            await asyncio.sleep(0.5)
            self.assertEqual("Bearer accessToken", await get_authorization(authenticator))
            self.assertEqual(1, len(server.requests))

    async def test_a_failure_that_nobody_waits_for_is_not_reported_by_the_event_loop(self):
        reported = []
        asyncio.get_running_loop().set_exception_handler(lambda loop, context: reported.append(context))

        async def cancel_every_caller(authenticator, server):
            # the callers and their results are gone when this returns, so nothing keeps the request alive but the authenticator
            tasks = [asyncio.ensure_future(get_authorization(authenticator)) for _ in range(3)]
            self.assertTrue(await wait_until(lambda: len(server.requests) == 1))
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        with serve(json_response(INVALID_CLIENT, status=401, delay=0.2)) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))
            await cancel_every_caller(authenticator, server)
            await asyncio.sleep(0.5)
            gc.collect()

        self.assertEqual([], reported)

    async def test_a_cancelled_call_while_no_request_is_running_starts_nothing_else(self):
        with serve(json_response(ACCESS_TOKEN)) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))
            self.assertEqual("Bearer accessToken", await get_authorization(authenticator))
            task = asyncio.ensure_future(get_authorization(authenticator))
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            self.assertEqual(1, len(server.requests))

    async def test_the_authenticator_can_be_used_by_successive_event_loops(self):
        with serve(json_response(ACCESS_TOKEN)) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))
            results = []

            def run_in_new_loop():
                results.append(asyncio.run(get_authorization(authenticator)))

            for _ in range(3):
                thread = threading.Thread(target=run_in_new_loop)
                thread.start()
                await asyncio.get_running_loop().run_in_executor(None, thread.join)

            self.assertEqual(["Bearer accessToken"] * 3, results)
            # the token of the first loop is valid in the others
            self.assertEqual(1, len(server.requests))

    async def test_event_loops_at_the_same_time_each_get_a_token(self):
        with serve(json_response(ACCESS_TOKEN, delay=0.3)) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))
            results = []
            errors = []

            async def call_many():
                return await asyncio.gather(*[get_authorization(authenticator) for _ in range(10)])

            def run_in_new_loop():
                try:
                    results.extend(asyncio.run(call_many()))
                except BaseException as exception:  # noqa
                    errors.append(exception)

            threads = [threading.Thread(target=run_in_new_loop) for _ in range(3)]
            for thread in threads:
                thread.start()
            for thread in threads:
                await asyncio.get_running_loop().run_in_executor(None, thread.join)

            self.assertEqual([], errors)
            self.assertEqual(["Bearer accessToken"] * 30, results)
            # one request per loop at the most, and not one per caller
            self.assertLessEqual(len(server.requests), 3)

    async def test_the_loop_of_a_refresh_can_end_before_the_next_loop_starts(self):
        """A refresh that was cancelled with its loop does not stop later loops from getting a token"""
        with serve(json_response(ACCESS_TOKEN, delay=0.3)) as server:
            authenticator = AsyncOAuth2Authenticator(create_configuration(server.address))

            async def start_and_leave():
                task = asyncio.ensure_future(get_authorization(authenticator))
                await wait_until(lambda: len(server.requests) == 1)
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

            thread = threading.Thread(target=lambda: asyncio.run(start_and_leave()))
            thread.start()
            await asyncio.get_running_loop().run_in_executor(None, thread.join)

            self.assertEqual("Bearer accessToken", await get_authorization(authenticator))


if __name__ == '__main__':
    unittest.main()
