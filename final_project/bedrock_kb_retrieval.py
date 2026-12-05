"""
bedrock_kb_retrieval.py
=======================
Bedrock Knowledge Base retrieval utility.

This module provides a thin wrapper around the Bedrock Agent Runtime
`retrieve()` API. It is used by the three retriever sub-agents inside
PolicyAgent:

    ReturnsPolicyRetrieverAgent   → RETURNS_KB_ID
    ShippingPolicyRetrieverAgent  → SHIPPING_KB_ID
    WarrantyPolicyRetrieverAgent  → WARRANTY_KB_ID

API reference:
  https://docs.aws.amazon.com/bedrock/latest/APIReference/API_agent-runtime_Retrieve.html
"""

import os
import sys
import boto3

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config
from agent_observability import trace_kb_retrieval

_region = getattr(config, 'AWS_REGION', os.environ.get('AWS_REGION', 'us-east-1'))
_bedrock_agent_runtime = boto3.client(
    'bedrock-agent-runtime',
    region_name=_region,
)


def retrieve_from_knowledge_base(
    kb_id: str,
    query: str,
    top_k: int = 3
) -> list[dict]:
    """
    Retrieve the top-k most relevant document chunks from a Bedrock Knowledge Base.
    """
    if not kb_id:
        return []

    with trace_kb_retrieval(kb_id):
        try:
            response = _bedrock_agent_runtime.retrieve(
                knowledgeBaseId=kb_id,
                retrievalQuery={'text': query},
                retrievalConfiguration={
                    'vectorSearchConfiguration': {
                        'numberOfResults': top_k
                    }
                }
            )
        except Exception as exc:
            return [{
                'text':   f"Knowledge base retrieval failed: {exc}",
                'source': 'error',
                'score':  0.0
            }]

    results = []
    for item in response.get('retrievalResults', []):
        content = item.get('content', {})
        location = item.get('location', {})
        score = item.get('score', 0.0)

        text = content.get('text', '')
        s3_location = location.get('s3Location', {})
        source = s3_location.get('uri', 'unknown')

        results.append({
            'text':   text,
            'source': source,
            'score':  round(float(score), 4)
        })

    results.sort(key=lambda x: x['score'], reverse=True)
    return results[:top_k]


def format_kb_results(results: list[dict]) -> str:
    """
    Format Knowledge Base results into a readable string for an agent's context.
    """
    if not results:
        return "No relevant policy documents found."

    formatted = []
    for i, r in enumerate(results, 1):
        formatted.append(
            f"[Passage {i} | Score: {r['score']:.3f}]\n"
            f"{r['text']}\n"
            f"Source: {r['source']}"
        )
    return "\n\n".join(formatted)