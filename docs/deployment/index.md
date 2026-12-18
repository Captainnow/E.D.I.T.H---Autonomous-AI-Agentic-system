---
title: Deployment
description: Deploy EDITH in production environments
---

# Deployment

EDITH supports multiple deployment strategies for different environments
and scales.

## Docker

The recommended way to deploy EDITH in production. Multi-stage builds
with CPU and GPU (NVIDIA CUDA, AMD ROCm) variants.

[:octicons-arrow-right-24: Docker deployment](docker.md)

## systemd (Linux)

Run EDITH as a managed system service on Linux servers.

[:octicons-arrow-right-24: systemd setup](systemd.md)

## launchd (macOS)

Register EDITH as a launch agent on macOS.

[:octicons-arrow-right-24: launchd setup](launchd.md)

## API Server

Run EDITH as an OpenAI-compatible HTTP server via `edith serve`.

[:octicons-arrow-right-24: API server guide](api-server.md)
