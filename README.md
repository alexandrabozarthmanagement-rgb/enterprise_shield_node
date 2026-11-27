# Enterprise Safety Shield API (x402 v2 & MCP)

Real-time **GLEIF Global LEI verification**, **corporate parent ownership lineage**, and **deterministic SHA-256 compliance attestations** on Base Mainnet (`eip155:8453`) and Apify.

- **x402scan Storefront:** https://tryponcho.com/m/enterprise-shield-node.onrender.com
- **x402 v2 Manifest:** https://enterprise-shield-node.onrender.com/.well-known/x402.json
- **Apify Actor (Fiat/Card):** https://apify.com/actors/JvK8lfLD8cuMa33yS

## Paid Endpoints (Base Mainnet USDC)
- `POST /v1/verify-micro` — **$0.02 USDC**
- `POST /v1/verify-single` — **$0.05 USDC**
- `POST /v1/institutional-verify` — **$0.10 USDC**
- `POST /v1/verify-batch` — **$0.25 USDC**

## Quickstart: Connect via MCP (Claude Desktop / Cursor)
Add to `claude_desktop_config.json` or `.cursor/mcp.json`:
```json
{
  "mcpServers": {
    "enterprise-safety-shield": {
      "url": "[https://enterprise-shield-node.onrender.com/mcp](https://enterprise-shield-node.onrender.com/mcp)"
    }
  }
}
```
