"""The connection to the cluster, which never waits without an end."""

from kubernetes import client
from kubernetes.client import ApiException
from urllib3.exceptions import HTTPError

# Seconds to connect, and to wait for the next part of an answer.
REQUEST_TIMEOUT = (3, 10)
RETRIES = 1


class _ClusterClient(client.ApiClient):
    def call_api(self, *args, _request_timeout=None, **options):
        """The library waits for ever when a call does not name a limit."""
        try:
            return super().call_api(
                *args, _request_timeout=_request_timeout or REQUEST_TIMEOUT, **options
            )
        except HTTPError as exc:
            # As the library itself does when the certificate is refused.
            raise ApiException(status=0, reason="The cluster did not answer") from exc


def cluster_client() -> client.ApiClient:
    configuration = client.Configuration.get_default_copy()
    configuration.retries = RETRIES
    return _ClusterClient(configuration)
