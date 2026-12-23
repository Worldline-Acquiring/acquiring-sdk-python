import asyncio
import timeit
import unittest

import tests.integration.init_utils as init_utils
from tests.integration.init_utils import ACQUIRER_ID, MERCHANT_ID

from worldline.acquiring.sdk.factory import Factory


class AsyncConnectionPoolingTest(unittest.IsolatedAsyncioTestCase):
    """Performs multiple concurrent server requests from one event loop with connection pooling,
    in order to test that one asynchronous client can be shared by many concurrent tasks
    """

    async def test_connection_pool_max_is_count(self):
        """Test with one connection per request"""
        await self.run_connection_pooling_test(10, 10)

    async def test_connection_pool_max_is_half(self):
        """Test with one connection per two requests"""
        await self.run_connection_pooling_test(10, 5)

    async def test_connection_pool_max_is_one(self):
        """Test with one connection for all 10 requests: the requests wait for the connection one after the other"""
        await self.run_connection_pooling_test(10, 1)

    async def run_connection_pooling_test(self, request_count, max_connections):
        """Sends *request_count* concurrent requests with a maximum number of connections equal to *max_connections*"""
        communicator_configuration = init_utils.create_communicator_configuration(max_connections=max_connections)

        async with Factory.create_async_communicator_from_configuration(communicator_configuration) as communicator:
            # one client for all tasks
            client = Factory.create_async_client_from_communicator(communicator)
            flag = asyncio.Event()  # flag to synchronise a start moment for the tasks
            tasks = [asyncio.ensure_future(self.send_request(client, flag)) for _ in range(0, request_count)]
            flag.set()

            # wait until the tasks are done before closing the communicator
            results = await asyncio.gather(*tasks, return_exceptions=True)

        print("(*start time*, *end time*) for {} connections".format(max_connections))
        for item in results:
            if isinstance(item, BaseException):
                self.fail("an exception occurred in one of the tasks:\n" + repr(item))
            else:
                print(repr(item))
        # check server logs for information about concurrent use of connections

    async def send_request(self, client, flag):
        """runs a (concurrent) request"""
        request = init_utils.get_dcc_rate_request()
        await flag.wait()
        start_time = timeit.default_timer()
        response = await client.v1().acquirer(ACQUIRER_ID).merchant(MERCHANT_ID).dynamic_currency_conversion().request_dcc_rate(request)
        end_time = timeit.default_timer()
        init_utils.assert_dcc_rate_response(self, request, response)
        return start_time, end_time
        # check server logs for additional data about the requests sent


if __name__ == '__main__':
    unittest.main()
