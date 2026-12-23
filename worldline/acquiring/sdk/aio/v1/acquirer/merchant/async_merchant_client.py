# -*- coding: utf-8 -*-
#
# This file was automatically generated.
#
from typing import Mapping, Optional

from worldline.acquiring.sdk.aio.async_api_resource import AsyncApiResource
from worldline.acquiring.sdk.aio.v1.acquirer.merchant.accountverifications.async_account_verifications_client import AsyncAccountVerificationsClient
from worldline.acquiring.sdk.aio.v1.acquirer.merchant.balanceinquiries.async_balance_inquiries_client import AsyncBalanceInquiriesClient
from worldline.acquiring.sdk.aio.v1.acquirer.merchant.cardpayments.async_card_payments_client import AsyncCardPaymentsClient
from worldline.acquiring.sdk.aio.v1.acquirer.merchant.cardrefunds.async_card_refunds_client import AsyncCardRefundsClient
from worldline.acquiring.sdk.aio.v1.acquirer.merchant.dynamiccurrencyconversion.async_dynamic_currency_conversion_client import AsyncDynamicCurrencyConversionClient
from worldline.acquiring.sdk.aio.v1.acquirer.merchant.technicalreversals.async_technical_reversals_client import AsyncTechnicalReversalsClient


class AsyncMerchantClient(AsyncApiResource):
    """
    Merchant client for asynchronous code. Can be used by any number of concurrent tasks.
    """

    def __init__(self, parent: AsyncApiResource, path_context: Optional[Mapping[str, str]]):
        """
        :param parent:       :class:`worldline.acquiring.sdk.aio.async_api_resource.AsyncApiResource`
        :param path_context: Mapping[str, str]
        """
        super(AsyncMerchantClient, self).__init__(parent=parent, path_context=path_context)

    def card_payments(self) -> AsyncCardPaymentsClient:
        """
        Resource /processing/v1/{acquirerId}/{merchantId}/payments

        :return: :class:`worldline.acquiring.sdk.aio.v1.acquirer.merchant.cardpayments.async_card_payments_client.AsyncCardPaymentsClient`
        """
        return AsyncCardPaymentsClient(self, None)

    def card_refunds(self) -> AsyncCardRefundsClient:
        """
        Resource /processing/v1/{acquirerId}/{merchantId}/refunds

        :return: :class:`worldline.acquiring.sdk.aio.v1.acquirer.merchant.cardrefunds.async_card_refunds_client.AsyncCardRefundsClient`
        """
        return AsyncCardRefundsClient(self, None)

    def account_verifications(self) -> AsyncAccountVerificationsClient:
        """
        Resource /processing/v1/{acquirerId}/{merchantId}/account-verifications

        :return: :class:`worldline.acquiring.sdk.aio.v1.acquirer.merchant.accountverifications.async_account_verifications_client.AsyncAccountVerificationsClient`
        """
        return AsyncAccountVerificationsClient(self, None)

    def balance_inquiries(self) -> AsyncBalanceInquiriesClient:
        """
        Resource /processing/v1/{acquirerId}/{merchantId}/balance-inquiries

        :return: :class:`worldline.acquiring.sdk.aio.v1.acquirer.merchant.balanceinquiries.async_balance_inquiries_client.AsyncBalanceInquiriesClient`
        """
        return AsyncBalanceInquiriesClient(self, None)

    def technical_reversals(self) -> AsyncTechnicalReversalsClient:
        """
        Resource /processing/v1/{acquirerId}/{merchantId}/operations/{operationId}/reverse

        :return: :class:`worldline.acquiring.sdk.aio.v1.acquirer.merchant.technicalreversals.async_technical_reversals_client.AsyncTechnicalReversalsClient`
        """
        return AsyncTechnicalReversalsClient(self, None)

    def dynamic_currency_conversion(self) -> AsyncDynamicCurrencyConversionClient:
        """
        Resource /services/v1/{acquirerId}/{merchantId}/dcc-rates

        :return: :class:`worldline.acquiring.sdk.aio.v1.acquirer.merchant.dynamiccurrencyconversion.async_dynamic_currency_conversion_client.AsyncDynamicCurrencyConversionClient`
        """
        return AsyncDynamicCurrencyConversionClient(self, None)
