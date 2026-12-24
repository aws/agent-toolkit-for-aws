# Python: Client Configuration and Logging

## Contents

- [Overview](#overview)
- [Retries](#retries)
- [Timeouts](#timeouts)
- [Connection pool](#connection-pool)
- [Custom endpoints](#custom-endpoints)
- [Proxies](#proxies)
- [S3-specific settings](#s3-specific-settings)
- [User agent](#user-agent)
- [Sharing one configuration across clients](#sharing-one-configuration-across-clients)
- [Debug logging](#debug-logging)

## Overview

Use `botocore.config.Config` for retries, timeouts, connection pool settings, and other client options. Pass it as `config=` when you create the client:

```python
import boto3
from botocore.config import Config

config = Config(
    retries={"total_max_attempts": 2, "mode": "adaptive"},
    connect_timeout=5,
    read_timeout=10,
    max_pool_connections=50,
)
client = boto3.client("s3", config=config)
```

Configs can be merged; the later config wins on conflicts:

```python
base = Config(retries={"total_max_attempts": 2, "mode": "standard"})
s3_specific = Config(s3={"addressing_style": "path"})

client = boto3.client("s3", config=base.merge(s3_specific))
```

## Retries

```python
config = Config(
    retries={
        "total_max_attempts": 2,    # total attempts including the first try (1 retry here)
        "mode": "adaptive",         # legacy | standard | adaptive
    }
)
```

Prefer `total_max_attempts` over the legacy `max_attempts`. The `max_attempts` value does not include the first attempt: it is the number of retries.

| Mode | Default attempts | Behavior |
|---|---|---|
| `legacy` | 5 | Retries on a limited set of errors |
| `standard` | 3 | Broader retryable errors, consistent exponential backoff |
| `adaptive` | 3 | Standard plus client-side rate limiting (token bucket) |

**The default mode is `standard`** (botocore 1.44.0 and later; earlier releases defaulted to `legacy`). A client created without a retry mode in `Config`, the environment, or the config file uses `standard`. Under `standard` and `adaptive`, DynamoDB clients default to 4 attempts instead of 3.

You can also set retries with the `AWS_MAX_ATTEMPTS` and `AWS_RETRY_MODE` environment variables or in `~/.aws/config`.

## Timeouts

```python
config = Config(
    connect_timeout=5,    # seconds to establish a connection (default 60)
    read_timeout=10,      # seconds to wait for response data (default 60)
)
```

## Connection pool

```python
config = Config(
    max_pool_connections=50,  # default 10 per client
)
```

Each client keeps its own urllib3 connection pool. If you make parallel requests (for example with `concurrent.futures`), set `max_pool_connections` to your concurrency level to avoid connection churn.

## Custom endpoints

```python
# Custom S3 endpoint on localhost
client = boto3.client(
    "s3",
    endpoint_url="http://localhost:4566",
    region_name="us-east-1",
)

# FIPS endpoints
config = Config(use_fips_endpoint=True)
client = boto3.client("s3", config=config)

# Dual-stack (IPv4 and IPv6)
config = Config(use_dualstack_endpoint=True)
client = boto3.client("s3", config=config)
```

## Proxies

```python
# Through environment variables (preferred)
# HTTP_PROXY=http://proxy:8080
# HTTPS_PROXY=http://proxy:8080

# Through Config
config = Config(
    proxies={"https": "http://proxy:8080"},
    proxies_config={"proxy_ca_bundle": "/path/to/ca-bundle.crt"},
)
```

## S3-specific settings

```python
config = Config(
    s3={
        "addressing_style": "path",        # path | virtual | auto (default)
        "payload_signing_enabled": False,  # only applies when request_checksum_calculation is "when_required"
        "us_east_1_regional_endpoint": "regional",
    },
    signature_version="s3v4",
)

# Transfer acceleration
config = Config(s3={"use_accelerate_endpoint": True})
```

`payload_signing_enabled` takes effect only when `request_checksum_calculation` is `when_required`. Under the default checksum setting, streaming PutObject and UploadPart uploads already skip payload signing, so setting it to `False` changes nothing.

## User agent

```python
config = Config(
    user_agent_appid="my-app/1.0",
    user_agent_extra="custom-metadata",
)
```

## Sharing one configuration across clients

```python
from botocore.config import Config

config = Config(
    retries={"total_max_attempts": 2, "mode": "standard"},
    connect_timeout=5,
    read_timeout=10,
)

# Same config for several clients
s3 = boto3.client("s3", config=config)
dynamodb = boto3.client("dynamodb", config=config)
lambda_client = boto3.client("lambda", config=config)
```

You can also set a default client config on a botocore session. Every client the session creates without an explicit config uses it:

```python
from botocore.session import Session

session = Session()
session.set_default_client_config(config)
s3 = session.create_client("s3")
dynamodb = session.create_client("dynamodb")
```

## Debug logging

Boto3 and botocore use the standard library `logging` module. Configure logging through the standard `logging` APIs, or use the Boto3 and botocore helpers:

```python
import logging

import boto3
from botocore.session import Session

# Quick: log all botocore wire-level details to stderr
boto3.set_stream_logger("")          # root logger: everything
boto3.set_stream_logger("botocore")  # botocore only

# botocore session helpers
session = Session()
session.set_stream_logger("botocore", logging.DEBUG)
# Or log to a file
session.set_file_logger(logging.DEBUG, "/tmp/botocore.log")
```

Logging from `botocore` writes the full wire trace: request parameters, headers (including any session token) and response bodies. Botocore does not redact members the service model marks as sensitive, so use these loggers only while debugging, not in production, and keep their output out of shared or long-lived log destinations.

`set_stream_logger(name, level=logging.DEBUG)` adds a `StreamHandler` to the named logger. It is the idiomatic way to get request and response debug output from the SDK.
