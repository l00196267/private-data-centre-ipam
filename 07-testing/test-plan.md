# IPAM Experimental Test Plan

| Test ID | Test | Baseline | Centralised IPAM | Metric |
|---|---|---|---|---|
| T01 | Find available IP | Manual CSV | NetBox/API | Time |
| T02 | Allocate one IP | Manual CSV | NetBox/API | Time / Success |
| T03 | Allocate 50 IPs | Manual process | Python/API | Time / Errors |
| T04 | Duplicate IP attempt | Manual check | NetBox validation | Detection |
| T05 | Invalid subnet allocation | Manual check | NetBox validation | Detection |
| T06 | Identify owner of IP | Manual search | NetBox/API | Time |
| T07 | Determine subnet utilisation | Manual calculation | NetBox | Time / Accuracy |
| T08 | Release an IP | Manual update | API | Correct state |
| T09 | Reallocate released IP | Manual update | API | Correct lifecycle |
| T10 | Rebuild environment | Manual recreation | Automation | Reproducibility |

## Experimental Principles

- Raw results will never be modified after collection.
- Test execution times will be recorded.
- Failures will be preserved as evidence.
- Automated and manual workflows will use equivalent datasets where possible.
- No test result will be invented or manually adjusted.
