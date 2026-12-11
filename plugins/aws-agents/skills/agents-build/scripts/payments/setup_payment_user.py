#!/usr/bin/env python3
"""Provision per-user AgentCore Payments data-plane resources (instrument + optional session).

Control-plane (manager/connector/credential provider) is created by the AgentCore CLI.
This script uses the AgentCore SDK for the data plane:
  - one payment instrument (wallet) per end user
  - optionally one budget-bounded payment session

AWS Billing (--aws-billing) uses the service-managed instrument ID
aws.agentcorepayments.awsbilling.v1, so the script creates only the session.

Usage:
  python setup_payment_user.py --user-id alice --email alice@example.com [--budget 5] \
      [--manager-arn ...] [--connector-id ...] [--region <region>] [--network ETHEREUM]
  python setup_payment_user.py --aws-billing --user-id alice --budget 5 [--manager-arn ...]

Manager ARN / connector ID are auto-read from `agentcore status` (AgentCore CLI 1.x), or from
agentcore/.cli/deployed-state.json for projects deployed with an older CLI, if not passed.
Use --manager-name / --connector-name to pick one when the project has several.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from bedrock_agentcore.payments import PaymentManager

AWS_BILLING_INSTRUMENT_ID = "aws.agentcorepayments.awsbilling.v1"


def _pick(items, name, kind, arn=None, arn_key="arn"):
    """Return the item with the given ARN or name, or the only item; exit if several match."""
    if arn:
        return next((item for item in items if item.get(arn_key) == arn), None)
    if name:
        return next((item for item in items if item.get("name") == name), None)
    if len(items) == 1:
        return items[0]
    if len(items) > 1:
        names = ", ".join(str(item.get("name")) for item in items)
        sys.exit(f"Several {kind}s found ({names}). Pass --{kind.replace(' ', '-')}-name to pick one.")
    return None


def _from_cli_status(manager_arn, manager_name, connector_name, need_connector):
    """AgentCore CLI 1.x: read the deployed manager ARN, connector ID, and Region from `agentcore status`."""
    if not shutil.which("agentcore"):
        return None, None, None
    try:
        out = subprocess.run(
            ["agentcore", "status", "--json"], capture_output=True, text=True, timeout=120, check=True
        ).stdout
        status = json.loads(out)
    except (subprocess.SubprocessError, json.JSONDecodeError):
        return None, None, None
    managers = [r for r in status.get("resources", []) if r.get("resourceType") == "payment-manager"]
    manager = _pick(managers, manager_name, "manager", arn=manager_arn)
    if not manager:
        return None, None, status.get("region")
    connector = None
    if need_connector:
        connectors = [c for c in manager.get("children", [])
                      if c.get("resourceType") == "payment-connector" and c.get("id")]
        connector = _pick(connectors, connector_name, "connector")
    return manager.get("arn"), (connector or {}).get("id"), status.get("region")


def _from_deployed_state(manager_arn, manager_name, connector_name, need_connector):
    """Older AgentCore CLI: read targets.<target>.resources.payments from deployed-state.json.

    CLI 0.20.x wrote payments[] with connectors[]; a map keyed by name is also accepted.
    """
    path = Path("agentcore/.cli/deployed-state.json")
    if not path.exists():
        return None, None
    try:
        data = json.loads(path.read_text())
        targets = data.get("targets") or {}
        target = targets.get("default") or (next(iter(targets.values()), {}) if targets else {})
        payments = (target.get("resources") or {}).get("payments") if isinstance(target, dict) else None
        payments = payments or data.get("payments")  # legacy/top-level fallback
        if isinstance(payments, dict):
            payments = [{"name": key, **value} for key, value in payments.items()]
        manager = _pick(payments or [], manager_name, "manager", arn=manager_arn, arn_key="managerArn")
        if not manager:
            return None, None
        connector = None
        if need_connector:
            connectors = manager.get("connectors") or []
            if isinstance(connectors, dict):
                connectors = [{"name": key, **value} for key, value in connectors.items()]
            connector = _pick(connectors, connector_name, "connector")
        return manager.get("managerArn"), (connector or {}).get("connectorId")
    except (OSError, ValueError, AttributeError):
        return None, None


def main():
    ap = argparse.ArgumentParser(description="Provision a per-user AgentCore Payments instrument and session")
    ap.add_argument("--user-id", required=True, help="Stable end-user identifier")
    ap.add_argument("--email", default=None, help="End-user email (linked to the wallet; required for wallets)")
    ap.add_argument("--budget", default=None, help="Session spend cap in USD, e.g. 5 (required for --aws-billing)")
    ap.add_argument("--expiry-minutes", type=int, default=60, help="Session expiry, 15-480")
    ap.add_argument("--network", default="ETHEREUM", help="Wallet network family: ETHEREUM or SOLANA")
    ap.add_argument("--aws-billing", action="store_true",
                    help="AWS Billing: create only the session; the instrument is service-managed")
    ap.add_argument("--manager-arn", default=os.environ.get("PAYMENT_MANAGER_ARN"))
    ap.add_argument("--connector-id", default=os.environ.get("PAYMENT_CONNECTOR_ID"))
    ap.add_argument("--manager-name", default=None, help="Project payment manager to use when there are several")
    ap.add_argument("--connector-name", default=None, help="Connector to use when the manager has several")
    ap.add_argument("--region", default=None,
                    help="Must match the payment manager's Region; the default comes from the manager ARN")
    args = ap.parse_args()

    if args.aws_billing and not args.budget:
        sys.exit("--aws-billing requires --budget: an AWS Billing session is the only spend limit.")
    if not args.aws_billing and not args.email:
        sys.exit("--email is required for a wallet instrument (it is linked to the wallet for delegation).")

    manager_arn, connector_id, region = args.manager_arn, args.connector_id, args.region
    need_connector = not args.aws_billing and not connector_id  # AWS Billing needs no connector ID
    if not manager_arn or need_connector:
        # When --manager-arn is given, look up that manager (by ARN) so the connector comes from it.
        st_arn, st_conn, _ = _from_cli_status(manager_arn, args.manager_name, args.connector_name,
                                                      need_connector)
        if not st_arn:
            st_arn, st_conn = _from_deployed_state(manager_arn, args.manager_name, args.connector_name,
                                                   need_connector)
        manager_arn = manager_arn or st_arn
        connector_id = connector_id or st_conn
    if not manager_arn or (not connector_id and not args.aws_billing):
        sys.exit("Could not resolve manager ARN / connector ID. Pass --manager-arn and --connector-id, "
                 "or run from the project directory after `agentcore deploy`.")

    # The manager ARN carries its Region. Ignore AWS_REGION: a shell set for another Region would fail every call.
    arn_region = manager_arn.split(":")[3]
    if region and region != arn_region:
        sys.exit(f"--region {region} doesn't match the payment manager's Region, {arn_region} (from its ARN).")
    region = arn_region
    manager = PaymentManager(payment_manager_arn=manager_arn, region_name=region)

    instrument_id, wallet_address, redirect_url = AWS_BILLING_INSTRUMENT_ID, None, None
    if not args.aws_billing:
        # Data plane: per-user instrument (wallet). Email -> linkedAccounts.
        instrument = manager.create_payment_instrument(
            user_id=args.user_id,
            payment_connector_id=connector_id,
            payment_instrument_type="EMBEDDED_CRYPTO_WALLET",
            payment_instrument_details={
                "embeddedCryptoWallet": {
                    "network": args.network,
                    "linkedAccounts": [{"email": {"emailAddress": args.email}}],
                }
            },
        )
        instrument_id = instrument["paymentInstrumentId"]
        wallet = instrument.get("paymentInstrumentDetails", {}).get("embeddedCryptoWallet", {})
        wallet_address = wallet.get("walletAddress")
        redirect_url = wallet.get("redirectUrl")  # Coinbase delegation URL; None for Privy

    # Data plane: budget-bounded session. NOTE: cap key is "value", not "amount".
    session_id = None
    if args.budget:
        session = manager.create_payment_session(
            user_id=args.user_id,
            expiry_time_in_minutes=args.expiry_minutes,
            limits={"maxSpendAmount": {"value": str(args.budget), "currency": "USD"}},  # cap currency is USD
        )
        session_id = session["paymentSessionId"]

    print("Instrument ID :", instrument_id)
    if wallet_address:
        print("Wallet address:", wallet_address)
    print("Session ID    :", session_id or "(none - create one with --budget, or use LangGraph auto_session)")
    print("\nExport these for the payment tool:")
    print(f"  export PAYMENT_MANAGER_ARN={manager_arn}")
    print(f"  export PAYMENT_INSTRUMENT_ID={instrument_id}")
    if session_id:
        print(f"  export PAYMENT_SESSION_ID={session_id}")
    print(f"  export PAYMENT_USER_ID={args.user_id}")
    print(f"  export AWS_REGION={region}")
    if args.aws_billing:
        print(f"\nAWS Billing: charges up to USD {args.budget} in this session appear on your AWS bill. "
              "No delegation or funding is needed.")
        return
    print("\nOne-time per wallet:")
    if redirect_url:
        print(f"  1. Delegation (Coinbase): visit {redirect_url}, log in, grant access to {wallet_address}")
    else:
        print("  1. Delegation (Privy): approve delegation via the Privy frontend SDK")
    print(f"  2. Funding: send testnet USDC to {wallet_address} via https://faucet.circle.com/ (Base Sepolia)")


if __name__ == "__main__":
    main()
