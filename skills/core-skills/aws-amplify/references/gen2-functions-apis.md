# Gen 2: Custom Queries and Mutations, REST and HTTP APIs

`a.query()` / `a.mutation()` with `.handler(a.handler.function(fn))` for custom logic through AppSync; API Gateway + Lambda in `backend.createStack()` for REST endpoints, webhooks or third parties needing a fixed URL. Common mistake: manual table grants on a `.handler()` function. `defineFunction` itself: `gen2-functions.md`.

## Custom queries and mutations

`a.query()` / `a.mutation()` with `.handler()` add custom logic through AppSync, no API Gateway: preferred for most custom logic (type-safe, schema-based). Use API Gateway + Lambda for REST endpoints, webhooks or third parties needing a fixed URL.

```typescript
// amplify/data/resource.ts
import { summarizeHandler } from '../functions/summarize/resource';
const schema = a.schema({
  summarize: a.query()
    .arguments({ text: a.string().required() })
    .returns(a.string())
    .handler(a.handler.function(summarizeHandler)) // or the name string, which MUST match defineFunction's name
    .authorization(allow => [allow.authenticated()]),
  processOrder: a.mutation()
    .arguments({ orderId: a.string().required() })
    .returns(a.json())
    .handler(a.handler.function(processOrderHandler))
    .authorization(allow => [allow.authenticated()]),
});
// client: const { data } = await client.queries.summarize({ text: '...' }); client.mutations.processOrder({ orderId })
```

- `.handler()` only lets AppSync INVOKE the Lambda, which is the resolver and receives the GraphQL event. It gets no `TABLE_NAME`: use the Amplify data client inside it, or `addEnvironment('TABLE_NAME', backend.data.resources.tables['Todo'].tableName)`.
- You MUST NOT add a manual `grantReadData` for a `.handler()` function (circular dependency); use `allow.resource(fn)` with `resourceGroupName: 'data'`.
- `event.identity` varies by auth mode: `const id = event.identity as { username?: string; sub?: string }`.
- `a.handler.custom({ dataSource: 'NONE', entry })` fails deployment unless a data source of that name exists: use a Lambda handler, or add it in `backend.ts` with `backend.data.addNoneDataSource('NONE')`.
- An error thrown in the Lambda reaches the client as an entry in `errors` that keeps only its message (no class, no custom properties); return structured error data instead.

## REST and HTTP APIs

Require sign-in on every route (a Cognito user pool authorizer), throttle the stage, and log access, encrypted and with a retention period; an API with no authorizer is open to anyone. For a public API, also attach an AWS WAF Web ACL to the REST stage (`wafv2.CfnWebACLAssociation`) or put the API behind CloudFront with one, for defense in depth.

```typescript
// amplify/backend.ts
import * as apigateway from 'aws-cdk-lib/aws-apigateway';
import * as apigwv2 from 'aws-cdk-lib/aws-apigatewayv2';
import { HttpLambdaIntegration } from 'aws-cdk-lib/aws-apigatewayv2-integrations';
import { HttpUserPoolAuthorizer } from 'aws-cdk-lib/aws-apigatewayv2-authorizers';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as kms from 'aws-cdk-lib/aws-kms';
import * as iam from 'aws-cdk-lib/aws-iam';

const backend = defineBackend({ auth, myFunc });
const apiStack = backend.createStack('ApiStack');
const { userPool, userPoolClient } = backend.auth.resources;

// Access logs: encrypted with a key CloudWatch Logs may use, and kept for a bounded time.
const logKey = new kms.Key(apiStack, 'ApiLogKey', { enableKeyRotation: true });
logKey.addToResourcePolicy(new iam.PolicyStatement({
  principals: [new iam.ServicePrincipal(`logs.${apiStack.region}.amazonaws.com`)],
  actions: ['kms:Encrypt*', 'kms:Decrypt*', 'kms:ReEncrypt*', 'kms:GenerateDataKey*', 'kms:Describe*'],
  resources: ['*'],
  conditions: { ArnLike: { 'kms:EncryptionContext:aws:logs:arn': `arn:aws:logs:${apiStack.region}:${apiStack.account}:log-group:*` } },
}));
const accessLogs = (id: string) =>
  new logs.LogGroup(apiStack, id, { encryptionKey: logKey, retention: logs.RetentionDays.THREE_MONTHS });

const api = new apigateway.RestApi(apiStack, 'MyRestApi', {        // REST v1: APIGatewayProxyHandler
  restApiName: 'my-rest-api',
  deployOptions: {
    stageName: 'v1',
    throttlingRateLimit: 100, throttlingBurstLimit: 200,           // size these to the app's traffic
    accessLogDestination: new apigateway.LogGroupLogDestination(accessLogs('RestApiAccessLogs')),
    accessLogFormat: apigateway.AccessLogFormat.jsonWithStandardFields(),
  },
});
const restAuthorizer = new apigateway.CognitoUserPoolsAuthorizer(apiStack, 'RestAuthorizer', { cognitoUserPools: [userPool] });
api.root.addResource('items').addMethod('GET', new apigateway.LambdaIntegration(backend.myFunc.resources.lambda), {
  authorizer: restAuthorizer, authorizationType: apigateway.AuthorizationType.COGNITO,
});

const httpApi = new apigwv2.HttpApi(apiStack, 'MyHttpApi', {       // HTTP v2: APIGatewayProxyHandlerV2
  corsPreflight: {
    allowOrigins: ['https://app.example.com'],                      // the site's own origins, never '*'
    allowMethods: [apigwv2.CorsHttpMethod.GET], allowHeaders: ['authorization'],
  },
  defaultAuthorizer: new HttpUserPoolAuthorizer('HttpAuthorizer', userPool, { userPoolClients: [userPoolClient] }),
});
httpApi.addRoutes({
  path: '/items', methods: [apigwv2.HttpMethod.GET],
  integration: new HttpLambdaIntegration('GetItems', backend.myFunc.resources.lambda),
});
const httpStage = httpApi.defaultStage!.node.defaultChild as apigwv2.CfnStage;
httpStage.defaultRouteSettings = { throttlingRateLimit: 100, throttlingBurstLimit: 200 };
httpStage.accessLogSettings = {
  destinationArn: accessLogs('HttpApiAccessLogs').logGroupArn,
  format: JSON.stringify({ requestId: '$context.requestId', ip: '$context.identity.sourceIp', routeKey: '$context.routeKey', status: '$context.status' }),
};

backend.addOutput({ custom: { restApiUrl: api.url, httpApiUrl: httpApi.url! } });
```

The frontend reads the URL from `amplify_outputs.json` (`custom`) and sends the signed-in user's ID token as the `Authorization` header: `(await fetchAuthSession()).tokens?.idToken?.toString()`. Validate the request body in the function before using it.
