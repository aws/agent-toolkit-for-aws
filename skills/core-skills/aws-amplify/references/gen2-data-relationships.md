# Gen 2: Data Relationships, Secondary Indexes, Enums, Custom Types

`a.hasMany`, `a.hasOne` and `a.belongsTo` with a reference field of the parent identifier's type (`a.id()`); `.secondaryIndexes()` for a GSI, while other table settings (billing mode, point-in-time recovery, TTL) go through `cfnResources.amplifyDynamoDbTables['ModelName']` ([gen2-cdk-geo-pubsub.md](gen2-cdk-geo-pubsub.md)); `a.ref()` for enums and custom types. Common mistakes: one relationship side missing, or a reference field of another type (both fail the deploy); enum `.default()`.

## Relationships

```typescript
const schema = a.schema({
  Team: a.model({
    name: a.string().required(),
    members: a.hasMany('Member', 'teamId'),   // parent side
  }).authorization(allow => [allow.owner()]),
  Member: a.model({
    name: a.string().required(),
    teamId: a.id().required(),                // reference field: the parent identifier's type
    team: a.belongsTo('Team', 'teamId'),      // child side, REQUIRED
    profile: a.hasOne('Profile', 'memberId'),
  }).authorization(allow => [allow.owner()]),
  Profile: a.model({ bio: a.string(), memberId: a.id().required(), member: a.belongsTo('Member', 'memberId') })
    .authorization(allow => [allow.owner()]),
  Category: a.model({                         // self-referential tree
    name: a.string(), parentId: a.id(),
    parent: a.belongsTo('Category', 'parentId'), children: a.hasMany('Category', 'parentId'),
  }).authorization(allow => [allow.owner()]),
});
```

- The second argument names the reference (foreign key) field, which MUST be declared on the child with the type of the parent's identifier (`a.id()` for the generated `id`; `a.string()` also matches it). A missing field fails the deploy with "reference field 'teamId' must be defined on Member", another type with `Validate Error: types do not match`.
- You MUST declare BOTH sides (`a.hasMany` or `a.hasOne` on the parent AND `a.belongsTo` on the child); with one missing the deploy fails: `Unable to find associated relationship definition in <Model>`.
- No referential integrity: deleting a parent neither cascades nor fails; children are orphaned silently. Delete children first (`list({ filter: { authorId: { eq: id } } })`, each `delete`, then the parent) or soft-delete.

## Secondary indexes, enums, custom types

```typescript
const schema = a.schema({
  Priority: a.enum(['low', 'medium', 'high']),               // top-level enum
  Location: a.customType({ lat: a.float(), lng: a.float() }), // reusable field group
  Task: a.model({
    title: a.string().required(),
    status: a.string(),
    createdAt: a.datetime(),
    priority: a.ref('Priority').required(),
    location: a.ref('Location'),
  })
  .secondaryIndexes(index => [index('status').sortKeys(['createdAt']).queryField('listByStatus')])
  .authorization(allow => [allow.owner()]),
});
// client.models.Task.listByStatus({ status: 'active' })
// with a sort-key condition: client.models.Vote.votesByPollAndVoter({ pollId, voterId: { eq: voterId } })
```

- `.secondaryIndexes()` is the Amplify-native, preferred way to add a DynamoDB GSI; composite sort keys sort within a partition. You SHOULD name `queryField` descriptively: it becomes the typed client method.
- Enums: `a.enum([...])` at the top level referenced with `a.ref()`, or inline on a field. `a.enum([...]).required()` does NOT exist: use `a.ref('Priority').required()`. Enums have no `.default()` (neither `a.enum()` nor `a.ref()`; the deploy's type check fails): set the value on create.
- Custom queries/mutations and AI routes also live in `a.schema()` ([Functions and APIs](gen2-functions-apis.md#custom-queries-and-mutations), [AI](gen2-ai.md)).
