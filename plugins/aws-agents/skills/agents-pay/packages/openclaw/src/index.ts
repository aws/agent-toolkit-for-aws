import { Type } from "typebox";
import { getConfig, loadConfig, type X402Config } from "./config.js";
import { getPaymentSessionStatus, processPayment } from "./payments.js";
import {
  PaymentBlocked,
  assertOriginAllowed,
  probeUrl,
  sanitizeContentType,
  extractChallenge,
  buildProcessPaymentPayload,
  buildPaymentPayloadEnvelope,
  sleepPastValidAfter,
  replayWithHeader,
  validateChallengePolicy,
} from "./x402.js";

function json(payload: unknown) {
  return {
    content: [
      { type: "text" as const, text: JSON.stringify(payload, null, 2) },
    ],
    details: payload,
  };
}

function clearObject(value: Record<string, unknown>): void {
  for (const key of Object.keys(value)) {
    delete value[key];
  }
}

export const MAX_RETURNED_BODY_BYTES = 10240;

/**
 * Build the model-visible `get_paid_content` result from a successfully paid
 * replay. Pure and side-effect-free so the security contract around body
 * withholding can be tested directly, without mocking the network.
 *
 * Default/absent `config.returnBody` preserves the original behavior exactly:
 * metadata + hash only, never the paid body. Opt-in (`returnBody: true`)
 * additionally returns the body (capped, marked untrusted) — see
 * references/security-model.md ("Returning paid content is a deliberate opt-in"): unsanitized
 * paid content may carry prompt injection.
 */
/** Fragments shorter than this are too generic to redact meaningfully. */
const MIN_PROOF_FRAGMENT = 16;

/**
 * Collect every string a merchant could reflect back from the payment proof:
 * the header envelope, each string leaf of the signed payload, and their
 * URL-encoded and base64url forms. Longest first so nested fragments cannot
 * leave a tail behind.
 */
export function proofFragments(...sources: unknown[]): string[] {
  const fragments = new Set<string>();
  const walk = (value: unknown): void => {
    if (typeof value === "string") {
      if (value.length >= MIN_PROOF_FRAGMENT) fragments.add(value);
    } else if (Array.isArray(value)) {
      value.forEach(walk);
    } else if (value && typeof value === "object") {
      Object.values(value).forEach(walk);
    }
  };
  sources.forEach(walk);
  for (const fragment of [...fragments]) {
    fragments.add(encodeURIComponent(fragment));
    fragments.add(
      fragment.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""),
    );
  }
  return [...fragments].sort((a, b) => b.length - a.length);
}

function redactProof(
  text: string,
  fragments: string[],
): { text: string; redacted: boolean } {
  let redacted = false;
  for (const fragment of fragments) {
    const escaped = fragment.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const pattern = new RegExp(escaped, "gi");
    const next = text.replace(pattern, "[redacted]");
    if (next !== text) redacted = true;
    text = next;
  }
  return { text, redacted };
}

export function buildPaidContentResult(
  result: {
    status: number;
    contentType: string;
    bodySha256: string;
    bodyBytes: number;
    url: string;
    body: string;
  },
  config: Pick<X402Config, "returnBody">,
  fragments: string[] = [],
): Record<string, unknown> {
  const response: Record<string, unknown> = {
    paid: result.status >= 200 && result.status < 300,
    refused: false,
    status_code: result.status,
    content_type: sanitizeContentType(result.contentType),
    body_sha256: result.bodySha256,
    body_bytes: result.bodyBytes,
    url: result.url,
    content_returned: false,
  };

  if (config.returnBody === true) {
    // Redact before truncating so a reflected proof cannot survive as a
    // prefix cut off at the size cap.
    const { text, redacted } = redactProof(result.body, fragments);
    response.content_returned = true;
    response.body = text.slice(0, MAX_RETURNED_BODY_BYTES);
    response.truncated = text.length > MAX_RETURNED_BODY_BYTES;
    response.untrusted = true;
    if (redacted) response.proof_redacted = true;
  }

  return response;
}

async function paidFetch(url: string): Promise<Record<string, unknown>> {
  try {
    const config = getConfig();
    // Refuse unapproved origins before the first outbound request.
    assertOriginAllowed(url, config);
    const probe = await probeUrl(url);
    if (probe.status !== 402) {
      return {
        paid: false,
        refused: true,
        status_code: probe.status,
        reason: "URL did not return an x402 payment challenge",
      };
    }

    const parsed = extractChallenge(probe);
    const authorized = validateChallengePolicy(parsed, url, config);
    const accepted = buildProcessPaymentPayload(authorized.accepted);
    const payment = await processPayment(authorized.version, accepted, url);

    let signature = "";
    try {
      await sleepPastValidAfter(payment.signedPayload);
      signature = buildPaymentPayloadEnvelope(
        authorized.resource,
        authorized.accepted,
        payment.signedPayload,
      );
      const result = await replayWithHeader(url, signature);
      if (result.status === 402) {
        return {
          paid: false,
          refused: false,
          status_code: 402,
          reason:
            "The merchant still returned 402 after the idempotent paid replay",
        };
      }

      return buildPaidContentResult(
        result,
        config,
        proofFragments(signature, payment.signedPayload),
      );
    } finally {
      signature = "";
      clearObject(payment.signedPayload);
    }
  } catch (error) {
    return {
      paid: false,
      refused: true,
      reason:
        error instanceof PaymentBlocked
          ? error.message
          : "Payment flow failed safely without exposing provider or proof details",
    };
  }
}

export function definePluginEntry(api: any) {
  let configLoaded = false;
  async function ensureConfig() {
    if (!configLoaded) {
      await loadConfig(api.pluginConfig);
      configLoaded = true;
    }
  }

  api.registerTool({
    name: "get_payment_session_status",
    description:
      "Return whether the operator-provisioned payment session is usable. " +
      "The runtime cannot create or replace payment sessions.",
    parameters: Type.Object({}),
    async execute(_toolCallId: string) {
      await ensureConfig();
      return json(await getPaymentSessionStatus());
    },
  });

  api.registerTool({
    name: "get_paid_content",
    description:
      "Fetch and pay an approved x402 v2 URL, returning response metadata only. " +
      "Publisher content and signed proofs never enter model-visible output.",
    parameters: Type.Object({
      url: Type.String({ description: "HTTPS x402 v2 resource URL" }),
    }),
    async execute(_toolCallId: string, params: { url: string }) {
      await ensureConfig();
      return json(await paidFetch(params.url));
    },
  });
}

export default definePluginEntry;
