# Gen 2: Social and Enterprise Login

`externalProviders` in `defineAuth` (Google, Facebook, Apple, Amazon, OIDC, SAML), then `signInWithRedirect` on the frontend. Common mistakes: callback URL mismatch; hardcoded or echoed secrets.

**Social and enterprise login.** OAuth credentials MUST use `secret()`, never literals (they leak into source control).

```typescript
import { defineAuth, secret } from '@aws-amplify/backend';

export const auth = defineAuth({
  loginWith: {
    email: true,
    externalProviders: {
      google: {
        clientId: secret('GOOGLE_CLIENT_ID'),
        clientSecret: secret('GOOGLE_CLIENT_SECRET'),
        scopes: ['email', 'profile', 'openid'],
        attributeMapping: { email: 'email', fullname: 'name' }, // plain strings, NOT objects
      },
      facebook: { clientId: secret('FB_CLIENT_ID'), clientSecret: secret('FB_CLIENT_SECRET') },
      signInWithApple: {
        clientId: secret('APPLE_CLIENT_ID'), teamId: secret('APPLE_TEAM_ID'),
        keyId: secret('APPLE_KEY_ID'), privateKey: secret('APPLE_PRIVATE_KEY'),
      },
      loginWithAmazon: { clientId: secret('AMAZON_CLIENT_ID'), clientSecret: secret('AMAZON_CLIENT_SECRET') },
      oidc: [{
        name: 'MyOIDC', issuerUrl: 'https://idp.example.com',
        clientId: secret('OIDC_CLIENT_ID'), clientSecret: secret('OIDC_CLIENT_SECRET'),
        attributeMapping: { email: 'email' },
      }],
      saml: {
        name: 'MySAML',
        metadata: { metadataContent: 'https://idp.example.com/metadata.xml', metadataType: 'URL' }, // or 'FILE' + XML
      },
      callbackUrls: ['http://localhost:3000/', 'https://myapp.com/'],
      logoutUrls: ['http://localhost:3000/', 'https://myapp.com/'],
    },
  },
});
```

- Set each secret with `npx ampx sandbox secret set GOOGLE_CLIENT_ID` and in the console for branches ([Secrets](gen2-sandbox-secrets.md#secrets-and-environment-variables)).
- Providers default to minimal scopes: add `'email'` and `'profile'` or user attributes do not populate. Google's `name` claim maps to Cognito `fullname` (NOT `name`).
- Frontend: `signInWithRedirect({ provider: 'Google' })`; OIDC/SAML: `signInWithRedirect({ provider: { custom: 'MySAML' } })`. Native, Expo and Flutter callback URLs MUST match `callbackUrls`.
- Provider-side setup: you SHOULD consult AWS documentation via the available tools, else web search or the AWS CLI. Lower-level settings: `backend.auth.resources.cfnResources`.
