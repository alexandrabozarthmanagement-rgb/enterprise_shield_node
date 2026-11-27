import base64, json, time, hashlib, sqlite3, os, httpx
from fastapi import FastAPI, Request, Response
from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="Enterprise Safety Shield API")
NODE_OPERATOR_WALLET = "0xef45b3724Fb9b676d5532f588c4a5d3cCb50Db17"
FACILITATOR_VERIFY_URL = "https://gateway-api.circle.com/v1/x402/verify"
PRIVATE_KEY = os.getenv("NODE_PRIVATE_KEY") or os.getenv("AGENT_PRIVATE_KEY")
APIFY_TOKEN = os.getenv("APIFY_TOKEN") or os.getenv("APIFY_API_TOKEN")
APIFY_ACTOR_URL = "https://api.apify.com/v2/acts/JvK8lflDRcwWa33vS/run-sync-get-dataset-items"

def init_db():
    conn = sqlite3.connect("enterprise_ledger.db")
    cursor = conn.cursor()
    cursor.execute("CREATE TABLE IF NOT EXISTS receipts (tx_hash TEXT PRIMARY KEY, timestamp INTEGER, amount_usdc REAL, payee TEXT, attestation_hash TEXT)")
    conn.commit()
    conn.close()

init_db()

@app.get("/")
async def root():
    return {"status": "ACTIVE", "node": "Enterprise Safety Shield", "network": "Base Mainnet", "payTo": NODE_OPERATOR_WALLET, "key_loaded": bool(PRIVATE_KEY), "apify_connected": bool(APIFY_TOKEN)}

@app.post("/v1/institutional-verify")
async def verify_main(request: Request):
    auth_header = request.headers.get("X-Payment-Authorization") or request.headers.get("X-Payment") or request.headers.get("PAYMENT-SIGNATURE")
    challenge = {
        "x402Version": 2,
        "error": "PAYMENT_REQUIRED",
        "resource": {"url": "https://enterprise-shield-node.onrender.com/v1/institutional-verify", "description": "Institutional verification API endpoint gated by x402 tollbooth", "mimeType": "application/json"},
        "accepts": [{"scheme": "exact", "network": "eip155:8453", "amount": "50000000", "asset": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913", "payTo": NODE_OPERATOR_WALLET, "maxTimeoutSeconds": 60}],
        "extensions": {"bazaar": {"discoverable": True, "info": {"title": "Institutional Verification API", "description": "Gated GLEIF compliance verification endpoint for AI agents requiring 50 USDC on Base.", "category": "compliance", "provider": "Enterprise Shield Node"}, "input": {"type": "object", "properties": {"entity_name": {"type": "string"}, "jurisdiction": {"type": "string"}, "entities": {"type": "array"}}}, "output": {"type": "object", "properties": {"status": {"type": "string"}, "verified": {"type": "boolean"}, "verification_report": {"type": "array"}}}}}
    }
    if not auth_header:
        encoded = base64.b64encode(json.dumps(challenge).encode()).decode()
        return Response(content=json.dumps(challenge), status_code=402, headers={"PAYMENT-REQUIRED": encoded, "X-PAYMENT-REQUIRED": encoded})

    try:
        body = await request.json()
    except Exception:
        body = {}

    async with httpx.AsyncClient(timeout=300.0) as client:
        verify_resp = await client.post(FACILITATOR_VERIFY_URL, json={"paymentPayload": auth_header, "paymentRequirements": challenge["accepts"][0]})
        if verify_resp.status_code != 200 or not verify_resp.json().get("isValid"):
            return Response(content=json.dumps({"error": "INVALID_PAYMENT_SIGNATURE"}), status_code=403)
        if not APIFY_TOKEN:
            return Response(content=json.dumps({"error": "APIFY_TOKEN_MISSING"}), status_code=500)
        apify_resp = await client.post(APIFY_ACTOR_URL, headers={"Authorization": f"Bearer {APIFY_TOKEN}"}, json=body)
        if apify_resp.status_code not in (200, 201):
            return Response(content=json.dumps({"error": "APIFY_EXECUTION_FAILED", "details": apify_resp.text}), status_code=502)
        records = apify_resp.json()

    timestamp = int(time.time())
    attestation_hash = hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()
    conn = sqlite3.connect("enterprise_ledger.db")
    cursor = conn.cursor()
    cursor.execute("INSERT OR REPLACE INTO receipts (tx_hash, timestamp, amount_usdc, payee, attestation_hash) VALUES (?, ?, ?, ?, ?)", (attestation_hash, timestamp, 50.00, NODE_OPERATOR_WALLET, attestation_hash))
    conn.commit()
    conn.close()

    return {"status": "INSTITUTIONAL_VERIFIED", "verified": True, "timestamp": timestamp, "payee": NODE_OPERATOR_WALLET, "attestation_hash": attestation_hash, "verification_report": records}

@app.get("/v1/receipt/{tx_hash}")
async def get_receipt(tx_hash: str):
    conn = sqlite3.connect("enterprise_ledger.db")
    cursor = conn.cursor()
    cursor.execute("SELECT tx_hash, timestamp, amount_usdc, payee, attestation_hash FROM receipts WHERE tx_hash=?", (tx_hash,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return Response(content=json.dumps({"error": "RECEIPT_NOT_FOUND"}), status_code=404)
    return {"receipt_id": row[0], "timestamp": row[1], "amount_usdc": row[2], "payee": row[3], "attestation_hash": row[4], "status": "SETTLED"}

@app.get("/.well-known/agent.json")
async def agent_card():
    return json.loads(open("agent-card.json", encoding="utf-8").read())

@app.get("/llms.txt")
async def llms_txt():
    return Response(content=open("llms.txt", encoding="utf-8").read(), media_type="text/plain")

@app.get("/mcp.json")
async def mcp_manifest():
    return json.loads(open("mcp.json", encoding="utf-8").read())
