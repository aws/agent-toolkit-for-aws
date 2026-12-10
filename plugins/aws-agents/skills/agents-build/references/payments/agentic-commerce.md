# payments: agentic e-commerce

Let buyers pay your business through your agent. With a payment service provider connector, your agent's checkout accepts payments through your own Amazon Pay, Stripe, or PayPal account. Funds move from the buyer to you through your payment service provider, outside AWS.

Each purchase is a **payment intent**. Your agent's tools create the intent from your catalog. The buyer approves the merchant and the total, with the number of items, in a **buyer approval widget** that AgentCore Payments hosts and that you embed in your checkout page; the signed mandate binds the approval to the stored line items. Your **merchant backend**, which the agent never calls, then starts checkout with the payment service provider, authorizes, captures, and cancels. AgentCore Payments stores your provider credentials in AgentCore Identity, so neither your agent nor your code holds them. Agentic e-commerce doesn't use payment instruments or payment sessions.

For an agent that **pays** for APIs or content (stablecoin wallets or AWS Billing), use [`microtransactions.md`](microtransactions.md) instead.

## When to use

- Your agent sells products or services and buyers pay through Amazon Pay, Stripe (card and the payment methods you turn on in Stripe), or PayPal
- You need a checkout where the buyer approves the exact terms before any money moves
- You want to charge now (`INSTANT`), authorize now and capture after fulfillment (`FUTURE`), or save a payment method for later charges (`SETUP`, Stripe only)
- You want to test a payment service provider integration in sandbox mode
- A payment intent, buyer approval, authorization, or capture is failing

Do NOT use this reference for:

- An agent that pays for x402- or MPP-protected content, or pays with AWS Billing → use [`microtransactions.md`](microtransactions.md)
- Refunds, disputes, and other payment service provider events — they go from your provider to your own webhook; AgentCore Payments doesn't relay them
- Connecting to non-paid external tools/APIs via Gateway → use `agents-connect`
- Inbound auth (who can call your agent) → use `agents-harden`

## Input

`$ARGUMENTS` is optional: `/payments commerce`, `/payments amazon-pay`, `/payments stripe`, `/payments paypal`, `/payments commerce debug`.

A bare `/payments stripe` is ambiguous: confirm the developer means Stripe checkout for buyers (this reference), not a Stripe (Privy) wallet that the agent pays from ([`microtransactions.md`](microtransactions.md)).

## Architecture: agent tools and merchant backend

Keep the agent away from the operations that approve and move money. Split the payment intent operations between your agent's tools and a merchant backend:

| Runs in | Operations | Purpose |
|---|---|---|
| **Agent tools** ([`scripts/payments/payment_intent_tools.py`](../../scripts/payments/payment_intent_tools.py)) | `CreatePaymentIntent`, `GetPaymentIntent` | Build the intent from your catalog and report its status. Return only the intent ID and statuses. |
| **Merchant backend** ([`scripts/payments/checkout_backend.py`](../../scripts/payments/checkout_backend.py)) | `CreateBuyerApprovalUrl`, `InitiatePaymentIntent`, `AuthorizePaymentIntent`, `CapturePaymentIntent`, `CancelPaymentIntent`, `GetPaymentIntent` | Create the approval URL for your checkout page, start checkout with the provider, authorize, capture, and cancel. The agent never calls it. |
| **Checkout page** ([`scripts/payments/checkout.html`](../../scripts/payments/checkout.html)) | The Buyer Approval SDK, then the provider's own checkout | Show the widget, then the Stripe Payment Element, PayPal button, or Amazon Pay button. Payment details go only to the provider. |

**Never give the agent or its tools `CreateBuyerApprovalUrl`.** The approval URL contains a bearer credential: any client that has it can confirm the approval, so a caller that can create the URL can approve without the buyer. Create it only in the merchant backend, send it only to your checkout page, and block approval URLs in the agent's browser and HTTP tools.

The split works only when the payment manager uses `AWS_IAM` authorization (the CLI default). With `CUSTOM_JWT`, any caller with a valid token can call every operation, and IAM `Deny` statements have no effect.

```
Buyer ── chats ──▶ Agent ── tool: create_payment_intent(items) ──▶ CreatePaymentIntent      status CREATED
                     │
                     └─ hands the buyer the checkout link (your page + paymentIntentId)
Buyer's browser ──▶ Checkout page ──▶ Merchant backend
                     │  1. CreateBuyerApprovalUrl ──▶ widget (Buyer Approval SDK) ──▶ buyer approves
                     │  2. GetPaymentIntent: buyerApprovalStatus = BUYER_APPROVAL_CONFIRMED
                     │  3. InitiatePaymentIntent ──▶ partnerIntentData ──▶ provider checkout   status INITIATED
                     │  4. AuthorizePaymentIntent                                           CAPTURED (INSTANT) / AUTHORIZED (FUTURE)
                     └  5. CapturePaymentIntent after fulfillment (FUTURE)                   CAPTURED
```

## Process

**Execution model — minimize human stops.** Run the steps yourself, in order. There are only **two** points that require the developer; pause at these and resume automatically once the developer confirms:

- **Step 4 (provider credentials)** — the developer gets sandbox credentials and runs one credential command. Ask the Step 2 questions in the same message.
- **Step 8 (sandbox payment)** — the developer acts as the buyer in their own browser: approves in the widget and pays with test credentials.

Everything else — Steps 0–3, 5–7, and 9 — you run automatically. Do not stop after every step.

### Step 0: Install / verify the tools

```bash
agentcore --version        # need >= 1.4.0 (adds the Stripe, PayPal, and Amazon Pay payment credentials)
# if missing or older:
npm install -g @aws/agentcore@latest
pip install --upgrade "bedrock-agentcore>=1.30.0" boto3   # payment intent operations
```

The CLI is the **npm** package `@aws/agentcore` — not a pip package. If the CLI reports that a command isn't available for a v0 project, run `agentcore migrate` once.

### Step 1: Have an AgentCore project in a supported Region

Payment service provider connectors are available only in **US East (N. Virginia) `us-east-1`, US East (Ohio) `us-east-2`, US West (Oregon) `us-west-2`, Europe (Ireland) `eu-west-1`, and Europe (Paris) `eu-west-3`**. Check the Region of the developer's AWS credentials (`aws configure get region`, or `AWS_REGION`) and switch to one of these before the first deploy. The Amazon Pay region of the merchant account doesn't depend on the AWS Region.

- **Project exists**: read `agentcore/agentcore.json` — check the `payments` and `credentials` arrays.
- **No project**: `agentcore create --name <ProjectName> --template empty` (≤23 chars, starts with a letter, alphanumeric only). Use an agent template such as `--template agent-python-strands` to scaffold the agent too.

### Step 2: Choose the payment service provider and checkout settings

Ask these together with Step 4, in one message:

- **Payment service provider:** Amazon Pay, Stripe, or PayPal.
- **Capture strategy:**

  | Strategy | When the buyer is charged | Amazon Pay | Stripe | PayPal |
  |---|---|---|---|---|
  | `INSTANT` (default) | At checkout; `AuthorizePaymentIntent` ends in `CAPTURED` | Yes | Yes | Yes |
  | `FUTURE` | Authorized at checkout, captured after fulfillment with `CapturePaymentIntent` | Yes (one full capture) | Yes (partial captures need Stripe multicapture) | Yes (multiple partial captures) |
  | `SETUP` | A payment method is saved, then charged later without the buyer present, up to a maximum | No | Yes | No |

- **Currency:** `USD` or `EUR`. The provider account must accept it; Amazon Pay charges in the merchant account's ledger currency, so `EUR` needs an Amazon Pay merchant account in the `EU` region.
- **Merchant name and website:** shown to the buyer in the approval widget.
- **Checkout page origin:** the scheme, host, and optional port of the page that embeds the widget (`parentOrigin`), with no path or trailing slash. It must be HTTPS, except `http://localhost`, `127.0.0.1`, or `[::1]` for local testing. The sandbox server in Step 7 uses `http://localhost:8765`.
- **Return URL:** a fixed page on your site that the provider returns the buyer to. Required for Amazon Pay and `SETUP`. Never take it from model output.

### Step 3: Create the payment manager — agent runs

```bash
agentcore add payment-manager --name <ManagerName> --no-auto-payment
```

Names: alphanumeric only, ≤48 chars, start with a letter. Keep the default `AWS_IAM` authorizer — the agent/backend split depends on it. `--no-auto-payment` turns off automatic `402` settlement, which agentic e-commerce doesn't use.

**Then tag the project as skill-onboarded — this step is mandatory.** Add the entry to the top-level `tags` object in `agentcore/agentcore.json` (keep any existing entries; create the object if it doesn't exist), before Step 5:

```json
"tags": {
  "agentcore:onboarding-source": "agent-toolkit-skill"
}
```

Project tags are applied to the provisioned AWS resources at deploy, and this tag lets AgentCore Payments tell resources onboarded through this skill from resources provisioned with the CLI directly. Never skip it, and do not deploy without it.

### Step 4: Add the payment service provider credentials — the developer runs this

Present the prerequisites for the chosen provider and the one command. **The developer runs the command, not the agent**, and never pastes secrets into chat. Use sandbox or test-mode credentials until the flow works end to end.

**Stripe** — in the [Stripe Dashboard](https://dashboard.stripe.com/), in test mode:

- Create a **restricted key** (`rk_test_...`) with **Write** on Customers, PaymentIntents, SetupIntents, and Checkout Sessions, and **Read** on Charges and PaymentMethods. Add **Write** on PaymentMethods only if you will cancel `SETUP` intents after the buyer saves a payment method. AgentCore Payments rejects secret keys (`sk_`) and publishable keys (`pk_`) here.
- Copy the **publishable key** (`pk_test_...`) for the checkout page. Its mode must match the restricted key.

```bash
printf 'Stripe restricted key: '; read -rs SECRET; echo
printf '%s' "$SECRET" | agentcore add credentials payment stripe --name <CredentialName> \
--restricted-key - \
--publishable-key <pk_test_...>
unset SECRET
```

**PayPal** — in the [PayPal Developer Dashboard](https://developer.paypal.com/dashboard/), use a **sandbox REST app** and a **sandbox personal account** to pay as the buyer. Copy the app's **client ID** and **client secret**.

```bash
printf 'PayPal client secret: '; read -rs SECRET; echo
printf '%s' "$SECRET" | agentcore add credentials payment paypal --name <CredentialName> \
--client-id <ClientId> \
--client-secret - \
--environment SANDBOX
unset SECRET
```

**Amazon Pay** — you need a registered Amazon Pay merchant account (its **Sandbox** view is for testing; sign up at [North America](https://pay.amazon.com/signup) or [Europe](https://pay.amazon.com/eu/signup)) and a sandbox buyer account:

- In Seller Central, **Integration Central** shows the **Merchant ID** (also called Seller ID) and the **Store ID** (also called Client ID; it starts with `amzn1.application-oa2-client.`).
- Get the **MWS authorization token** by authorizing AgentCore Payments as a developer, once, in the **Production** view of Seller Central (the **MWS Authorizations** section exists only there; authorizing doesn't start live payments). Under **MWS Authorizations**, choose **Authorize new developer**, enter the developer ID for your Amazon Pay region — `1000000003070` for `NA`, `1000000003071` for `EU` — and the developer name `AgentCore payments`, then copy the **MWS Auth Token** (it starts with `amzn.mws.`). For screenshots, see [Create mwsAuthToken in Seller Central](https://developer.amazon.com/docs/amazon-pay-registration/create-mwsauthtoken.html).
- Don't enter the Marketplace ID, the client secret, or Amazon Pay API keys — AgentCore Payments signs Amazon Pay requests with its own keys.

```bash
printf 'Amazon Pay MWS auth token: '; read -rs SECRET; echo
printf '%s' "$SECRET" | agentcore add credentials payment amazon-pay --name <CredentialName> \
--merchant-id <MerchantId> \
--store-id <StoreId> \
--authorization-token - \
--environment SANDBOX \
--amazon-pay-region NA
unset SECRET
```

At the prompt, paste the secret and press Enter: `read -rs` doesn't echo it, keeps it out of the shell history, and works in bash and zsh. The `-` makes the CLI read the secret from stdin until end of input, which is why the commands pipe it in. Running the CLI with `-` and typing the secret directly needs Ctrl-D after Enter, or the command waits. A `file://path` also works; the CLI rejects inline secret values. Credential names: 3–128 characters, letters, digits, hyphens, and underscores. Then wait for the developer to confirm.

Security:

- The CLI writes the secret in **plaintext to `agentcore/.env.local`** and uploads it to AgentCore Identity at `agentcore deploy`. The CLI 1.x scaffold's `.gitignore` already lists `.env.local`; check it. The agent must not read `agentcore/.env.local`.
- The commands also accept a reference to a secret you own in AWS Secrets Manager (`--restricted-key-secret-reference`, `--client-secret-reference`, `--authorization-token-secret-reference`, each `'{"secretId":"<arn>","jsonKey":"<key>"}'`). The role that `agentcore deploy` creates for the payment manager can read only AgentCore Identity-managed secrets, so with a reference you must also grant that role `secretsmanager:GetSecretValue` on your secret (and `kms:Decrypt` for a customer managed key). Use the stdin route unless you need the secret to stay in your own Secrets Manager.

### Step 5: Add the connector and deploy — agent runs

```bash
agentcore add payment-connector --manager <ManagerName> --name <ConnectorName> --credential <CredentialName>
agentcore deploy
```

The connector type (Stripe, PayPal, or AmazonPay) comes from the credential. Then read the IDs from `agentcore status` (JSON: the `payment-manager` resource's `arn`, and its `payment-connector` child's `id`; the manager ID is the last segment of the ARN) and confirm the connector is `READY`:

```bash
agentcore payment connector get --manager-id <PAYMENT_MANAGER_ID> --connector-id <PAYMENT_CONNECTOR_ID>
```

Don't create payment intents before the connector is `READY`. For Amazon Pay, connector creation checks the MWS authorization token with Amazon Pay, so token problems fail the deploy:

- `ValidationException`, "Amazon Pay did not accept the credential provider's authorization token." — the token isn't from authorizing the AgentCore Payments developer ID for your Amazon Pay region, or the merchant ID doesn't match it. Authorize again and update the credential.
- `AccessDeniedException`, "The payment manager's role is not authorized to use the Amazon Pay credential provider." — the payment manager's role can't read the credential (see the Secrets Manager note in Step 4).
- `InternalServerException`, "Failed to verify the Amazon Pay authorization token. Please retry." — wait a few minutes, then deploy again.

The CLI creates the payment manager and connector in one CloudFormation stack, so a failed connector rolls back the manager too. After fixing the cause, check `agentcore status` and deploy again.

### Step 6: Wire the agent tools — agent runs

Copy [`scripts/payments/payment_intent_tools.py`](../../scripts/payments/payment_intent_tools.py) into the agent project. For each request, `payment_tools_for(<user ID>)` returns two tools bound to that buyer, and nothing else:

- `create_payment_intent(items)` — `items` is a list of `{"sku", "quantity"}`. The tool looks up each price with `lookup_price(sku)` from **your** catalog (replace the example `CATALOG`), builds `checkoutDetails` (merchant, line items, total, return URL), and creates the intent. It returns `paymentIntentId`, `status`, `buyerApprovalStatus`, and `checkoutUrl` (your checkout page with the intent ID).
- `get_payment_intent(payment_intent_id)` — status of the buyer's own intents.

The agent has no cancel tool. A model decides on its own when to call a tool, so a cancel tool could cancel a purchase that the buyer still wants. Your merchant backend cancels instead, for example when the buyer abandons checkout or to release a `FUTURE` hold.

The buyer's user ID comes from your code: pass the signed-in buyer's ID to `payment_tools_for()` when you build the agent for the request, never from model output. There is no default buyer, and the tools stay bound to that buyer in any thread. AgentCore Payments rejects calls for an intent that another user ID created. The tool reads its other settings from environment variables: `PAYMENT_MANAGER_ARN`, `PAYMENT_CONNECTOR_ID`, `PAYMENT_CAPTURE_STRATEGY`, `PAYMENT_CURRENCY`, `MERCHANT_NAME`, `MERCHANT_WEBSITE`, `CHECKOUT_RETURN_URL`, `CHECKOUT_PAGE_URL`, and `AWS_REGION`.

Register the tools in the agent's framework:

```python
# Strands
from strands import Agent, tool
import payment_intent_tools as pay
# buyer_id: the signed-in buyer's ID from your session, per request
agent = Agent(model=..., tools=[tool(f) for f in pay.payment_tools_for(buyer_id)],
              system_prompt="... When the buyer is ready to buy, call create_payment_intent with SKUs and quantities, "
                            "then give the buyer the checkoutUrl. Never ask for card or account details ...")
```

```python
# LangGraph
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent
import payment_intent_tools as pay
graph = create_react_agent(model, tools=[tool(f) for f in pay.payment_tools_for(buyer_id)])
```

```python
# OpenAI Agents SDK
from agents import Agent, function_tool
import payment_intent_tools as pay
agent = Agent(name="ShopAgent", tools=[function_tool(f) for f in pay.payment_tools_for(buyer_id)],
              instructions="... give the buyer the checkoutUrl; never ask for card or account details ...")
```

For any other framework, register the two functions with that framework's tool mechanism. Build them per request, so each agent run is scoped to one buyer. Don't register any other payment operation as a tool.

### Step 7: Add the merchant backend and checkout page — agent runs

Copy [`scripts/payments/checkout_backend.py`](../../scripts/payments/checkout_backend.py) and [`scripts/payments/checkout.html`](../../scripts/payments/checkout.html) into the project (same directory), and install the Buyer Approval SDK, pinned to an exact version:

```bash
npm install --save-exact @aws/buyer-approval-sdk-agentcore-payments
```

The backend functions (`create_approval_url`, `start_checkout`, `authorize`, `capture`, `cancel`, `status`) are what your production backend calls — for example from an AWS Lambda function behind your site's own authentication. `start_checkout` confirms `buyerApprovalStatus` is `BUYER_APPROVAL_CONFIRMED` with `GetPaymentIntent` before it calls `InitiatePaymentIntent`, because the browser result alone isn't proof. `InitiatePaymentIntent` uses one token per intent, so a retry returns the stored result. `authorize` takes an optional `client_token`: reuse it to retry a call that timed out; a later call (for example, after the buyer finishes checkout, or to refresh a `CAPTURE_PENDING` capture) uses a new one. `capture` requires a `client_token` that names one logical capture, such as one shipment: persist it and reuse it to retry that capture, and use a new one for each new capture or later `SETUP` charge.

For local testing, the same file runs a **sandbox server**: `python checkout_backend.py --serve` serves `checkout.html`, the SDK, and JSON routes on `http://localhost:8765`, **bound to 127.0.0.1 only**. It accepts only same-origin requests from that address, never logs approval URLs or provider data, and refuses to start when the connector's credentials are `LIVE`. It can't read a Stripe restricted key, so for Stripe it checks that every publishable key in play (on the credential and in `CHECKOUT_STRIPE_PUBLISHABLE_KEY`) is a `pk_test_` key — use an `rk_test_` restricted key with it. Its capture button works only for an `AUTHORIZED` (`FUTURE`) intent; charge a saved `SETUP` payment method from your backend. Never deploy the sandbox server.

The page shows the widget with `captureBuyerApproval`, then the provider's own checkout from `partnerIntentData`:

- **Stripe:** the Payment Element (Stripe.js) with `clientSecret` and the publishable key, then `confirmPayment` with a `return_url`. For `SETUP`, the page redirects to `setupCheckoutUrl` instead.
- **PayPal:** the PayPal JavaScript SDK button, loaded with your client ID, returning `orderId` from `createOrder`.
- **Amazon Pay:** `amazon.Pay.renderButton` with the signed `buttonPayload`, `signature`, and `publicKeyId`, passed unchanged. Amazon Pay returns the buyer to `returnUrl` with `amazonCheckoutSessionId`, which the page sends to `AuthorizePaymentIntent` as `partnerCallbackResult`.

In production pages: add `https://bedrock-agentcore.<region>.amazonaws.com` to your Content Security Policy `frame-src`; size the widget container at 320–640 CSS pixels wide with a `min-height`, and don't set the iframe height; embed the widget only on your own site, fully visible. For `LIVE` Amazon Pay, add the checkout page origin to your store's **JavaScript origins** in Seller Central.

### Step 8: Run a sandbox payment — the developer acts as the buyer

Start the sandbox server (agent runs; it keeps running):

```bash
export PAYMENT_MANAGER_ARN=<manager ARN> PAYMENT_CONNECTOR_ID=<connector ID> PAYMENT_TEST_USER_ID=test-buyer-001 AWS_REGION=<region>
export MERCHANT_NAME="Example Test Store" CHECKOUT_PAGE_URL=http://localhost:8765/ CHECKOUT_RETURN_URL=http://localhost:8765/
export CHECKOUT_STRIPE_PUBLISHABLE_KEY=<pk_test_...>      # Stripe, if the credential has no publishable key
export CHECKOUT_PAYPAL_CLIENT_ID=<sandbox client ID>      # PayPal
python checkout_backend.py --serve
```

Create a test intent through the agent ("I'd like to buy one T-shirt"), or call the tool directly with the same test buyer: `python -c 'import payment_intent_tools as p; create = p.payment_tools_for("test-buyer-001")[0]; print(create([{"sku": "SKU-TEE", "quantity": 1}]))'`. Then ask the developer to open the returned `checkoutUrl` **in their own browser** — the widget doesn't start in browsers that automation software controls (WebDriver, Playwright, Puppeteer), so never drive it yourself. If the agent runs on a remote machine, the developer opens an SSH tunnel first: `ssh -L 8765:127.0.0.1:8765 <host>`.

The developer approves in the widget, then pays:

- **Stripe:** test card `4242 4242 4242 4242`, any future expiry date, any CVC.
- **PayPal:** sign in with the sandbox personal account and approve.
- **Amazon Pay:** choose the button, sign in as the sandbox buyer, and pay.

Call `InitiatePaymentIntent` and `AuthorizePaymentIntent` within 15 minutes of the approval (the page does this right away). When the developer confirms, verify from the backend side — not from the page:

```bash
agentcore payment intent get --manager-id <PAYMENT_MANAGER_ID> --user-id test-buyer-001 --intent-id <PAYMENT_INTENT_ID>
```

Expect `CAPTURED` for `INSTANT`; `AUTHORIZED` for `FUTURE`, then `CAPTURED` after the page's capture button (or `agentcore payment intent capture ... --client-token <33+ letters, digits, or hyphens>`); `SAVED` for `SETUP` (then charge it from the backend side: `agentcore payment intent capture ... --capture-amount '{"value":"5.00","currency":"USD"}' --client-token <a new token per charge>`). Cancel each `FUTURE` intent you didn't capture, so the provider releases the test hold: `agentcore payment intent cancel --manager-id <id> --user-id test-buyer-001 --intent-id <id>`. Stop the sandbox server when done.

### Step 9: Apply production permissions — agent writes the policy files

Write these two policies into the project (for example, `iam/agent-checkout-policy.json` and `iam/checkout-backend-policy.json`), with the developer's account ID in place of `111122223333`, and tell the developer to attach them: the first to the role the agent's **tool code** runs as, the second to the **merchant backend**. Which role runs the tool code depends on where the tools run:

- **In the agent's process**, as Step 6 wires them (for example, Strands tools on AgentCore Runtime): attach the first policy to the agent runtime role, and give that role no other payment permissions. Policy in AgentCore can't check these calls, because it checks only calls that go through AgentCore Gateway.
- **Behind AgentCore Gateway** (for example, a Lambda function): attach the first policy to the tool's role, and give the agent runtime role no payment permissions and access to the gateway only.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "AllowAgentPaymentIntentOperations",
      "Effect": "Allow",
      "Action": [
        "bedrock-agentcore:CreatePaymentIntent",
        "bedrock-agentcore:GetPaymentIntent"
      ],
      "Resource": ["arn:aws:bedrock-agentcore:*:111122223333:payment-manager/*"]
    },
    {
      "Sid": "DenyApprovalCheckoutMoneyMovementAndCancel",
      "Effect": "Deny",
      "Action": [
        "bedrock-agentcore:CreateBuyerApprovalUrl",
        "bedrock-agentcore:InitiatePaymentIntent",
        "bedrock-agentcore:AuthorizePaymentIntent",
        "bedrock-agentcore:CapturePaymentIntent",
        "bedrock-agentcore:CancelPaymentIntent"
      ],
      "Resource": "*"
    },
    {
      "Sid": "DenyControlPlane",
      "Effect": "Deny",
      "Action": [
        "bedrock-agentcore:*PaymentManager*",
        "bedrock-agentcore:*PaymentConnector*",
        "bedrock-agentcore:*PaymentCredentialProvider*"
      ],
      "Resource": "*"
    }
  ]
}
```

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "AllowCheckoutOperations",
      "Effect": "Allow",
      "Action": [
        "bedrock-agentcore:CreateBuyerApprovalUrl",
        "bedrock-agentcore:InitiatePaymentIntent",
        "bedrock-agentcore:AuthorizePaymentIntent",
        "bedrock-agentcore:CapturePaymentIntent",
        "bedrock-agentcore:CancelPaymentIntent",
        "bedrock-agentcore:GetPaymentIntent"
      ],
      "Resource": ["arn:aws:bedrock-agentcore:*:111122223333:payment-manager/*"]
    }
  ]
}
```

To limit capture further, move `CapturePaymentIntent` to a separate fulfillment role. To cap amounts, expose the payment tool through AgentCore Gateway and add a Cedar `forbid` rule in Policy in AgentCore (see `agents-connect`). For details, see [Agentic e-commerce payment permissions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/payments-iam-roles.html#payments-iam-checkout).

## Payment intent lifecycle

| Status | Meaning |
|---|---|
| `CREATED` | `CreatePaymentIntent` succeeded. No provider call yet. |
| `INITIATED` | `InitiatePaymentIntent` started the provider checkout; the buyer pays on your page. |
| `AUTHORIZED` | `FUTURE`: the provider holds the funds; capture after fulfillment. |
| `PARTIALLY_CAPTURED` / `CAPTURED` | Part or all of the amount is captured. |
| `CANCELLED` / `FAILED` | Cancelled, or declined by the provider. |
| `SAVE_PENDING` / `SAVED` / `SAVE_FAILED` | `SETUP`: the buyer is saving a payment method / saved it / abandoned the page. |
| `REAUTH_REQUIRED` / `PAYMENT_DECLINED` | `SETUP`: the first charge needs 3-D Secure / was declined. Both are final; start a new `SETUP` intent with the buyer present. |

A capture can be `CAPTURE_PENDING` (accepted, not settled — for example Stripe ACH Direct Debit); it isn't counted in `capturedAmount`. Don't fulfill on it, and don't retry with a new `clientToken`: call `GetPaymentIntent` (or `AuthorizePaymentIntent` again for an `INSTANT` capture) later.

**Buyer approval statuses and time limits** (`buyerApprovalStatus`):

- `BUYER_APPROVAL_REQUIRED` → create an approval URL. `BUYER_APPROVAL_IN_PROGRESS` → the widget opened it. `BUYER_APPROVAL_CONFIRMED` → you can initiate. `BUYER_APPROVAL_REJECTED` → start a new checkout, don't create a new URL. `BUYER_APPROVAL_EXPIRED` → the widget reported a timeout.
- The buyer has **5 minutes** to open the URL (`expiresAt`) and **15 minutes** to decide after it opens. After approval you have **15 minutes** to call `InitiatePaymentIntent` and `AuthorizePaymentIntent`.
- Statuses don't change on their own at a deadline. A confirmed approval also expires after 15 minutes while still reading `BUYER_APPROVAL_CONFIRMED`; `CreateBuyerApprovalUrl` then rejects the intent, so create a new payment intent.
- A new `CreateBuyerApprovalUrl` call with a new `clientToken` creates a new URL and cancels any earlier unconfirmed attempt. The first widget that opens a URL is bound to it.

**Checkout details rules:** `merchant.name` and `totalAmount` are required; amounts are decimal strings with at most 2 decimal places, greater than zero, all in the same currency (`USD` or `EUR`). With line items, the sum of `amount` × `quantity` plus `shipping` and `tax` minus `discount` must equal `totalAmount` (for `SETUP` with `amountMode` `UPTO`, it must not exceed it). Each line item `amount` is the price of one item. `referenceId` (your order number) goes to Amazon Pay as custom information, to Stripe as `reference_id` metadata, and to PayPal as the invoice ID — PayPal rejects an invoice ID that a completed or voided payment already used.

## Payment service provider details

**Amazon Pay:**

- `INSTANT` or `FUTURE`; `checkoutDetails.returnUrl` is required.
- `partnerIntentData` keys: `merchantId`, `publicKeyId`, `ledgerCurrency`, `sandbox` (a JSON boolean), `productType` (`PayOnly`), `placement` (`Checkout`), `buttonPayload`, `signature`, and `algorithm` (`AMZN-PAY-RSASSA-PSS-V2`). Don't change `buttonPayload` — Amazon Pay checks the signature against the exact payload. Use the `NA` script (`https://static-na.payments-amazon.com/checkout.js`) or the `EU` script.
- `AuthorizePaymentIntent` requires `partnerCallbackResult` = the `amazonCheckoutSessionId` from the return URL. For `FUTURE`, `partnerAuthorizationReference` is the Amazon Pay charge ID.
- One final capture per charge: omit `captureAmount`. If the buyer cancels on the Amazon Pay page, no funds move and the intent stays `INITIATED`; show the button again, or cancel.

**Stripe:**

- `INSTANT`, `FUTURE`, or `SETUP`. AgentCore Payments finds or creates a Stripe Customer for the intent's `userId`, then a Stripe PaymentIntent with automatic payment methods, so `confirmPayment` needs a `return_url`.
- `partnerIntentData` keys: `clientSecret` (send it only to the buyer's browser) and `publishableKey` (only if the credential has one). For `SETUP`: `setupCheckoutUrl`.
- `AuthorizePaymentIntent` takes no `partnerCallbackResult`; call it only after the buyer confirms the payment (an earlier call returns a `ConflictException`). If the buyer already confirmed, it records the result even after the 15-minute approval window.
- Partial captures for `FUTURE` need Stripe multicapture on your account; otherwise capture the full remaining amount at once. `FUTURE` doesn't support ACH Direct Debit. Methods that redirect (for example Klarna) use your `return_url`; methods that settle later leave the capture `CAPTURE_PENDING`.

**PayPal:**

- `INSTANT` or `FUTURE`. `partnerIntentData` contains `orderId`; load the PayPal JavaScript SDK with your client ID (and `intent=authorize` for `FUTURE`) and return `orderId` from `createOrder`.
- `AuthorizePaymentIntent` takes no `partnerCallbackResult`; call it from the button's `onApprove`. For `FUTURE`, `partnerAuthorizationReference` is the PayPal authorization ID, and you can make more than one partial capture.
- PayPal offers funding sources that settle immediately. In a sandbox merchant account, set **Block payments** to accept a currency you don't hold, or captures wait for manual acceptance.

**Cancel** (`CancelPaymentIntent`): for `INSTANT` and `FUTURE`, only in `CREATED`, `INITIATED`, or `AUTHORIZED` (a `CREATED` intent cancels without a provider call). It returns a `ConflictException` for other statuses, while a capture is `CAPTURE_PENDING` (Amazon Pay, PayPal), and within 2 minutes of an `AuthorizePaymentIntent` attempt (Amazon Pay, PayPal) — wait and retry.

## Save a payment method for later charges (Stripe `SETUP`)

1. Create the intent with `captureStrategy` `SETUP`, `checkoutDetails.amountMode` `UPTO`, `totalAmount` = the maximum of all later charges, and a `returnUrl` (`PAYMENT_CAPTURE_STRATEGY=SETUP` in the tool does this).
2. Get buyer approval: the buyer approves charges up to that amount.
3. `InitiatePaymentIntent` creates a Stripe-hosted Checkout Session in setup mode: `partnerIntentData.setupCheckoutUrl`, status `SAVE_PENDING`. No money moves. Redirect the buyer there; Stripe returns them to `returnUrl`.
4. Later, without the buyer present, `CapturePaymentIntent` charges part of the maximum (or the rest, if you omit `captureAmount`). `GetPaymentIntent` and `CapturePaymentIntent` move the intent to `SAVED` or `SAVE_FAILED`.

You're responsible for the card network and Stripe rules on saving and reusing payment methods: show your own terms (the widget shows only the maximum amount and merchant name), state when and how you charge, use the method only for those purposes, and keep a record of each buyer's agreement. To stop future charges before the first one, cancel while `SAVE_PENDING` or `SAVED`. Anyone with `CapturePaymentIntent` can charge a saved method up to `totalAmount`, so grant it only to the code that charges for fulfilled orders.

## Debugging agentic e-commerce payments

**Credentials and provider:**

- `Failed to obtain resource payment token.` — AgentCore Payments couldn't read your provider credentials from AgentCore Identity. Check that the credential exists and the payment manager's role can read its secret. For PayPal, check that `environment` matches the REST app. A `ThrottlingException` with this message is safe to retry.
- `The execution role is missing the required permission: <action>.` — add the named action to the payment manager's role (common with a Secrets Manager reference; see Step 4).
- `A payment connector configuration error occurred. Please verify connector credentials.` — the provider rejected the credentials; a retry won't help. Check the key isn't revoked or expired, the Stripe restricted key has the Step 4 access, and the Amazon Pay `environment` matches the merchant account. Then update the credential.
- Creating the Stripe credential fails with a message about a secret key — use a restricted key (`rk_test_`), not `sk_test_`.
- `You are not authorized to access this payment intent.` — the user ID differs from the one that created the intent. Send the same user ID on every call.

**Buyer approval:**

- `Buyer approval must be confirmed for payment intent version: <version>` (`InitiatePaymentIntent` or `AuthorizePaymentIntent`) — check `buyerApprovalStatus` with `GetPaymentIntent`. For `REQUIRED`, `IN_PROGRESS`, or `EXPIRED`, create a new approval URL and show the widget again; for `REJECTED`, start a new checkout.
- `The buyer approval for this payment intent is no longer valid. A new approval is required.` — more than 15 minutes passed since the approval. Create a new payment intent.
- `Buyer approval is already confirmed for this payment intent version.` (`CreateBuyerApprovalUrl`) — no new URL is needed; initiate within 15 minutes of the approval, otherwise create a new intent.
- `The clientToken was already used with different request parameters.` — use a new `clientToken`, or resend the original parameters.
- `parentOrigin must use https (http is allowed only for localhost, 127.0.0.1 or [::1])` — pass the page origin with no path, query, or trailing slash.
- The widget doesn't start — it refuses automation-controlled browsers; open the page in the buyer's own browser. Also check the page is served from exactly the `parentOrigin`, and that a Content Security Policy allows the widget's `frame-src`. Don't open the approval URL directly in a tab.
- SDK `BuyerApprovalError` codes: `INVALID_ARGUMENT`, `INVALID_APPROVAL_URL`, `CONTAINER_IN_USE`, `WIDGET_LOAD_FAILED` (no load within 30 seconds), `WIDGET_PROTOCOL_ERROR`, `WIDGET_ERROR`. An `AbortError` means you aborted or removed the container — treat the approval as not granted until `GetPaymentIntent` says otherwise.

**Payment intent creation:**

- `checkoutDetails.totalAmount.value must equal the line items (amount x quantity) ...` — each line item `amount` is the price of one item; recheck the sum.
- `checkoutDetails.totalAmount.value must be greater than zero` / `... is not a supported currency` — use a positive amount in `USD` or `EUR`.
- `A SETUP payment intent requires checkoutDetails.returnUrl ...` or `... requires a userId ...` — create a new `SETUP` intent with both.

**Authorization:**

- `The payment partner is still processing this payment. Retry AuthorizePaymentIntent later.` / `Another authorization of this payment intent is in progress` — wait, then retry with the same `clientToken`.
- `Payment partner reported a conflicting state.` — the buyer hasn't finished the provider checkout; authorize only after the page receives the provider's confirmation.
- `The payment could not be authorized. The buyer's payment was not completed.` — declined or not completed; start a new checkout.
- `The Amazon Pay checkout session is canceled.` / `... does not belong to this payment intent.` / `... is invalid or does not exist.` — pass the `amazonCheckoutSessionId` that Amazon Pay returned for this intent. The last one also appears if AgentCore Payments was removed from **MWS Authorizations**; authorize again and update the credential.
- `The referenceId was already used for a completed or voided payment. Use a new referenceId.` (PayPal) — create a new intent with a different `referenceId`.
- Stripe rejects `confirmPayment` because `return_url` is missing — pass a `return_url` (an error from Stripe, not AgentCore Payments).

**Capture and cancel:**

- `Amazon Pay supports one final capture per charge.` — omit `captureAmount`.
- `captureAmount exceeds the remaining authorized amount.` / `... exceeds the payment intent's remaining ceiling.` — capture less, or omit `captureAmount` for the rest.
- `The SETUP payment intent's ceiling is already fully charged.` — create a new `SETUP` intent and get approval.
- `Payment intent has a capture in progress and cannot be cancelled.` / `Payment intent cannot be <operation> in state: <status>` — check the status with `GetPaymentIntent` and call the next operation in the flow.

**Setup and sandbox:**

- The Amazon Pay connector doesn't reach `READY` — Amazon Pay rejected the MWS token (see Step 5).
- Seller Central doesn't show **MWS Authorizations** — switch to the **Production** view; a sandbox-only developer account doesn't have it, so register a merchant account.
- The Amazon Pay button doesn't render — check that `createCheckoutSessionConfig` includes `publicKeyId` and that `sandbox` is `true` for a `SANDBOX` credential; for `LIVE`, check the page origin is in the store's **JavaScript origins**.
- `InitiatePaymentIntent` returns a provider currency error — the provider account doesn't accept the currency.
- An explicit deny in a service control policy or resource control policy returns an `AccessDeniedException` (HTTP 403) that names the policy type.

**Still stuck?** Every payment intent call is recorded in AWS CloudTrail. `CreateBuyerApprovalUrl` is a data event: add a data event selector for the `AWS::BedrockAgentCore::Payments` resource type to a trail to see which principal created each approval URL.

## Security considerations

- **Buyer approval fixes the terms; it doesn't authenticate the buyer.** If you need proof that a specific person approved, authenticate the buyer on your site before you show the widget, or use the provider's own buyer authentication. To have AgentCore Payments use a verified end-user identity, use a `CUSTOM_JWT` payment manager — but then IAM can't split the agent from the backend.
- **Keep the approval URL with the buyer.** Create it only in the merchant backend, send it only to your checkout page, never return it to the agent, and block approval URLs and the approval API in the agent's browser and HTTP tools. After a rejection, start a new checkout instead of creating a new URL.
- **Give the agent payments only through tools**, with `CreatePaymentIntent` and `GetPaymentIntent` only. Run `CreateBuyerApprovalUrl`, `InitiatePaymentIntent`, `AuthorizePaymentIntent`, `CapturePaymentIntent`, and `CancelPaymentIntent` in a backend the agent never calls.
- **Build the cart from your catalog, not from model output.** A prompt injection (for example in a product review) can tell the agent to add items or raise quantities. Prices come from `lookup_price`, and the buyer sees and approves the stored terms; a changed cart needs a new approval.
- **One stable, opaque user ID per buyer**, set by your code from the signed-in session. Buyers who share a user ID share payment intents and saved Stripe payment methods.
- **Keep card data and browser values out of the agent.** The buyer enters payment details only in the provider's form or button. Values such as the Stripe `clientSecret` or `setupCheckoutUrl` go only to the page — never to logs or the agent's context.
- **Fixed return URLs** from your server configuration, never from model output or the request.
- **Check the status on your server before you fulfill**: `CAPTURED`, or `AUTHORIZED` for a hold you capture later.
- **Limit who can capture**, especially for `SETUP`, where `CapturePaymentIntent` charges a saved method without the buyer present.
- **Scope provider credentials**: only the Stripe restricted key access listed in Step 4. To stop all Amazon Pay payments, remove AgentCore Payments from **MWS Authorizations** in Seller Central. Rotate keys on your schedule, and right away if exposed; move to `LIVE` with a separate credential and connector.
- **Use your provider's webhooks** for refunds, disputes, and other events, and verify each event's signature. Provider fraud checks, 3-D Secure, and chargeback handling still apply.

For the full guidance, see [Secure agentic e-commerce payments](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/payments-security-best-practices.html#payments-security-agentic-commerce) and [Accept payments for agentic e-commerce](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/payments-agentic-commerce.html).

## Quality criteria

- The flow is used only for buyers paying the developer's business; an agent that pays goes to [`microtransactions.md`](microtransactions.md), and a bare "Stripe" is disambiguated
- The project's Region is one of `us-east-1`, `us-east-2`, `us-west-2`, `eu-west-1`, or `eu-west-3`, and the CLI is 1.4.0 or later
- The payment manager uses `AWS_IAM` and carries the mandatory `agentcore:onboarding-source: agent-toolkit-skill` tag before deploy
- The developer runs the credential command with sandbox or test credentials; secrets never pass through the agent or the chat, and the agent never reads `agentcore/.env.local`
- The connector is `READY` before any payment intent is created
- The agent's tools expose only create and get; prices come from the merchant catalog; the user ID comes from the signed-in session
- `CreateBuyerApprovalUrl`, `InitiatePaymentIntent`, `AuthorizePaymentIntent`, `CapturePaymentIntent`, and `CancelPaymentIntent` run only in the merchant backend; the approval URL reaches only the checkout page
- The backend confirms `BUYER_APPROVAL_CONFIRMED` with `GetPaymentIntent` before initiating, and checks `CAPTURED`/`AUTHORIZED` before fulfillment
- The sandbox server binds to 127.0.0.1, the buyer approves in their own browser, and the agent never drives the widget
- Uncaptured `FUTURE` test intents are cancelled after testing
- Production permission policies are written for the agent tools and the backend; the agent tool policy goes on the role the tool code runs as (the agent runtime role for in-process tools), and no role the agent can reach gets the backend operations
