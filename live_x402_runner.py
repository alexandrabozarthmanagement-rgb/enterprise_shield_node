import argparse, asyncio, json, os
from x402 import x402Client
from x402.http.x402_http_client import x402HTTPClient
from x402.mechanisms.evm.exact import ExactEvmScheme
from eth_account import Account
import httpx

DUMMY_KEY = "0x0000000000000000000000000000000000000000000000000000000000000001"

async def main(url: str):
    private_key = os.getenv("CLIENT_PRIVATE_KEY") or os.getenv("NODE_PRIVATE_KEY") or os.getenv("AGENT_PRIVATE_KEY") or DUMMY_KEY
    signer = Account.from_key(private_key)
    client = x402Client()
    client.register("eip155:*", ExactEvmScheme(signer=signer))
    http_client = x402HTTPClient(client)
    print(f"[*] Client Wallet: {signer.address}")
    print(f"[*] Target Endpoint: {url}")
    if private_key == DUMMY_KEY:
        print("[!] Dry-run mode (dummy key). Set CLIENT_PRIVATE_KEY or NODE_PRIVATE_KEY with Base USDC + ETH gas to settle.")
        return
    payload = {"entity_name": "Apple Inc.", "jurisdiction": "US"}
    async with httpx.AsyncClient(timeout=60.0) as http:
        r1 = await http.post(url, json=payload)
        print(f"[*] Initial HTTP {r1.status_code}")
        if r1.status_code == 402:
            req_header = r1.headers.get("PAYMENT-REQUIRED") or r1.headers.get("X-PAYMENT-REQUIRED") or r1.text
            from x402.schemas import PaymentRequired; pr = PaymentRequired.model_validate(pr if isinstance(pr := (http_client.parse_payment_required(req_header) if hasattr(http_client, "parse_payment_required") else json.loads(r1.text)), dict) else pr)
            [setattr(a, "max_timeout_seconds", 432000) for a in getattr(pr, "accepts", [])]
            pay_payload = await client.create_payment_payload(pr)
            encoded_pay = http_client.encode_payment_signature_header(pay_payload) if hasattr(http_client, "encode_payment_signature_header") else __import__("base64").b64encode(json.dumps(pay_payload).encode()).decode()
            r2 = await http.post(url, json=payload, headers=encoded_pay if isinstance(encoded_pay, dict) else {"PAYMENT-SIGNATURE": encoded_pay})
            print(f"[+] Settled HTTP {r2.status_code}")
            print(r2.text)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="https://enterprise-shield-node.onrender.com/v1/verify-micro")
    asyncio.run(main(ap.parse_args().url))
