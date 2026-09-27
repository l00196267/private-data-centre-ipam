# NetBox Lab Environment

## Platform

The IPAM practical environment was deployed locally using Docker Desktop with the WSL2 backend.

## Host Environment

- Windows host
- WSL2
- Docker Desktop
- Docker Compose
- NetBox Docker

## Purpose

NetBox is used as the central IP Address Management (IPAM) and network source-of-truth platform for the simulated private data centre.

## Deployment Model

The NetBox application stack runs in Docker containers and includes:

- NetBox application
- NetBox worker
- PostgreSQL database
- Redis/Valkey services

## Access

NetBox is accessed locally at:

http://localhost:8000

## Deployment Validation

The initial Docker Compose deployment reported the NetBox application container as unhealthy while the PostgreSQL and Redis/Valkey dependencies were already healthy.

The condition was preserved as troubleshooting evidence.

Subsequent health validation confirmed that the NetBox container became healthy and the worker service started successfully.

Database migration validation was performed using Django's migration management commands. The final validation reported that no migrations remained to be applied.

## Reproducibility

The NetBox Docker release repository was used for deployment.

The exact Git revision is preserved in:

`08-evidence/logs/netbox-docker-revision.txt`

Environment and runtime evidence is preserved under:

`08-evidence/logs/`

The NetBox runtime repository itself is maintained outside the project repository to avoid nested Git repositories and runtime-specific files being mixed with the research artefacts.

## Evidence

Deployment evidence includes:

- Docker version
- Docker Compose version
- NetBox Docker Git revision
- Initial container status
- NetBox startup logs
- PostgreSQL startup logs
- NetBox health status
- Final container health status
- Database migration state
- Login and dashboard screenshots
