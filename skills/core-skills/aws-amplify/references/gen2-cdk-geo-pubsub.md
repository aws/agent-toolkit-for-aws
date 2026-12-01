# Gen 2: CDK Stacks and Overrides, Geo, PubSub, Face Liveness

`backend.createStack()` holds any CDK construct, `backend.addOutput()` passes values to the frontend, and `cfnResources` overrides L1 properties; there is no `defineGeo()`. Common mistakes: duplicate `createStack` names; manual table grants on a `.handler()` function.

Geo, PubSub and Face Liveness all need explicit IAM policies; Amplify grants nothing for them automatically.

**Custom stacks.** `backend.createStack('Name')` holds any CDK construct and can reach Amplify resources (`backend.auth.resources.userPool`). Names MUST be unique across the backend (a duplicate fails deployment or silently overwrites): `'EmailStack'`, `'AnalyticsStack'`.

```typescript
import * as sns from 'aws-cdk-lib/aws-sns';
import * as kms from 'aws-cdk-lib/aws-kms';
const backend = defineBackend({ auth, data });
const customStack = backend.createStack('AnalyticsStack');
const topic = new sns.Topic(customStack, 'NotificationTopic', {
  masterKey: new kms.Key(customStack, 'NotificationKey', { enableKeyRotation: true }),   // encrypted at rest: notifications can carry user data
});
backend.addOutput({ custom: { analyticsTopicArn: topic.topicArn, apiEndpoint: 'https://api.example.com' } });
```

`backend.addOutput()` writes into `amplify_outputs.json` under `custom` (Geo uses `geo`); the frontend reads it from the configuration after `Amplify.configure()`.

**Overrides** of the underlying L1 CloudFormation resources, where the high-level API lacks a property:

```typescript
const { cfnUserPool, cfnIdentityPool } = backend.auth.resources.cfnResources;
cfnUserPool.policies = {
  passwordPolicy: { minimumLength: 12, requireLowercase: true, requireUppercase: true, requireNumbers: true, requireSymbols: true },
};

import { BillingMode } from 'aws-cdk-lib/aws-dynamodb';
const { cfnResources } = backend.data.resources;
cfnResources.amplifyDynamoDbTables['Todo'].pointInTimeRecoveryEnabled = true;
cfnResources.amplifyDynamoDbTables['Todo'].billingMode = BillingMode.PAY_PER_REQUEST;
cfnResources.amplifyDynamoDbTables['Todo'].timeToLiveAttribute = { attributeName: 'ttl', enabled: true };
```

- DynamoDB property overrides (PITR, billing mode, TTL) MUST go through `backend.data.resources.cfnResources.amplifyDynamoDbTables['ModelName']`, not `backend.data.resources.tables` (that one is for IAM grants and table names).
- A GSI MUST be added with `.secondaryIndexes()` in the schema ([Data](gen2-data-relationships.md#secondary-indexes-enums-custom-types)), not a CDK override, and MUST NOT get a separate table outside Amplify.

**Geo.** There is no `defineGeo()`; use `aws-cdk-lib/aws-location`. Location names are limited to 100 characters: use short static names, not `${stack.stackName}-index`.

```typescript
import * as geo from 'aws-cdk-lib/aws-location';
const geoStack = backend.createStack('GeoStack');
const placeIndex = new geo.CfnPlaceIndex(geoStack, 'PlaceIndex', { dataSource: 'Esri', indexName: 'myPlaceIndex' });
const map = new geo.CfnMap(geoStack, 'Map', { mapName: 'myMap', configuration: { style: 'VectorEsriNavigation' } });
backend.addOutput({
  geo: {
    aws_region: geoStack.region,
    maps: { items: { [map.mapName]: { style: 'VectorEsriNavigation' } }, default: map.mapName },
    search_indices: { items: [placeIndex.indexName], default: placeIndex.indexName }, // without default, Geo calls need the name
  },
});
// plus an IAM policy on these resources for authenticated users
```

Frontend: `npm install @aws-amplify/geo`; `import { Geo } from '@aws-amplify/geo'; await Geo.searchByText('Seattle')`. `Amplify.Geo.*` does NOT exist in Gen 2. Maps also need `maplibre-gl-js-amplify`.

**PubSub** (AWS IoT Core; `npm install @aws-amplify/pubsub`, not part of `aws-amplify`):

```typescript
import * as iam from 'aws-cdk-lib/aws-iam';
import { Stack } from 'aws-cdk-lib';
const role = backend.auth.resources.authenticatedUserIamRole;
const { region, account } = Stack.of(role);
const me = '${cognito-identity.amazonaws.com:sub}';    // an IAM policy variable, kept as text
role.addToPrincipalPolicy(new iam.PolicyStatement({
  actions: ['iot:Connect', 'iot:Publish', 'iot:Subscribe', 'iot:Receive'],
  resources: [                                         // each user's own topics; a shared channel is a choice
    `arn:aws:iot:${region}:${account}:client/${me}-*`,    // one client ID per connection: tabs, devices
    `arn:aws:iot:${region}:${account}:topic/amplify/${me}/*`,
    `arn:aws:iot:${region}:${account}:topicfilter/amplify/${me}/*`,
  ],
}));
backend.addOutput({ custom: { iotEndpoint: 'your-iot-endpoint.iot.region.amazonaws.com' } });

// Frontend: PubSub is a class; create one instance per endpoint
import { PubSub } from '@aws-amplify/pubsub';
import { fetchAuthSession } from 'aws-amplify/auth';
const { identityId } = await fetchAuthSession();      // the policy's ${me}: client ID prefix and topic prefix
const clientId = `${identityId}-${crypto.randomUUID()}`;   // a second connection with one ID knocks the first off
const pubsub = new PubSub({ region: outputs.auth.aws_region, endpoint: `wss://${outputs.custom.iotEndpoint}/mqtt`, clientId });
const topic = `amplify/${identityId}/updates`;
const sub = pubsub.subscribe({ topics: [topic] }).subscribe({ next: (data) => console.log(data), error: console.error });
await pubsub.publish({ topics: [topic], message: { msg: 'hello' } });
sub.unsubscribe(); // MUST; in React from the useEffect cleanup
```

The IoT endpoint MUST be your region's `iot:Data-ATS` endpoint (`aws iot describe-endpoint --endpoint-type iot:Data-ATS`); a wrong endpoint type fails silently. Each user's Cognito identity also needs an IoT policy attached (`aws iot attach-policy --policy-name <policy> --target <identityId>`; `identityId` from `fetchAuthSession()`). Give that IoT policy only the actions and resources of the IAM statement above (the same Region, account and `${cognito-identity.amazonaws.com:sub}` paths), never `iot:*` or `*`.

**Face Liveness** (Rekognition): grant `rekognition:StartFaceLivenessSession` (`resources: ['*']`: session ARNs exist only at runtime) on `authenticatedUserIamRole` the same way, and on `unauthenticatedUserIamRole` only if guests must use liveness. Create the session server-side (SDK or Lambda, which needs `rekognition:CreateFaceLivenessSession` and `GetFaceLivenessSessionResults`), pass its `sessionId`, and read the results there. React: `@aws-amplify/ui-react-liveness`, `<FaceLivenessDetector sessionId={sessionId} region="us-east-1" onAnalysisComplete={async () => {}} />`. Swift (iOS 15+): SPM `https://github.com/aws-amplify/amplify-ui-swift-liveness` and `NSCameraUsageDescription`. Android (API 24+, Compose): `implementation("com.amplifyframework.ui:liveness:1.+")`.

**Circular dependencies** (storage triggers + auth groups + data models): deploy auth and data first and add storage triggers later; isolate triggers with `backend.createStack('storage-triggers')`; never combine `.handler()` with manual table grants. A storage trigger writing to a `defineData` table is a cycle `resourceGroupName` CANNOT fix: use a separate CDK table, decouple via EventBridge (trigger, EventBridge, Lambda, DynamoDB), or write the metadata client-side after upload.
