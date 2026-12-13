"""Run `portolan push` (or any portolan command) with obstore uploads routed
around two Source Cooperative gateway limits.

Adapted from portolan-catalog-stlouis-county/tools/push_source_coop.py for
this repo's web-identity-federation credential flow (AWS_ROLE_ARN +
AWS_WEB_IDENTITY_TOKEN_FILE, no profile):

    export AWS_DEFAULT_REGION=us-west-2 AWS_REGION=us-west-2 \\
      AWS_ENDPOINT_URL_S3=https://data.source.coop \\
      AWS_ENDPOINT_URL_STS=https://data.source.coop/.sts \\
      AWS_ROLE_ARN=arn:aws:iam::tge-labs--rails-publishing:role/FullAccess \\
      AWS_WEB_IDENTITY_TOKEN_FILE=$HOME/.config/source-coop/rails-publishing.key
    unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
    python3 tools/push_source_coop.py push s3://tge-labs/st-louis-open-data-mirror -c housing/demolition-permits

Observed 2026-12-09 (county repo) against s3://tge-labs with portolan-cli
0.8.0 and obstore 0.8.2, carried over here unchanged:

1. Multipart uploads fail: the abort DELETE returns 403 SignatureDoesNotMatch
   because the gateway re-signs for s3.us-west-2.amazonaws.com while the
   client signed for data.source.coop. So force single-part PUTs.
2. obstore's single-part PUT of a body over ~8 MB never completes against the
   gateway ("error sending request" after the 180 s retry timeout), while
   boto3's PutObject of the same bytes succeeds. So hand large bodies to
   boto3.

Small bodies still go through obstore, which keeps portolan's conditional
(e_tag) writes intact. Every file this repo's two new permits collections
push is well under 8 MB, so in practice this script only exercises the
force-single-part path, but the boto3 fallback is kept for parity with
future larger pushes.
"""
import re
import sys
from pathlib import Path

import boto3
import obstore

BIG = 8 * 1024 * 1024


def _bucket_from_argv() -> str:
    for a in sys.argv[1:]:
        m = re.match(r"s3://([^/]+)/", a + "/")
        if m:
            return m.group(1)
    raise SystemExit("push_source_coop.py: no s3://<bucket>/... destination in argv")


BUCKET = _bucket_from_argv()
_s3 = boto3.Session().client("s3")

_put = obstore.put
_put_async = obstore.put_async


def _body(file):
    if isinstance(file, (str, Path)):
        return Path(file).read_bytes()
    return file


# The gateway serves whatever Content-Type the upload set, and obstore's
# path does not set one, which is why every file already on this prefix is
# `binary/octet-stream`. The boto3 fallback at least gets its own right: a
# COG has a media type that a client can act on (the copernicus-dem mirror
# serves exactly this string), and getting it wrong on a 220 MB raster is
# worse than on a 3 KB json.
CONTENT_TYPES = {
    ".tif": "image/tiff; application=geotiff; profile=cloud-optimized",
    ".tiff": "image/tiff; application=geotiff; profile=cloud-optimized",
    ".parquet": "application/vnd.apache.parquet",
    ".pmtiles": "application/vnd.pmtiles",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".json": "application/json",
    ".md": "text/markdown",
    ".yaml": "application/yaml",
}


def _route(store, path, file, kw):
    """Returns (handled, result, body). Large bodies go to boto3."""
    body = _body(file)
    if isinstance(body, bytes) and len(body) > BIG and "mode" not in kw:
        extra = {}
        ct = CONTENT_TYPES.get(Path(path).suffix.lower())
        if ct:
            extra["ContentType"] = ct
        _s3.put_object(Bucket=BUCKET, Key=path, Body=body, **extra)
        print(f"   [boto3] {path} ({len(body) / 1048576:.1f} MB)"
              f"{' ' + ct if ct else ''}", flush=True)
        return True, None, body
    return False, None, body


def put(store, path, file, **kw):
    kw.pop("max_concurrency", None)
    handled, _, body = _route(store, path, file, kw)
    if handled:
        return None
    kw["use_multipart"] = False
    return _put(store, path, body, **kw)


async def put_async(store, path, file, **kw):
    kw.pop("max_concurrency", None)
    handled, _, body = _route(store, path, file, kw)
    if handled:
        return None
    kw["use_multipart"] = False
    return await _put_async(store, path, body, **kw)


obstore.put = put
obstore.put_async = put_async

from portolan_cli.cli import cli  # noqa: E402

sys.argv = ["portolan"] + sys.argv[1:]
cli()
