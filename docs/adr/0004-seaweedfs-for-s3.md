# 0004: SeaweedFS for S3-compatible storage

Date: 2026-12-21. Status: accepted.

## Context
Parquet history needs S3-compatible storage on the Phase A server. MinIO was the assumed default, but its community edition was moved to maintenance mode in late 2025 and its repository archived in 2026, with no official images.

## Decision
SeaweedFS (Apache 2.0), single container running master, volume, filer and S3 gateway (`weed server -s3`). All code talks to it through the S3 API only.

## Options considered
- **MinIO community edition:** familiar, but no longer maintained and source-only.
- **Garage (AGPL):** light and S3-compatible; a reasonable second choice.
- **AWS S3 or Cloudflare R2:** no server to run, but adds a monthly bill and an account to the demo.

## Trade-offs accepted
Fewer tutorials than MinIO. Because only the S3 API is used, switching to a hosted bucket later is a configuration change.
