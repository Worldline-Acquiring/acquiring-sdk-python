Worldline Acquiring Python SDK
==============================

Introduction
------------

The Python SDK helps you to communicate with the Worldline Acquiring API. Its primary features are:

-  convenient Python library for the API calls and responses

   -  marshals Python request objects to HTTP requests
   -  unmarshals HTTP responses to Python response objects or Python exceptions

-  handling of all the details concerning authentication
-  handling of required metadata
-  an asynchronous client, for code that uses ``asyncio``, next to the synchronous client

See the `Worldline Acquiring Documentation <https://docs.acquiring.worldline-solutions.com/Developer-Tools/sdk/python>`__ for more information on how to use the SDK.

Structure of this repository
----------------------------

This repository consists out of four main components:

#. The source code of the SDK itself: ``/worldline/acquiring/sdk/``
#. The source code of the SDK unit tests: ``/tests/unit/``
#. The source code of the SDK integration tests: ``/tests/integration/``

Note that the source code of the unit tests and integration tests can only be found on GitHub.

Requirements
------------

Python 3.11 or higher is required. In addition, the following packages are required:

-  `requests <https://requests.readthedocs.io/>`__ 2.32.4 or higher
-  `requests-toolbelt <https://toolbelt.readthedocs.io/>`__ 1.0.0 or higher
-  `httpx <https://www.python-httpx.org/>`__ 0.26.0 or higher, and lower than 1.0, for the asynchronous client

These packages will be installed automatically if the SDK is installed manually or using pip following the below instructions.

Installation
------------

To install the SDK using pip, execute the following command:

.. code:: bash

   pip install acquiring-sdk-python

Alternatively, you can install the SDK from a source distribution file:

#. Download the latest version of the Python SDK from GitHub. Choose the ``acquiring_sdk_python-x.y.z.tar.gz`` file from the `releases <https://github.com/Worldline-Acquiring/acquiring-sdk-python/releases>`__ page, where ``x.y.z`` is the version number.

#. Execute the following command in the folder where the SDK was downloaded to:

   .. code:: bash

      pip install acquiring_sdk_python-x.y.z.tar.gz

Asynchronous calls
------------------

Next to ``Client``, the SDK has an ``AsyncClient`` for code that uses ``asyncio``.
It has the same structure and the same method names as ``Client``, but every call is a coroutine that has to be awaited.
Create it with one of the ``Factory.create_async_client_from_*`` methods, from the same configuration as a ``Client``.
Release its connections with ``aclose``, or use the client in an ``async with`` block:

.. code:: python

   async with Factory.create_async_client_from_file(configuration_file_name, authorization_id, authorization_secret) as client:
       await client.v1().ping().ping()

The ``Client`` has not changed. The asynchronous classes are in the ``worldline.acquiring.sdk.aio`` package, which needs ``httpx``: it is installed together with the SDK.

One ``AsyncClient`` can be shared by any number of concurrent tasks, for instance with ``asyncio.gather``.
It pools its connections, up to ``max_connections`` of the configuration. When all of them are in use, a call waits for a free one,
and fails with a ``CommunicationException`` if that takes more than 3 minutes.
The files of an upload are read while they are sent, so they are not held in memory.
Concurrent calls that need a new OAuth2 access token share one request for it.

The ``AsyncClient`` differs from the ``Client`` in the following ways:

-  The operation that downloads a binary body returns a tuple with the headers and the body as an asynchronous iterator of ``bytes``.
   Read it with ``async for``, or close it with ``aclose`` or ``async with``. Until then, the connection that carries the body stays in use.
-  What goes wrong is reported by the same exceptions as the ``Client`` raises, for example the subclasses of ``ApiException`` and ``CommunicationException``.
   If a call fails because of the communication, the exception of ``httpx`` is the ``cause`` of the ``CommunicationException``.
-  Cancelling a task cancels its call and releases its connection. Calls that wait for the same access token are not affected.
-  There is no ``close_idle_connections``. An idle connection is closed after 5 seconds by default.
   To change this, to change the 3 minutes that a call waits for a free connection, or to use your own SSL context,
   create an ``AsyncDefaultConnection`` with ``keepalive_expiry``, ``pool_timeout`` or ``ssl_context`` and pass it to the factory method as ``connection``.
   The SSL context is also used for the request of the OAuth2 access token.
-  An ``AsyncClient`` can be used with more than one event loop, for instance by successive calls of ``asyncio.run``.
   Each loop has its own connection pool.
-  Closing is final. ``aclose`` cancels the calls that are still waiting for their response, and releases the pool of the loop that it runs in.
   A call after that raises a ``RuntimeError``. Close the client when you are done with it, in the last loop that used it.

Uninstalling
------------

After the Python SDK has been installed, it can be uninstalled using the following command:

.. code:: bash

   pip uninstall acquiring-sdk-python

The required packages can be uninstalled in the same way.

Running tests
-------------

There are two types of tests: unit tests and integration tests. The unit tests will work out-of-the-box; for the integration tests some configuration is required.
First, some environment variables need to be set:

-  ``acquiring.api.oauth2.clientId`` for the OAUth2 client id to use.
-  ``acquiring.api.oauth2.clientSecret`` for the OAuth2 client secret to use.
-  ``acquiring.api.merchantId`` for your merchant ID.

In addition, to run the proxy integration tests, the following environment variables need to be set:

-  ``acquiring.api.proxy.uri`` for the URI of the proxy to use.
-  ``acquiring.api.proxy.username`` and ``acquiring.api.proxy.password`` if the proxy requires authentication.

The proxy integration tests are skipped if ``acquiring.api.proxy.uri`` is not set.

The following commands can now be executed from the ``tests`` directory to execute the tests:

-  Unit tests:

   .. code:: bash

      python run_unit_tests.py

-  Integration tests:

   .. code:: bash

      python run_integration_tests.py

-  Both unit and integration tests:

   .. code:: bash

      python run_all_tests.py
