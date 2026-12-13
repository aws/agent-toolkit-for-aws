# Gen 2: Storage Backend (defineStorage)

`defineStorage` in `amplify/storage/resource.ts`: access rules per path, multiple buckets, upload triggers; client calls are in `gen2-storage-client.md`. Common mistakes: storage rule without `.to([...])`; `{entity_id}` without `allow.entity('identity')` or not last; `'private/*'` instead of `'private/{entity_id}/*'` (exposes every user's files); several buckets, no `isDefault`.

```typescript
// amplify/storage/resource.ts
import { defineStorage } from '@aws-amplify/backend';

export const storage = defineStorage({
  name: 'myFiles',
  access: (allow) => ({
    'public/*': [
      allow.guest.to(['read']),                             // anyone views
      allow.authenticated.to(['read', 'write']),            // shared: no delete; files others must not replace go under protected/
    ],
    'protected/{entity_id}/*': [
      allow.authenticated.to(['read']),
      allow.entity('identity').to(['read', 'write', 'delete']),
    ],
    'private/{entity_id}/*': [allow.entity('identity').to(['read', 'write', 'delete'])],
  }),
});

// amplify/backend.ts
defineBackend({ auth, storage });
```

- Give each subject only the actions it needs (e.g. guest read, authenticated write). Actions: `'read'` (or `'get'`, `'list'`), `'write'`, `'delete'`. Subjects: `allow.guest` and `allow.authenticated` (PROPERTIES here; data uses `allow.guest()`), `allow.groups(['Admins'])`, `allow.entity('identity')`.
- Every rule MUST end with `.to([...])`; without it the backend fails the deploy's type check.
- `{entity_id}` resolves to the signed-in user's Cognito identity ID (one folder per user) and MUST be paired with `allow.entity('identity')` in that path, else it has no effect. It MUST be the last segment before `/*`: `'avatar/{entity_id}/*'` works, `'protected/{entity_id}/avatar/*'` fails with `InvalidStorageAccessPathError`.
- Paths MUST end with `/*` and MUST NOT start with `/` (else the deploy fails with `InvalidStorageAccessPathError`).
- `{entity_id}` is the user, not a resource. Per-resource files (poll, post) go under a shared prefix such as `'public/polls/*'`, uploaded to `` `public/polls/${pollId}/cover.jpg` ``; access is per prefix, so the frontend MUST enforce who writes which resource path.
- SSE-S3 encryption and HTTPS-only access are on by default; for sensitive data consider SSE-KMS with a customer-managed key (CDK override). Custom bucket configurations SHOULD add a bucket policy denying `"aws:SecureTransport": "false"`.

**Multiple buckets:** exactly one MUST set `isDefault: true` (none fails the deploy with `NoDefaultStorageError`, two with `MultipleDefaultStorageError`), and each MUST have a unique `name`, which clients use to target it.

```typescript
export const primaryStorage = defineStorage({ name: 'primaryFiles', isDefault: true, access: (allow) => ({ /* rules */ }) });
export const secondaryStorage = defineStorage({ name: 'secondaryFiles', access: (allow) => ({ /* rules */ }) });
```

**Upload triggers:**

```typescript
// amplify/storage/resource.ts
import { defineFunction, defineStorage } from '@aws-amplify/backend';
const onUploadHandler = defineFunction({ entry: './on-upload-handler.ts' });
export const storage = defineStorage({
  name: 'myFiles',
  triggers: { onUpload: onUploadHandler, onDelete: onUploadHandler },
  access: (allow) => ({ 'public/*': [allow.authenticated.to(['read', 'write'])] }),
});

// amplify/storage/on-upload-handler.ts: S3Handler (from aws-lambda, @types/aws-lambda) returns void
import type { S3Handler } from 'aws-lambda';
export const handler: S3Handler = async (event) => {
  const objectKeys = event.Records.map((record) => record.s3.object.key); // bucket: record.s3.bucket.name
  console.log(`Upload handler invoked for objects [${objectKeys.join(', ')}]`);
};
```

The trigger's storage resource MUST be imported into `backend.ts`, or the trigger is not deployed. A storage trigger writing to a `defineData` table is a circular dependency ([CDK overrides](gen2-cdk-geo-pubsub.md)).
