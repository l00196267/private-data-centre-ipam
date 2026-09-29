# Day 3 - Private Data Centre IPAM Model

## Objective

Build the logical IP addressing structure for the simulated private data centre before individual hosts or IP addresses are allocated.

## Site

- Dublin Private Data Centre

## VLAN Group

- DUB Private DC VLANs

## VLANs

| VID | Name |
|---:|---|
| 110 | OOB-MGMT |
| 120 | HYPERVISOR-MGMT |
| 130 | NETWORK-MGMT |
| 210 | PROD |
| 220 | DEV |
| 230 | TEST |
| 310 | SAN |
| 320 | STORAGE-REPLICATION |
| 410 | BACKUP |
| 510 | DMZ |

## Address Hierarchy

- 10.0.0.0/8 - Corporate private IPv4 address space
  - 10.10.0.0/16 - Management
    - 10.10.10.0/24 - OOB Management
    - 10.10.20.0/24 - Hypervisor Management
    - 10.10.30.0/24 - Network Management
  - 10.20.0.0/16 - Compute
    - 10.20.10.0/24 - Production
    - 10.20.20.0/24 - Development
    - 10.20.30.0/24 - Testing
  - 10.30.0.0/16 - Storage
    - 10.30.10.0/24 - SAN
    - 10.30.20.0/24 - Storage Replication
  - 10.40.0.0/16 - Backup
    - 10.40.10.0/24 - Backup Services
  - 10.50.0.0/16 - DMZ
    - 10.50.10.0/24 - Public-facing Services
  - 10.100.0.0/16 - Reserved for future hybrid-cloud integration
  - 10.110.0.0/16 - Reserved for future remote-site integration

## Validation

The final NetBox state contains:

- 1 site
- 1 VLAN group
- 10 VLANs
- 18 IPv4 prefixes
- 0 individual IP addresses
- 0 devices
- 0 virtual machines

The absence of individual IP allocations at this stage provides a clean baseline before host population and automation testing begin.

## Evidence

- `08-evidence/screenshots/day03-vlans.png`
- `08-evidence/screenshots/day03-prefix-hierarchy.png`
- `04-lab/vlans-import-day3.csv`
- `04-lab/prefixes-import-day3.csv`
