import asyncio
import threading
import time
import unittest
import unittest.mock

from tests.unit.async_test_utils import (AsyncTestCase, MockResponse, create_async_communicator, json_response, serve, wait_until)

from worldline.acquiring.sdk.aio.authentication import async_oauth2_authenticator
from worldline.acquiring.sdk.authentication.authorization_type import AuthorizationType
from worldline.acquiring.sdk.communicator_configuration import CommunicatorConfiguration
from worldline.acquiring.sdk.domain.data_object import DataObject
from worldline.acquiring.sdk.factory import Factory

TOKEN_PATH = "/auth/token"
TIMEOUT = 5


class MovedClock(object):
    """Replaces the time module of the authenticator, so a test can move its monotonic clock forward"""
    offset = 0.0

    @staticmethod
    def monotonic() -> float:
        return time.monotonic() + MovedClock.offset


class Result(DataObject):
    def __init__(self):
        self.content = {}

    def to_dictionary(self) -> dict:
        return self.content

    def from_dictionary(self, dictionary: dict) -> 'Result':
        self.content = dictionary
        return self


class AsyncConcurrencyTest(AsyncTestCase):
    """Tests that one client serves many concurrent tasks"""

    async def test_many_concurrent_calls(self):
        def responder(request):
            return json_response('{"path": "%s"}' % request.path, delay=0.02)

        with serve(responder) as server:
            async with create_async_communicator(server.address, max_connections=20) as communicator:
                results = await asyncio.wait_for(
                    asyncio.gather(*[communicator.get("/v1/call%d" % index, None, None, Result, None) for index in range(100)]), 60)

        self.assertEqual(["/v1/call%d" % index for index in range(100)], [result.content["path"] for result in results])
        self.assertEqual(100, len(server.requests))
        self.assertGreater(server.max_active_requests, 1)
        self.assertLessEqual(server.max_open_connections, 20)

    async def test_the_event_loop_keeps_running_during_many_calls(self):
        """Nothing blocks the event loop while calls wait for their responses: a task that only sleeps keeps on waking up.
        A client that waited for a response without giving the event loop back would block it for the whole delay of the server."""
        delay = 0.5
        body = '{"items": [' + ", ".join('{"id": %d, "name": "item"}' % index for index in range(300)) + ']}'
        with serve(json_response(body, delay=delay)) as server:
            async with create_async_communicator(server.address, max_connections=20) as communicator:
                # the first call sets up the connection pool, which takes some time of its own
                await communicator.get("/v1/warm-up", None, None, Result, None)

                lags = []
                running = [True]

                async def heartbeat():
                    interval = 0.01
                    while running[0]:
                        before = time.monotonic()
                        await asyncio.sleep(interval)
                        lags.append(time.monotonic() - before - interval)

                task = asyncio.ensure_future(heartbeat())
                await asyncio.gather(*[communicator.get("/v1/items", None, None, Result, None) for _ in range(20)])
                running[0] = False
                await task

        self.assertGreater(len(lags), 5)
        self.assertLess(max(lags), 0.8 * delay, "the event loop was blocked for {:.3f} seconds".format(max(lags)))

    async def test_calls_with_the_same_token_request_it_once(self):
        """Many concurrent calls of one client with OAuth2 authentication make one request for a token"""
        def responder(request):
            if request.path == TOKEN_PATH:
                return json_response('{"access_token": "accessToken", "expires_in": 300}', delay=0.2)
            return json_response('{"authorization": "%s"}' % request.headers.get("authorization"), delay=0.01)

        with serve(responder) as server:
            configuration = CommunicatorConfiguration(api_endpoint=server.address, authorization_type=AuthorizationType.OAUTH2,
                                                      oauth2_client_id="id", oauth2_client_secret="secret",
                                                      oauth2_token_uri=server.address + TOKEN_PATH,
                                                      connect_timeout=1, socket_timeout=1, max_connections=10, integrator="Worldline")
            communicator = Factory.create_async_communicator_from_configuration(configuration)
            async with communicator:
                results = await asyncio.wait_for(
                    asyncio.gather(*[communicator.get("/v1/call", None, None, Result, None) for _ in range(100)]), 60)

        token_requests = [request for request in server.requests if request.path == TOKEN_PATH]
        api_requests = [request for request in server.requests if request.path != TOKEN_PATH]
        self.assertEqual(1, len(token_requests))
        self.assertEqual(100, len(api_requests))
        self.assertEqual({"Bearer accessToken"}, {result.content["authorization"] for result in results})

    async def test_the_token_request_does_not_wait_for_a_free_connection(self):
        """When every connection of the pool is in use, a call that needs a new token still gets it"""
        release = threading.Event()
        self.addCleanup(release.set)
        MovedClock.offset = 0.0
        self.addCleanup(setattr, MovedClock, "offset", 0.0)

        def responder(request):
            if request.path == TOKEN_PATH:
                return json_response('{"access_token": "accessToken", "expires_in": 300}')
            if request.path == "/v1/hold":
                release.wait(TIMEOUT)
            return json_response("{}")

        def token_requests():
            return len([request for request in server.requests if request.path == TOKEN_PATH])

        with serve(responder) as server:
            configuration = CommunicatorConfiguration(api_endpoint=server.address, authorization_type=AuthorizationType.OAUTH2,
                                                      oauth2_client_id="id", oauth2_client_secret="secret",
                                                      oauth2_token_uri=server.address + TOKEN_PATH,
                                                      connect_timeout=1, socket_timeout=TIMEOUT, max_connections=1, integrator="Worldline")
            with unittest.mock.patch.object(async_oauth2_authenticator, "time", MovedClock):
                async with Factory.create_async_communicator_from_configuration(configuration) as communicator:
                    # the first call gets a token, and then holds the only connection of the pool
                    holder = asyncio.ensure_future(communicator.get("/v1/hold", None, None, Result, None))
                    self.assertTrue(await wait_until(lambda: any(request.path == "/v1/hold" for request in server.requests)))
                    self.assertEqual(1, token_requests())

                    # the token expires, and the next call needs a new one while the pool has no free connection
                    MovedClock.offset = 301
                    waiting = asyncio.ensure_future(communicator.get("/v1/next", None, None, Result, None))
                    self.assertTrue(await wait_until(lambda: token_requests() == 2), "the token was not requested")
                    self.assertFalse(waiting.done())

                    release.set()
                    await asyncio.wait_for(asyncio.gather(holder, waiting), TIMEOUT)

    async def test_cancelled_calls_release_their_connections(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def responder(request):
            if request.path.startswith("/v1/slow"):
                release.wait(TIMEOUT)
            return json_response("{}")

        with serve(responder) as server:
            async with create_async_communicator(server.address, socket_timeout=TIMEOUT, max_connections=2) as communicator:
                tasks = [asyncio.ensure_future(communicator.get("/v1/slow%d" % index, None, None, Result, None)) for index in range(8)]
                self.assertTrue(await wait_until(lambda: len(server.requests) == 2))
                for task in tasks:
                    task.cancel()
                results = await asyncio.gather(*tasks, return_exceptions=True)
                self.assertTrue(all(isinstance(result, asyncio.CancelledError) for result in results))
                release.set()

                await asyncio.wait_for(asyncio.gather(*[communicator.get("/v1/fast", None, None, Result, None) for _ in range(4)]), TIMEOUT)

    async def test_calls_that_time_out_release_their_connections(self):
        release = threading.Event()
        self.addCleanup(release.set)
        slow = [True]

        def responder(request):
            if slow[0]:
                release.wait(TIMEOUT)
            return json_response("{}")

        with serve(responder) as server:
            async with create_async_communicator(server.address, socket_timeout=TIMEOUT, max_connections=2) as communicator:
                for _ in range(4):
                    with self.assertRaises(asyncio.TimeoutError):
                        await asyncio.wait_for(communicator.get("/v1/slow", None, None, Result, None), 0.1)
                slow[0] = False
                release.set()

                await asyncio.wait_for(asyncio.gather(*[communicator.get("/v1/fast", None, None, Result, None) for _ in range(4)]), TIMEOUT)

    async def test_failed_calls_do_not_disturb_the_others(self):
        def responder(request):
            if request.path == "/v1/fail":
                return json_response('{"errorId": "1"}', status=500)
            return json_response('{"path": "%s"}' % request.path)

        with serve(responder) as server:
            async with create_async_communicator(server.address, max_connections=3) as communicator:
                calls = []
                for index in range(30):
                    path = "/v1/fail" if index % 3 == 0 else "/v1/ok%d" % index
                    calls.append(communicator.get(path, None, None, Result, None))
                results = await asyncio.gather(*calls, return_exceptions=True)

        for index, result in enumerate(results):
            if index % 3 == 0:
                self.assertIsInstance(result, RuntimeError)
            else:
                self.assertEqual("/v1/ok%d" % index, result.content["path"])

    async def test_a_client_can_be_used_by_tasks_in_several_threads(self):
        """Each thread has its own event loop, and all of them use the same client"""
        with serve(json_response('{"result": "OK"}', delay=0.02)) as server:
            communicator = create_async_communicator(server.address, max_connections=5)
            outcomes = []

            async def call_many():
                results = await asyncio.gather(*[communicator.get("/v1/call", None, None, Result, None) for _ in range(20)])
                return [result.content["result"] for result in results]

            def run_in_new_loop():
                try:
                    outcomes.append(asyncio.run(call_many()))
                except BaseException as exception:  # noqa
                    outcomes.append(exception)

            threads = [threading.Thread(target=run_in_new_loop) for _ in range(3)]
            for thread in threads:
                thread.start()
            for thread in threads:
                await asyncio.get_running_loop().run_in_executor(None, thread.join)

        self.assertEqual([["OK"] * 20] * 3, outcomes)
        self.assertEqual(60, len(server.requests))
        await communicator.aclose()


if __name__ == '__main__':
    unittest.main()
