# Gen 2: AI (Conversation and Generation Routes)

`a.conversation()` (multi-turn) and `a.generation()` (single-turn) in the data schema, each with `a.ai.model('<name>')`. Common mistakes: conversation without `allow.owner()`; generation with `allow.owner()` or a non-Claude model.

AI routes MUST be defined in the data schema (`a.schema()` in `amplify/data/resource.ts`); `backend.ts` needs only `defineBackend({ data })` (plus `auth` for owner routes).

**Models** are chosen with `a.ai.model('<name>')` in both route types. The names it accepts are the ones the project's `@aws-amplify/backend` types allow (TypeScript rejects any other; upgrade the package for newer models); the current list is at https://docs.amplify.aws/react/ai/concepts/models/. For any other Bedrock model use `aiModel: { resourcePath: '<bedrock-model-id>' }`, with an id from `aws bedrock list-foundation-models --query "modelSummaries[].modelId"`.

`a.generation()` routes MUST use an Anthropic (Claude) model. `a.conversation()` routes take any supported model (Nova, Llama, Cohere and Mistral are conversation-only).

Availability depends on the region. Bedrock enables most models on their first call, so there is no access request to submit. Two things can still block a model. Some Anthropic models (the older Claude models) need a one-time use-case form: choose the model in the Bedrock console's **Model catalog**. A model sold through AWS Marketplace subscribes the account on its first call, which needs `aws-marketplace:Subscribe` (else `AccessDeniedException`), and the roles Amplify creates for the routes get only `bedrock:InvokeModel` and `bedrock:InvokeModelWithResponseStream`. So call each new model once yourself (the Bedrock console playground) before the app does. Some Claude names use global inference profiles (`global.anthropic...`), and the others the model ID in the deployment region.

```typescript
// amplify/data/resource.ts
import { a, type ClientSchema } from '@aws-amplify/backend';
import { myToolFunc } from '../functions/my-tool/resource';

const schema = a.schema({
  chat: a.conversation({                       // multi-turn
    aiModel: a.ai.model('Claude Sonnet 4.5'),
    systemPrompt: 'You are a helpful assistant.',
    tools: [{ name: 'getWeather', query: a.ref('getWeather'), description: 'Get current weather for a city' }], // optional
  }).authorization(allow => allow.owner()),

  getWeather: a.query()                        // tool backed by a defineFunction
    .arguments({ city: a.string().required() })
    .returns(a.customType({ temp: a.float(), condition: a.string() }))
    .handler(a.handler.function(myToolFunc))
    .authorization(allow => allow.authenticated()),

  summarize: a.generation({                    // single-turn, stateless; Claude only
    aiModel: a.ai.model('Claude Sonnet 4.5'),
    systemPrompt: 'Summarize the provided text concisely.',
    inferenceConfiguration: { maxTokens: 500, temperature: 0.3 },
  })
  .arguments({ text: a.string().required() })
  .returns(a.customType({ summary: a.string() }))
  .authorization(allow => allow.authenticated()),
});
```

Authorization is asymmetric; a wrong choice throws a non-obvious TypeError at CDK assembly:

- `a.conversation()` MUST use `allow.owner()`; `allow.authenticated()`, `allow.guest()` and every other strategy throw. Chat MUST NOT use `a.generation()`.
- `a.generation()` MUST use a non-owner rule (`allow.authenticated()`, `allow.guest()`, `allow.group()` or `allow.publicApiKey()`); `allow.owner()` throws.
- Conversation history sent to Bedrock may contain PII: MUST NOT log full request/response payloads in production; KMS-encrypt CloudWatch Logs and set retention.

**React UI** (`npm install @aws-amplify/ui-react-ai`):

```tsx
import { generateClient } from 'aws-amplify/data';
import { createAIHooks, AIConversation } from '@aws-amplify/ui-react-ai';
import type { Schema } from '../amplify/data/resource';

const client = generateClient<Schema>();
const { useAIConversation, useAIGeneration } = createAIHooks(client);

export default function Chat() {
  const [{ data: { messages }, isLoading }, handleSendMessage] = useAIConversation('chat');
  return <AIConversation messages={messages} isLoading={isLoading} handleSendMessage={handleSendMessage} />;
}
// generation: const [{ data, isLoading }, summarize] = useAIGeneration('summarize'); summarize({ text })
// without hooks: await client.generations.summarize({ text })
```

**Manual client:**

```typescript
const { data: conversations } = await client.conversations.chat.list(); // paginate with limit, nextToken
const { data: conversation } = await client.conversations.chat.create();
await conversation.sendMessage({ content: [{ text: 'Hello!' }] }); // sendMessage('Hello') works too; objects for images/tool results

useEffect(() => {                                // streaming; React MUST clean up
  const sub = conversation.onStreamEvent({ next: (event) => console.log(event), error: (err) => console.error(err) });
  return () => sub.unsubscribe();
}, [conversation]);
```

Pre-built AI UI exists for React and React Native only; Flutter, Swift and Android call the routes through the GraphQL clients ([Mobile client](gen2-data-client.md#mobile-client)).
