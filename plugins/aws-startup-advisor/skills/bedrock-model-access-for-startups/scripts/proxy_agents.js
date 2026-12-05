'use strict';
// Proxy settings for the skill's calls to AWS. Some networks allow outbound traffic only through a proxy named in
// HTTPS_PROXY or HTTP_PROXY (with NO_PROXY for exceptions): the AWS CLI honors those variables, and the bundled
// AWS SDK doesn't by itself. Node.js can (its http and https agents take the variables through `proxyEnv`, from
// Node.js 22.21 and 24.5), so the skill hands the SDK agents built that way, only when one of the variables is set.
// Without them, or on an older Node.js (which ignores the option), nothing changes: the SDK connects directly.
// HTTPS stays end to end: the proxy sees which host is called, never the signed request, and certificates are
// checked as before.
const http = require('node:http');
const https = require('node:https');

const VARIABLES = Object.freeze(['HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy']);

/**
 * Whether a proxy is named in the environment.
 * @param {object} [env]
 * @returns {boolean}
 */
function proxyConfigured(env = process.env) {
  return VARIABLES.some((name) => typeof env[name] === 'string' && env[name].trim() !== '');
}

/**
 * The agents to give the SDK's NodeHttpHandler: {} when no proxy is named (the SDK's own agents), otherwise
 * { httpAgent, httpsAgent } that follow the proxy variables.
 * @param {object} [env]
 * @returns {{httpAgent?: http.Agent, httpsAgent?: https.Agent}}
 */
function proxyAgents(env = process.env) {
  if (!proxyConfigured(env)) return {};
  const options = { keepAlive: true, maxSockets: 50, proxyEnv: env };
  return { httpAgent: new http.Agent(options), httpsAgent: new https.Agent(options) };
}

module.exports = { proxyAgents, proxyConfigured };
