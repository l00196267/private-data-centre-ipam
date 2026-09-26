# Private Data Centre Addressing Plan

## Corporate Private Address Space

10.0.0.0/8

## Management

10.10.0.0/16 - Management

- 10.10.10.0/24 - Out-of-Band Management
- 10.10.20.0/24 - Hypervisor Management
- 10.10.30.0/24 - Network Management

## Compute

10.20.0.0/16 - Compute

- 10.20.10.0/24 - Production
- 10.20.20.0/24 - Development
- 10.20.30.0/24 - Testing

## Storage

10.30.0.0/16 - Storage

- 10.30.10.0/24 - SAN
- 10.30.20.0/24 - Storage Replication

## Backup

10.40.0.0/16 - Backup

- 10.40.10.0/24 - Backup Services

## DMZ

10.50.0.0/16 - DMZ

- 10.50.10.0/24 - Public-facing Services

## Reserved

- 10.100.0.0/16 - Reserved for future hybrid-cloud integration
- 10.110.0.0/16 - Reserved for future remote-site integration
