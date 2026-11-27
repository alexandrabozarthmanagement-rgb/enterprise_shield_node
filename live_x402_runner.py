import asyncio, os
from x402 import x402Client
from x402.http.clients import x402HttpxClient
from x402.mechanisms.evm.exact import ExactEvmScheme
from eth_account import Account

DUMMY_KEY = "0x0000000000000000000000000000000000000000000000000000000000000001"

async def main():
    url = "https://enterprise-shield-node.onrender.com/v1/institutional-verify"
    private_key = os.getenv("CLIENT_PRIVATE_KEY", DUMMY_KEY)
    signer = Account.from_key(private_key)
    client = x402Client()
    client.register("eip155:*", ExactEvmScheme(signer=signer))
    print(f"[*] Client Wallet: {signer.address}")
    if private_key == DUMMY_KEY:
        print("[!] Dry-run mode (dummy key). Set CLIENT_PRIVATE_KEY with a funded Base USDC wallet to execute a live $50.00 payment.")
        return
    print("[*] Executing live x402 payment sequence against node...")
    async with x402HttpxClient(client, timeout=60.0) as http:
        res = await http.post(url, json={"entity_name": "Apple Inc.", "jurisdiction": "US"})
        print(f"[+] HTTP {res.status_code}")
        print(res.text)

if __name__ == "__main__":
    asyncio.run(main())
