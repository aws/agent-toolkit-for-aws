"use strict";
const token = location.hash.slice(1);
history.replaceState(null, "", "/");
const el = id => document.getElementById(id);
let accountSetup = null;
let saved = false;
async function api(path, body) {
  const options = {headers: {"X-Sharing-Token": token}, cache: "no-store"};
  if (body) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  if (!response.ok) throw new Error("Page unavailable");
  return response.json();
}
async function choose(choice) {
  el("result").textContent = choice !== "AWS_ACCOUNT" ? "Saving your choice…" :
    accountSetup === "INSTALL" ? "Setting up the AWS sign-in helper. This can take a minute…" : "Checking your selected AWS account…";
  el("sign-in-help").hidden = true;
  if (choice === "AWS_ACCOUNT") el("account").disabled = true;
  try {
    const body = {choice};
    if (choice === "AWS_ACCOUNT") body.awsProfile = el("profile").value.trim() || null;
    const result = await api("/choice", body);
    // A slower answer to an earlier click must not replace the saved choice's message.
    if (saved) return;
    if (result.status === "READY" || result.reasonCode === "OPT_OUT") {
      saved = true;
      el("result").textContent = result.awsAccountId ? `Sharing is saved for AWS account ${result.awsAccountId}. You can close this page.` :
        result.reasonCode === "OPT_OUT" ? "No usage data will be sent. You can close this page." : "Anonymous sharing is saved. You can close this page.";
      document.querySelectorAll("button").forEach(button => {button.disabled = true;});
    } else {
      const messages = {
        SIGN_IN_REQUIRED: "Your AWS sign-in needs attention.",
        CREDENTIALS_UNAVAILABLE: "Your AWS sign-in needs attention.",
        SDK_UNAVAILABLE: "Install the account helper dependencies as described in the telemetry README, then try again.",
        SDK_INSTALL_FAILED: "The AWS sign-in helper could not be installed. Check your network connection and that Python can create virtual environments, then choose Sign in and share again.",
        SDK_INSTALL_TIMEOUT: "Setting up the AWS sign-in helper took too long. Open sharing choices again to retry.",
        PYTHON_VERSION_UNSUPPORTED: "Account sharing needs macOS or Linux with Python 3.10 or newer.",
        CHOICE_BUSY: "Your choice could not be saved while a report was being sent. Choose Sign in and share again.",
        CHOICE_CHANGED: "Your choice changed during setup. Open sharing choices again to continue.",
        CHOICE_EXPIRED: "This page has expired. Open sharing choices again to continue.",
      };
      const inForce = {
        ANONYMOUS: " Anonymous sharing is still on.",
        AWS_ACCOUNT: " Sharing with your current AWS account is still on.",
      };
      const kept = "currentChoice" in result ? inForce[result.currentChoice] || " Nothing is shared until you choose." : "";
      el("result").textContent = (messages[result.reasonCode] || "Your account could not be checked. You can retry or choose another sharing mode.") + kept;
      el("sign-in-help").hidden = result.status !== "SIGN_IN_REQUIRED";
    }
  } catch (_) {
    if (!saved) el("result").textContent = "The page is unavailable. Open sharing choices again; your work can continue.";
  } finally {
    if (choice === "AWS_ACCOUNT" && !saved) el("account").disabled = false;
  }
}
el("account").addEventListener("click", () => choose("AWS_ACCOUNT"));
el("anonymous").addEventListener("click", () => choose("ANONYMOUS"));
el("opt-out").addEventListener("click", () => choose("OPT_OUT"));
api("/state").then(state => {
  el("anonymous-notice").textContent = state.anonymousNotice;
  el("anonymous").disabled = false;
  el("account-section").hidden = !state.accountAvailable;
  el("account-unavailable").hidden = state.accountAvailable;
  accountSetup = state.accountSetup;
  el("account").disabled = !state.accountAvailable || accountSetup === "UNSUPPORTED";
  el("account-setup").textContent =
    accountSetup === "INSTALL" ? "The first time, Sign in and share downloads the AWS sign-in helper into ~/.aws-startup-advisor. It can take a minute." :
    accountSetup === "UNSUPPORTED" ? "Account sharing needs macOS or Linux with Python 3.10 or newer." : "";
  el("account-notice").textContent = state.accountNotice || "";
  el("selected-account").textContent = state.selectedAccount ? `Current selected account: ${state.selectedAccount}` : "";
  el("profile").value = state.selectedProfile || "";
  el("result").textContent = "Select a choice. Closing this page leaves your current choice unchanged.";
}).catch(() => { el("result").textContent = "The page is unavailable. Your work can continue without sharing."; });
