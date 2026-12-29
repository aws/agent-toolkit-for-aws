---
key: cognito-idp
name: Amazon Cognito user pools
kind: auth
modes: not_available
---

The emulator accepts pools, clients and users, and the scores show most sign-in API calls passing. Lambda triggers are not invoked (a tracked gap), and verifying its tokens against the pool's key document was not checked by hand.

Not verified by hand. This rests on the published scores alone.

## Limits

- Set `blocks_preview` when the application cannot be used without signing in through Cognito.
- Hosted UI and federation are not available.
