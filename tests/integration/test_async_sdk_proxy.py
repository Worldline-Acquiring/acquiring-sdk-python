import unittest

from tests.integration import init_utils
from tests.integration.init_utils import ACQUIRER_ID, MERCHANT_ID

from worldline.acquiring.sdk.factory import Factory
from worldline.acquiring.sdk.proxy_configuration import ProxyConfiguration


@unittest.skipIf(init_utils.PROXY_URI is None, "environment variable acquiring.api.proxy.uri must be set")
class AsyncSDKProxyTest(unittest.IsolatedAsyncioTestCase):
    async def test_sdk_proxy(self):
        configuration = init_utils.create_communicator_configuration()
        configuration.proxy_configuration = ProxyConfiguration.from_uri(init_utils.PROXY_URI, init_utils.PROXY_USERNAME,
                                                                        init_utils.PROXY_PASSWORD)
        async with Factory.create_async_client_from_configuration(configuration) as client:
            request = init_utils.get_dcc_rate_request()
            response = await client.v1().acquirer(ACQUIRER_ID).merchant(MERCHANT_ID).dynamic_currency_conversion().request_dcc_rate(request)
            init_utils.assert_dcc_rate_response(self, request, response)


if __name__ == '__main__':
    unittest.main()
