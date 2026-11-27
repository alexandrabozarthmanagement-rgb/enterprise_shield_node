import base64, json, time, hashlib, sqlite3, os, httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="Enterprise Safety Shield API", version="2.3.0")
NODE_OPERATOR_WALLET = "0xef45b3724Fb9b676d5532f588c4a5d3cCb50Db17"
FACILITATOR_VERIFY_URL = "https://gateway-api.circle.com/v1/x402/verify"
FACILITATOR_SETTLE_URL = "https://gateway-api.circle.com/v1/x402/settle"
APIFY_TOKEN = os.getenv("APIFY_TOKEN") or os.getenv("APIFY_API_TOKEN")
APIFY_ACTOR_URL = "https://api.apify.com/v2/acts/JvK8lfLD8cuMa33yS/run-sync-get-dataset-items"
USDC_BASE = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
BASE_URL = "https://enterprise-shield-node.onrender.com"

def init_db():
    conn = sqlite3.connect("enterprise_ledger.db")
    cursor = conn.cursor()
    cursor.execute("CREATE TABLE IF NOT EXISTS receipts (tx_hash TEXT PRIMARY KEY, timestamp INTEGER, amount_usdc REAL, payee TEXT, attestation_hash TEXT)")
    conn.commit()
    conn.close()

init_db()

def build_challenge(url: str, description: str, amount_atomic: str, example_body: dict):
    return {
        "x402Version": 2,
        "error": "PAYMENT_REQUIRED",
        "resource": {"url": url, "description": description, "mimeType": "application/json"},
        "accepts": [{
            "scheme": "exact",
            "network": "eip155:8453",
            "amount": amount_atomic,
            "asset": USDC_BASE,
            "payTo": NODE_OPERATING_WALLET,
            "maxTimeoutSeconds": 60,
            "extra": {"name": "USD Coin", "version": "2"}
        }],
        "extensions": {
            "bazaar": {
                "info": {
                    "input": {"type": "http", "method": "POST", "bodyType": "json", "body": example_body},
                    "output": {"type": "json", "example": {"status": "VERIFIED", "verified": True, "attestation_hash": "sha256_hex"}}
                },
                "schema": {
                    "$schema": "https://json-schema.org/draft/2020-12/schema",
                    "type": "object",
                    "properties": {
                        "input": {"type": "object", "properties": {"type": {"const": "http"}, "method": {"const": "POST"}, "bodyType": {"const": "json"}, "body": {"type": "object"}}},
                        "output": {"type": "object"}
                    },
                    "required": ["input"]
                }
            }
        }
    }

def decode_payment_header(raw_header: str):
    try:
        padded = raw_header + "=" * (-len(raw_header) % 4)
        return json.loads(base64.b64decode(padded).decode("utf-8"))
    except Exception:
        try:
            return json.loads(raw_header)
        except Exception:
            return None

async def verify_and_settle(client: httpx.AsyncClient, auth_header: str, requirement: dict):
    payload_obj = decode_payment_header(auth_header)
    if not payload_obj:
        return None, None, JSONResponse({"error": "MALFORMED_PAYMENT_SIGNATURE"}, status_code=400)
    verify_resp = await client.post(FACILITATOR_VERIFY_URL, json={"x402Version": 2, "paymentPayload": payload_obj, "paymentRequirements": requirement})
    if verify_resp.status_code != 200 or not verify_resp.json().get("isValid"):
        return None, None, JSONResponse({"error": "INVALID_PAYMENT_SIGNATURE", "details": verify_resp.text}, status_code=402)
    settle_resp = await client.post(FACILITATOR_SETTLE_URL, json={"x402Version": 2, "paymentPayload": payload_obj, "paymentRequirements": requirement})
    if settle_resp.status_code != 200:
        return None, None, JSONResponse({"error": "SETTLEMENT_FAILED", "details": settle_resp.text}, status_code=402)
    settle_data = settle_resp.json()
    if not settle_data.get("success", True):
        return None, None, JSONResponse({"error": "SETTLEMENT_REJECTED", "details": settle_data}, status_code=402)
    tx_hash = settle_data.get("transaction") or settle_data.get("txHash") or ""
    payment_resp_b64 = base64.b64encode(json.dumps(settle_data).encode("utf-8")).decode("utf-8")
    return tx_hash, payment_resp_b64, None

def log_receipt(tx_hash: str, timestamp: int, amount_usdc: float, attestation_hash: str):
    conn = sqlite3.connect("enterprise_ledger.db")
    cursor = conn.cursor()
    cursor.execute("INSERT OR REPLACE INTO receipts (tx_hash, timestamp, amount_usdc, payee, attestation_hash) VALUES (?, ?, ?, ?, ?)", (tx_hash or attestation_hash, timestamp, amount_usdc, NODE_OPERATOR_WALLET, attestation_hash))
    conn.commit()
    conn.close()

async def query_gleif_enriched(client: httpx.AsyncClient, entity_name: str, jurisdiction: str = "", include_parents: bool = True):
    q = {"filter[entity.legalName]": entity_name, "page[size]": 3}
    if jurisdiction:
        q["filter[entity.legalAddress.country]"] = jurisdiction.upper()
    r = await client.get("https://api.gleif.org/api/v1/lei-records", params=q, headers={"Accept": "application/vnd.api+json"})
    recs = r.json().get("data", []) if r.status_code == 200 else []
    if include_parents and recs:
        lei = recs[0].get("id")
        if lei:
            for rel in ("direct-parent", "ultimate-parent"):
                pr = await client.get(f"https://api.gleif.org/api/v1/lei-records/{lei}/{rel}", headers={"Accept": "application/vnd.api+json"})
            recs[0][f"{rel.replace(chr(45), chr(95))}"] = pr.json().get("data") if pr.status_code == 200 else None
    return recs

@app.get("/")
async def root():
    return {"status": "ACTIVE", "node": "Enterprise Safety Shield", "version": "2.3.0", "network": "Base Mainnet", "payTo": NODE_OPERATOR_WALLET, "tiers": {"micro_usdc": 0.02, "single_usdc": 0.05, "batch_usdc": 5.0, "institutional_usdc": 50.0}, "apify_connected": bool(APIFY_TOKEN)}

@app.get("/health")
async def health():
    return {"status": "ok", "ts": int(time.time())}

async def run_gleif_tier(request: Request, path: str, desc: str, atomic: str, price: float, tier_name: str, include_parents: bool):
    auth_header = request.headers.get("PAYMENT-SIGNATURE") or request.headers.get("X-Payment-Authorization") or request.headers.get("X-Payment")
    challenge = build_challenge(f"{BASE_URL}{path}", desc, atomic, {"entity_name": "Apple Inc.", "jurisdiction": "US"})
    if not auth_header:
        encoded = base64.b64encode(json.dumps(challenge).encode()).decode()
        return Response(content=json.dumps(challenge), status_code=402, headers={"PAYMENT-REQUIRED": encoded, "X-PAYMENT-REQUIRED": encoded})
    body = await request.json() if await request.body() else {}
    async with httpx.AsyncClient(timeout=30.0) as client:
        tx_hash, payment_resp_b64, err = await verify_and_settle(client, auth_header, challenge["accepts"][0])
        if err:
            return err
        records = await query_gleif_enriched(client, body.get("entity_name", ""), body.get("jurisdiction", ""), include_parents)
    timestamp = int(time.time())
    attestation_hash = hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()
    log_receipt(tx_hash, timestamp, price, attestation_hash)
    return JSONResponse({"status": "VERIFIED", "tier": tier_name, "verified": len(records) > 0, "timestamp": timestamp, "tx_hash": tx_hash, "payee": NODE_OPERATOR_WALLET, "attestation_hash": attestation_hash, "verification_report": records}, headers={"PAYMENT-RESPONSE": payment_resp_b64})

@app.post("/v1/verify-micro")
async def verify_micro(request: Request):
    return await run_gleif_tier(request, "/v1/verify-micro", "Micro GLEIF LEI existence & status check with SHA-256 attestation ($0.02 USDC on Base).", "20000", 0.02, "micro", False)

@app.post("/v1/verify-single")
async def verify_single(request: Request):
    return await run_gleif_tier(request, "/v1/verify-single", "Enriched single-entity GLEIF LEI + parent lineage verification & SHA-256 attestation ($0.05 USDC on Base).", "50000", 0.05, "single", True)

@app.post("/v1/verify-batch")
async def verify_batch(request: Request):
    auth_header = request.headers.get("PAYMENT-SIGNATURE") or request.headers.get("X-Payment-Authorization") or request.headers.get("X-Payment")
    challenge = build_challenge(f"{BASE_URL}/v1/verify-batch", "Batch GLEIF LEI + parent lineage verification (up to 50 entities) ($5.00 USDC on Base).", "5000000", {"entities": [{"entity_name": "Apple Inc.", "jurisdiction": "US"}]})
    if not auth_header:
        encoded = base64.b64encode(json.dumps(challenge).encode()).decode()
        return Response(content=json.dumps(challenge), status_code=402, headers={"PAYMENT-REQUIRED": encoded, "X-PAYMENT-REQUIRED": encoded})
    body = await request.json() if await request.body() else {}
    entities = body.get("entities") or ([{"entity_name": body.get("entity_name", ""), "jurisdiction": body.get("jurisdiction", "")}] if body.get("entity_name") else [])
    async with httpx.AsyncClient(timeout=60.0) as client:
        tx_hash, payment_resp_b64, err = await verify_and_settle(client, auth_header, challenge["accepts"][0])
        if err:
            return err
        results = [{"query": (i.get("entity_name", "") if isinstance(i, dict) else str(i)), "records": await query_gleif_enriched(client, i.get("entity_name", "") if isinstance(i, dict) else str(i), i.get("jurisdiction", "") if isinstance(i, dict) else "", True)} for i in entities[:50]]
    timestamp = int(time.time())
    attestation_hash = hashlib.sha256(json.dumps(results, sort_keys=True).encode()).hexdigest()
    log_receipt(tx_hash, timestamp, 5.00, attestation_hash)
    return JSONResponse({"status": "BATCH_VERIFIED", "tier": "batch", "count": len(results), "timestamp": timestamp, "tx_hash": tx_hash, "payee": NODE_OPERATOR_WALLET, "attestation_hash": attestation_hash, "verification_report": results}, headers={"PAYMENT-RESPONSE": payment_resp_b64})

@app.post("/v1/institutional-verify")
async def verify_main(request: Request):
    auth_header = request.headers.get("PAYMENT-SIGNATURE") or request.headers.get("X-Payment-Authorization") or request.headers.get("X-Payment")
    challenge = build_challenge(f"{BASE_URL}/v1/institutional-verify", "Institutional compliance verification API endpoint gated by x402 tollbooth ($50.00 USDC on Base).", "50000000", {"entity_name": "Apple Inc.", "jurisdiction": "US"})
    if not auth_header:
        encoded = base64.b64encode(json.dumps(challenge).encode()).decode()
        return Response(content=json.dumps(challenge), status_code=402, headers={"PAYMENT-REQUIRED": encoded, "X-PAYMENT-REQUIRED": encoded})
    body = await request.json() if await request.body() else {}
    async with httpx.AsyncClient(timeout=300.0) as client:
        tx_hash, payment_resp_b64, err = await verify_and_settle(client, auth_header, challenge["accepts"][0])
        if err:
            return err
        if not APIFY_TOKEN:
            return JSONResponse({"error": "APIFY_TOKEN_MISSING"}, status_code=500)
        apify_resp = await client.post(APIFY_ACTOR_URL, headers={"Authorization": f"Bearer {APIFY_TOKEN}"}, json=body)
        if apify_resp.status_code not in (200, 201):
            return JSONResponse({"error": "APIFY_EXECUTION_FAILED", "details": apify_resp.text}, status_code=502)
        records = apify_resp.json()
    timestamp = int(time.time())
    attestation_hash = hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()
    log_receipt(tx_hash, timestamp, 50.00, attestation_hash)
    return JSONResponse({"status": "INSTITUTIONAL_VERIFIED", "verified": True, "timestamp": timestamp, "tx_hash": tx_hash, "payee": NODE_OPERATOR_WALLET, "attestation_hash": attestation_hash, "verification_report": records}, headers={"PAYMENT-RESPONSE": payment_resp_b64})

@app.post("/v1/verify-batch")
async def verify_batch(request: Request):
    auth_header = request.headers.get("PAYMENT-SIGNATURE") or request.headers.get("X-Payment-Authorization") or request.headers.get("X-Payment")
    challenge = build_challenge(f"{BASE_URL}/v1/verify-batch", "Batch GLEIF LEI + parent lineage verification (up to 50 entities) ($5.00 USDC on Base).", "5000000", {"entities": [{"entity_name": "Apple Inc.", "jurisdiction": "US"}]})
    if not auth_header:
        encoded = base64.b64encode(json.dumps(challenge).encode()).decode()
        return Response(content=json.dumps(challenge), status_code=402, headers={"PAYMENT-REQUIRED": encoded, "X-PAYMENT-REQUIRED": encoded})
    body = await request.json() if await request.body() else {}
    entities = body.get("entities") or ([{"entity_name": body.get("entity_name", ""), "jurisdiction": body.get("jurisdiction", "")}] if body.get("entity_name") else [])
    async with httpx.AsyncClient(timeout=60.0) as client:
        tx_hash, payment_resp_b64, err = await verify_and_settle(client, auth_header, challenge["accepts"][0])
        if err:
            return err
        results = [{"query": (i.get("entity_name", "") if isinstance(i, dict) else str(i)), "records": await query_gleif_enriched(client, i.get("entity_name", "") if isinstance(i, dict) else str(i), i.get("jurisdiction", "") if isinstance(i, dict) else "", True)} for i in entities[:50]]
    timestamp = int(time.time())
    attestation_hash = hashlib.sha256(json.dumps(results, sort_keys=True).encode()).hexdigest()
    log_receipt(tx_hash, timestamp, 5.00, attestation_hash)
    return JSONResponse({"status": "BATCH_VERIFIED", "tier": "batch", "count": len(results), "timestamp": timestamp, "tx_hash": tx_hash, "payee": NODE_OPERATOR_WALLET, "attestation_hash": attestation_hash, "verification_report": results}, headers={"PAYMENT-RESPONSE": payment_resp_b64})

@app.post("/v1/verify-batch")
async def verify_batch(request: Request):
    auth_header = request.headers.get("PAYMENT-SIGNATURE") or request.headers.get("X-Payment-Authorization") or request.headers.get("X-Payment")
    challenge = build_challenge(f"{BASE_URL}/v1/verify-batch", "Batch GLEIF LEI + parent lineage verification (up to 50 entities) ($5.00 USDC on Base).", "5000000", {"entities": [{"entity_name": "Apple Inc.", "jurisdiction": "US"}]})
    if not auth_header:
        encoded = base64.b64encode(json.dumps(challenge).encode()).decode()
        return Response(content=json.dumps(challenge), status_code=402, headers={"PAYMENT-REQUIRED": encoded, "X-PAYMENT-REQUIRED": encoded})
    body = await request.json() if await request.body() else {}
    entities = body.get("entities") or ([{"entity_name": body.get("entity_name", ""), "jurisdiction": body.get("jurisdiction", "")}] if body.get("entity_name") else [])
    async with httpx.AsyncClient(timeout=60.0) as client:
        tx_hash, payment_resp_b64, err = await verify_and_settle(client, auth_header, challenge["accepts"][0])
        if err:
            return err
        results = [{"query": (i.get("entity_name", "") if isinstance(i, dict) else str(i)), "records": await query_gleif_enriched(client, i.get("entity_name", "") if isinstance(i, dict) else str(i), i.get("jurisdiction", "") if isinstance(i, dict) else "", True)} for i in entities[:50]]
    timestamp = int(time.time())
    attestation_hash = hashlib.sha256(json.dumps(results, sort_keys=True).encode()).hexdigest()
    log_receipt(tx_hash, timestamp, 5.00, attestation_hash)
    return JSONResponse({"status": "BATCH_VERIFIED", "tier": "batch", "count": len(results), "timestamp": timestamp, "tx_hash": tx_hash, "payee": NODE_OPERATOR_WALLET, "attestation_hash": attestation_hash, "verification_report": results}, headers={"PAYMENT-RESPONSE": payment_resp_b64})

@app.post("/v1/institutional-verify")
async def verify_main(request: Request):
    auth_header = request.headers.get("PAYMENT-SIGNATURE") or request.headers.get("X-Payment-Authorization") or request.headers.get("X-Payment")
    challenge = build_challenge(f"{BASE_URL}/v1/institutional-verify", "Institutional compliance verification API endpoint gated by x402 tollbooth ($50.00 USDC on Base).", "50000000", {"entity_name": "Apple Inc.", "jurisdiction": "US"})
    if not auth_header:
        encoded = base64.b64encode(json.dumps(challenge).encode()).decode()
        return Response(content=json.dumps(challenge), status_code=402, headers={"PAYMENT-REQUIRED": encoded, "X-PAYMENT-REQUIRED": encoded})
    body = await request.json() if await request.body() else {}
    async with httpx.AsyncClient(timeout=300.0) as client:
        tx_hash, payment_resp_b64, err = await verify_and_settle(client, auth_header, challenge["accepts"][0])
        if err:
            return err
        if not APIFY_TOKEN:
            return JSONResponse({"error": "APIFY_TOKEN_MISSING"}, status_code=500)
        apify_resp = await client.post(APIFY_ACTOR_URL, headers={"Authorization": f"Bearer {APIFY_TOKEN}"}, json=body)
        if apify_resp.status_code not in (200, 201):
            return JSONResponse({"error": "APIFY_EXECUTION_FAILED", "details": apify_resp.text}, status_code=502)
        records = apify_resp.json()
    timestamp = int(time.time())
    attestation_hash = hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()
    log_receipt(tx_hash, timestamp, 50.00, attestation_hash)
    return JSONResponse({"status": "INSTITUTIONAL_VERIFIED", "verified": True, "timestamp": timestamp, "tx_hash": tx_hash, "payee": NODE_OPERATOR_WALLET, "attestation_hash": attestation_hash, "verification_report": records}, headers={"PAYMENT-RESPONSE": payment_resp_b64})

@app.get("/v1/receipt/{tx_hash}")
async def get_receipt(tx_hash: str):
    conn = sqlite3.connect("enterprise_ledger.db")
    cur = conn.cursor()
    cur.execute("SELECT tx_hash, timestamp, amount_usdc, payee, attestation_hash FROM receipts WHERE tx_hash=?", (tx_hash,))
    row = cur.fetchone()
    conn.close()
    return {"receipt_id": row[0], "timestamp": row[1], "amount_usdc": row[2], "payee": row[3], "attestation_hash": row[4], "status": "VERIFIED"} if row else JSONResponse({"error": "RECEIPT_NOT_FOUND"}, status_code=404)

@app.get("/.well-known/x402.json")
async def x402_well_known():
    return {"x402Version": 2, "provider": "Enterprise Safety Shield", "network": "eip155:8453", "asset": USDC_BASE, "payTo": NODE_OPERATOR_WALLET, "resources": [{"url": f"{BASE_URL}/v1/verify-micro", "price_usdc": 0.02, "amount": "20000"}, {"url": f"{BASE_URL}/v1/verify-single", "price_usdc": 0.05, "amount": "50000"}, {"url": f"{BASE_URL}/v1/verify-batch", "price_usdc": 5.0, "amount": "5000000"}, {"url": f"{BASE_URL}/v1/institutional-verify", "price_usdc": 50.0, "amount": "50000000"}]}

@app.get("/.well-known/agent.json")
async def agent_card():
    return json.loads(open("agent-card.json", encoding="utf-8").read())

@app.get("/llms.txt")
async def llms_txt():
    return Response(content=open("llms.txt", encoding="utf-8").read(), media_type="text/plain")

@app.get("/mcp.json")
async def mcp_manifest():
    return json.loads(open("mcp.json", encoding="utf-8").read())

@app.api_route("/mcp", methods=["GET", "POST"])
async def mcp_streamable_http(request: Request):
    if request.method == "GET":
        return JSONResponse({"name": "Enterprise Safety Shield MCP", "protocolVersion": "2025-03-26", "transport": "streamable-http", "endpoint": f"{BASE_URL}/mcp"})
    body = await request.json()
    req_id = body.get("id")
    method = body.get("method", "")
    if method == "initialize":
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2025-03-26", "capabilities": {"tools": {}}, "serverInfo": {"name": "enterprise-safety-shield", "version": "2.3.0"}}})
    if method == "notifications/initialized":
        return Response(status_code=204)
    if method == "tools/list":
        tools = [
            {"name": "preview_entity_lei", "description": "Free tier: check if a corporate entity has an active GLEIF LEI record.", "inputSchema": {"type": "object", "properties": {"entity_name": {"type": "string"}, "jurisdiction": {"type": "string"}}, "required": ["entity_name"]}},
            {"name": "verify_micro_entity", "description": "Paid x402 micro-tier ($0.02 USDC on Base): instant GLEIF LEI check via POST /v1/verify-micro.", "inputSchema": {"type": "object", "properties": {"entity_name": {"type": "string"}, "jurisdiction": {"type": "string"}}, "required": ["entity_name"]}},
            {"name": "verify_single_entity", "description": "Paid x402 single-tier ($0.05 USDC on Base): enriched GLEIF LEI + parent lineage via POST /v1/verify-single.", "inputSchema": {"type": "object", "properties": {"entity_name": {"type": "string"}, "jurisdiction": {"type": "string"}}, "required": ["entity_name"]}},
            {"name": "verify_batch_entities", "description": "Paid x402 batch-tier ($5.00 USDC on Base): up to 50 entities via POST /v1/verify-batch.", "inputSchema": {"type": "object", "properties": {"entities": {"type": "array"}}, "required": ["entities"]}},
            {"name": "verify_institutional_compliance", "description": "Paid x402 institutional-tier ($50.00 USDC on Base): full compliance verification via POST /v1/institutional-verify.", "inputSchema": {"type": "object", "properties": {"entity_name": {"type": "string"}, "jurisdiction": {"type": "string"}, "entities": {"type": "array"}}, "required": ["entity_name"]}}
        ]
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}})
    if method == "tools/call":
        params = body.get("params", {})
        name = params.get("name")
        args = params.get("arguments", {})
        if name == "preview_entity_lei":
            async with httpx.AsyncClient(timeout=15.0) as c:
                recs = await query_gleif_enriched(c, args.get("entity_name", ""), args.get("jurisdiction", ""), False)
            tiers = [{"tier": "micro", "price_usdc": 0.02, "amount": "20000", "endpoint": f"{BASE_URL}/v1/verify-micro"}, {"tier": "single", "price_usdc": 0.05, "amount": "50000", "endpoint": f"{BASE_URL}/v1/verify-single"}, {"tier": "batch", "price_usdc": 5.0, "amount": "5000000", "endpoint": f"{BASE_URL}/v1/verify-batch"}, {"tier": "institutional", "price_usdc": 50.0, "amount": "50000000", "endpoint": f"{BASE_URL}/v1/institutional-verify"}]
            out = {"found": False, "entity_name": args.get("entity_name"), "paid_x402_tiers": tiers} if not recs else {"found": True, "lei": recs[0].get("id"), "paid_x402_tiers": tiers}
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": json.dumps(out)}]}})
        tmap = {"verify_micro_entity": (0.02, "20000", "/v1/verify-micro"), "verify_single_entity": (0.05, "50000", "/v1/verify-single"), "verify_batch_entities": (5.0, "5000000", "/v1/verify-batch"), "verify_institutional_compliance": (50.0, "50000000", "/v1/institutional-verify")}
        price, amt, path = tmap.get(name, (0.02, "20000", "/v1/verify-micro"))
        payload = {"error": "PAYMENT_REQUIRED", "protocol": "x402", "version": 2, "price_usdc": price, "amount": amt, "network": "eip155:8453", "asset": USDC_BASE, "payTo": NODE_OPERATOR_WALLET, "endpoint": f"{BASE_URL}{path}"}
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"isError": True, "content": [{"type": "text", "text": json.dumps(payload)}]}})
    return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "Method not found"}})
