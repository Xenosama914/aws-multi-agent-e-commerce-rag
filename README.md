# NovaMart — Enterprise Multi-Agent E-Commerce Support & Parallel RAG

I architected and implemented an enterprise multi-agent customer support system for **NovaMart** using the **Strands Agents SDK** and **Amazon Bedrock AgentCore**. The system coordinates five specialized agents over shared DynamoDB workflow state with optimistic locking, executes parallel Retrieval-Augmented Generation (RAG) across three Amazon Bedrock Knowledge Bases, enforces Bedrock Guardrails, and deploys to AgentCore Runtime with CloudWatch & X-Ray observability.

---

## Multi-Agent Architecture

```mermaid
flowchart TD
    C[Customer Request] --> O[OrchestratorAgent<br/>Claude Haiku 4.5]

    O --> INV[InventoryAgent<br/>DynamoDB: Orders & Customers]
    O --> POL[PolicyAgent<br/>Multi-Agent RAG Coordinator]
    O --> REF[RefundAgent<br/>Eligibility & DynamoDB Updates]
    O --> COM[CommunicationAgent<br/>Final Customer Response]

    POL --> R1[ReturnsPolicyRetrieverAgent<br/>Returns KB]
    POL --> R2[ShippingPolicyRetrieverAgent<br/>Shipping KB]
    POL --> R3[WarrantyPolicyRetrieverAgent<br/>Warranty KB]

    INV -. read/write .-> DDB[(DynamoDB WorkflowStateTable<br/>Optimistic Locking)]
    POL -. read/write .-> DDB
    REF -. read/write .-> DDB
    COM -. read .-> DDB
```

### Agent Roles & Routing

- **`OrchestratorAgent`** (`us.anthropic.claude-haiku-4-5-20251001-v1:0`, `temperature=0.0`):
  - Enforces deterministic routing rules across the agent graph: initializes session state in DynamoDB, dispatches order/refund requests (`InventoryAgent` → `RefundAgent`), routes policy inquiries (`PolicyAgent`), handles account tier checks (`InventoryAgent` only), routes arithmetic directly to `CommunicationAgent`, and always delegates final response composition to `CommunicationAgent`.
- **`InventoryAgent`** (`us.anthropic.claude-sonnet-4-5-20250929-v1:0`):
  - Retrieves factual order and customer tier records (`Standard`: 30-day return window; `Premium`: 60-day return window) via `check_order_status`, `get_customer_tier`, and `list_customer_orders`.
- **`PolicyAgent` — Parallel Multi-Agent RAG** (`us.anthropic.claude-sonnet-4-5-20250929-v1:0`):
  - Runs `ReturnsPolicyRetrieverAgent`, `ShippingPolicyRetrieverAgent`, and `WarrantyPolicyRetrieverAgent` concurrently via `ThreadPoolExecutor(max_workers=3)` against three separate Amazon Bedrock Knowledge Bases (`bedrock_kb_retrieval.py`), then synthesizes grounded answers with tier-specific distinctions.
- **`RefundAgent`** (`us.anthropic.claude-sonnet-4-5-20250929-v1:0`):
  - Reads `InventoryAgent` findings from `WorkflowState`, validates status (`delivered`), tier return window (30 vs. 60 days), and category eligibility, and updates DynamoDB (`status = 'return_requested'`, generated `RET-...` reference) via `initiate_refund`.
- **`CommunicationAgent`** (`us.anthropic.claude-sonnet-4-5-20250929-v1:0`):
  - Reads the complete `WorkflowState` and crafts the final customer-facing response without exposing internal tool or table details.

---

## Key Engineering Highlights

- **Shared Workflow State with Optimistic Locking**:
  - `WorkflowStateTable` in DynamoDB stores per-session context with a monotonic `version` attribute, conditional writes (`ConditionExpression='version = :expected_version'`), automatic retry on `ConditionalCheckFailedException`, and a 24-hour TTL.
- **Amazon Bedrock Guardrails (`create_guardrail` / `_apply_guardrail`)**:
  - Enforced across all five agents to filter harmful content (`SEXUAL`, `VIOLENCE`, `HATE`, `INSULTS`, `MISCONDUCT`), block credit card numbers and SSNs, anonymize email/phone PII, filter profanity, and deny off-topic conversations (`competitor_products`, `pricing_negotiations`, `legal_threats`).
- **AgentCore Runtime, Memory & Gateway (`agent_orchestrator.py` & `agentcore_cli.py`)**:
  - Packages runtime modules (`CodeZip`, Python 3.12, `linux/arm64`) via the `@aws/agentcore` CLI, exposes the `BedrockAgentCoreApp` HTTP contract (`run_serve`), provisions `summaryMemoryStrategy` (`SessionSummary`, 7-day retention), and supports registering Lambda MCP tools (`orders-api`, `policy-api`, `customers-api`) on an AgentCore Gateway.
- **Full Observability**:
  - Configures CloudWatch Logs (`INFO`) and AWS X-Ray tracing (`100%` sampling), mapping orchestrator tool calls into an X-Ray Service Map (`final_project/trace_map.png`).
- **Lazy CloudFormation Resolution (`config.py`)**:
  - Uses PEP 562 `__getattr__` lazy resolution and caching so importing `config` makes zero AWS API calls until a CloudFormation-backed constant is accessed.

---

## Repository Structure

```text
.
├── .gitignore
├── README.md
└── final_project/
    ├── agent_orchestrator.py            # 5-agent graph, DynamoDB state, Guardrails, Runtime/Memory/Gateway deploy & CLI
    ├── agentcore_cli.py                 # Wrapper around @aws/agentcore CLI for runtime staging & CodeZip deploy
    ├── bedrock_kb_retrieval.py          # Bedrock Agent Runtime retrieve() wrapper & formatter
    ├── config.py                        # Lazy CloudFormation export & env configuration loader
    ├── env.txt                          # Environment variable template (anonymized)
    ├── Knowledge Bases (KB).png         # Bedrock Knowledge Bases setup
    ├── novamart-returns-policy-kb.png   # Returns KB verification
    ├── novamart-shipping-policy-kb.png  # Shipping KB verification
    ├── novamart-warranty-policy-kb.png  # Warranty KB verification
    ├── test_agent_all*.png              # End-to-end multi-agent test runs
    └── trace_map.png                    # AWS X-Ray distributed trace map
```

---

## Usage

### Prerequisites

- Python 3.12+, `uv`, Node.js 20+, and `@aws/agentcore` CLI (`npm install -g @aws/agentcore@0.30.0`)
- Deployed infrastructure stack providing DynamoDB tables (`OrdersTable`, `CustomersTable`, `WorkflowStateTable`), S3 buckets/vector indexes, IAM role, CloudWatch log group, and three Bedrock Knowledge Bases (`RETURNS_KB_ID`, `SHIPPING_KB_ID`, `WARRANTY_KB_ID`)
- Copy `final_project/env.txt` to `.env` and populate your Knowledge Base IDs

### Commands

```bash
# Run local end-to-end test scenarios with X-Ray tracing
python final_project/agent_orchestrator.py test

# Start interactive terminal chat with live trace output
python final_project/agent_orchestrator.py chat

# Deploy Guardrail, AgentCore Runtime, Memory, Observability, and optional Gateway
python final_project/agent_orchestrator.py deploy

# Invoke the deployed AgentCore Runtime
python final_project/agent_orchestrator.py invoke "What is the return policy for premium customers?"

# Run the HTTP server entrypoint (used inside AgentCore Runtime)
python final_project/agent_orchestrator.py serve
```

---

## Verification & Traces

- **X-Ray Service Map**: `final_project/trace_map.png`
- **Knowledge Bases**: `final_project/Knowledge Bases (KB).png`, `final_project/novamart-returns-policy-kb.png`, `final_project/novamart-shipping-policy-kb.png`, `final_project/novamart-warranty-policy-kb.png`
- **End-to-End Test Outputs**: `final_project/test_agent_all.png`, `final_project/test_agent_all_1.png`, `final_project/test_agent_all_2.png`, `final_project/test_agent_all_3.png`
