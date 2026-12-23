import json
import os
import subprocess
import sys
import unittest

import worldline.acquiring.sdk

PACKAGE = "worldline.acquiring.sdk"

# the folder that contains the package under test, so a fresh interpreter imports the same SDK as this test does
SDK_ROOT = os.path.dirname(os.path.abspath(worldline.acquiring.sdk.__file__))
for _ in PACKAGE.split("."):
    SDK_ROOT = os.path.dirname(SDK_ROOT)

ALL_AIO_MODULES_WITHOUT_REQUESTS = """
import importlib
import json
import pkgutil
import sys

import worldline.acquiring.sdk.aio as aio

names = [module.name for module in pkgutil.walk_packages(aio.__path__, aio.__name__ + ".")]
for name in names:
    importlib.import_module(name)
print(json.dumps({"modules": len(names),
                  "loaded": [name for name in ("requests", "requests_toolbelt") if name in sys.modules]}))
"""

WITHOUT_HTTPX = """
import json
import sys

sys.modules["httpx"] = None  # importing httpx now raises ImportError, as if it was not installed

result = {}

import worldline.acquiring.sdk.factory as factory
import worldline.acquiring.sdk.client
result["sync"] = True

messages = {}
for name in ("worldline.acquiring.sdk.aio", "worldline.acquiring.sdk.aio.async_client",
             "worldline.acquiring.sdk.aio.async_communicator", "worldline.acquiring.sdk.aio.communication.async_default_connection"):
    sys.modules.pop(name, None)
    try:
        __import__(name)
        messages[name] = None
    except ImportError as exception:
        messages[name] = str(exception)
result["aio"] = messages

from worldline.acquiring.sdk.communicator_configuration import CommunicatorConfiguration
from worldline.acquiring.sdk.authentication.authorization_type import AuthorizationType
configuration = CommunicatorConfiguration(api_endpoint="https://localhost", authorization_type=AuthorizationType.OAUTH2,
                                          oauth2_client_id="id", oauth2_client_secret="secret", oauth2_token_uri="https://localhost/token",
                                          connect_timeout=1, socket_timeout=1, max_connections=1, integrator="Worldline")
factory_messages = {}
for name in ("create_async_communicator_from_configuration", "create_async_client_from_configuration"):
    for module in [module for module in sys.modules if module.startswith("worldline.acquiring.sdk.aio")]:
        del sys.modules[module]
    try:
        getattr(factory.Factory, name)(configuration)
        factory_messages[name] = None
    except ImportError as exception:
        factory_messages[name] = str(exception)
result["factory"] = factory_messages

result["sync_client"] = type(factory.Factory.create_client_from_configuration(configuration)).__name__
print(json.dumps(result))
"""


def run(code: str) -> dict:
    environment = dict(os.environ)
    environment["PYTHONPATH"] = SDK_ROOT + os.pathsep + environment.get("PYTHONPATH", "")
    environment["PYTHONUTF8"] = "1"
    completed = subprocess.run([sys.executable, "-c", code], env=environment, cwd=SDK_ROOT, capture_output=True, text=True, timeout=120)
    if completed.returncode != 0:
        raise AssertionError("the interpreter failed:\n" + completed.stderr)
    return json.loads(completed.stdout.strip().splitlines()[-1])


class AsyncImportGuardTest(unittest.TestCase):
    """Tests that the asynchronous API does not drag in the packages of the synchronous API, and the other way around"""

    def test_the_aio_modules_do_not_import_requests(self):
        result = run(ALL_AIO_MODULES_WITHOUT_REQUESTS)

        self.assertGreater(result["modules"], 5)  # the runtime has more, and the clients of the API come on top
        self.assertEqual([], result["loaded"])

    def test_without_httpx_only_the_asynchronous_api_is_unavailable(self):
        result = run(WITHOUT_HTTPX)

        self.assertTrue(result["sync"])
        self.assertEqual("Client", result["sync_client"])
        for name, message in result["aio"].items():
            self.assertIsNotNone(message, name + " was imported without httpx")
            self.assertIn("pip install httpx", message, name)
        for name, message in result["factory"].items():
            self.assertIsNotNone(message, name + " worked without httpx")
            self.assertIn("pip install httpx", message, name)


if __name__ == '__main__':
    unittest.main()
