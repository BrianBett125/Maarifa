# ADR 15: Inspect attachment bytes asynchronously

## Status

Accepted

## Decision

Use `puremagic` 2.3.0 to identify file types from signatures and Pillow 13.0.0
to decode images, remove EXIF metadata, and create thumbnails. Both are pinned in
`requirements.txt`. MIME declarations remain useful for upload policy and the
S3 signature, but the scanner compares the detected type with the declaration
before an attachment can become ready.

Production direct uploads use the already configured S3-compatible backend and
a short lived presigned PUT. Local storage continues to use the multipart form.
The S3 bucket must allow browser PUT requests from the deployed origin and
expose the required CORS response headers.

## Consequences

Uploads are unavailable for download while scanning. File signature mismatches
are quarantined. Image originals are re-encoded without EXIF before becoming
ready, and configured thumbnails are stored alongside them. Storage credentials
never reach the browser; the browser receives only a ten minute presigned URL.
