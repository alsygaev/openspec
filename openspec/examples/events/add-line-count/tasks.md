# Deliver line counts

## 1. Counting

- [ ] 1.1 Implement the counting rule and compare the mixed, empty and terminated fixtures with 3, 0 and 1.

## 2. Request processing

- [ ] 2.1 Define the request and result contracts with both consumers and verify correlation on first delivery using the counter from 1.1.
- [ ] 2.2 Persist the result before acknowledgment and verify that replay after a worker restart leaves one result. Document the rollout order.
